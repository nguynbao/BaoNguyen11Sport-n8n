"""FastAPI service for Douyin video discovery, RTX Whisper transcription, Ollama translation, Edge-TTS dubbing & FFmpeg rendering."""

from __future__ import annotations

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from config import (
    CONTAINER_MEDIA_DIR,
    DOUYIN_API_URL,
    MAX_VIDEO_SEC,
    MEDIA_TMP_DIR,
    MIN_VIDEO_SEC,
    OLLAMA_BASE_URL,
    TTS_VOICE_EN,
    TTS_VOICE_VI,
)
from douyin_client import _probe_video, discover_videos, extract_douyin_url, fetch_and_download
from renderer import render_dubbed_video
from transcriber import get_whisper_model, transcribe_video
from translator import translate_and_adapt
from tts_dubber import synthesize_dub_track, write_ass_subtitles

app = FastAPI(title="11Sport Douyin->TikTok Video Worker", version="1.0.0")


class DiscoverRequest(BaseModel):
    source_type: str = Field(
        default="user",
        pattern="^(hashtag|user|related|mix|collection|music|keyword|popular|trending)$",
    )
    query_or_uid: str = ""
    count: int = Field(default=10, ge=1, le=30)


class ProcessRequest(BaseModel):
    douyin_url: str = ""
    local_video_path: str = ""
    title_hint: str = ""
    category_hint: str = ""
    langs: list[str] = Field(default_factory=lambda: ["vi", "en"])
    voice_vi: str = TTS_VOICE_VI
    voice_en: str = TTS_VOICE_EN
    min_score: int = 6


class CleanupRequest(BaseModel):
    files: list[str] = Field(default_factory=list)
    older_than_hours: int = Field(default=48, ge=1)


def _to_container_path(host_path: Path) -> str:
    rel = host_path.resolve().relative_to(MEDIA_TMP_DIR)
    return f"{CONTAINER_MEDIA_DIR}/{rel.as_posix()}"


@app.get("/health")
async def health() -> dict[str, Any]:
    """Check FFmpeg, Ollama, Douyin API, and disk availability."""
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    ollama_ok = False
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            ollama_ok = r.status_code == 200
    except Exception:
        ollama_ok = False

    douyin_api_ok = False
    if DOUYIN_API_URL:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(f"{DOUYIN_API_URL}/openapi.json")
                douyin_api_ok = r.status_code < 500
        except Exception:
            douyin_api_ok = False

    usage = shutil.disk_usage(MEDIA_TMP_DIR)
    return {
        "status": "ok" if ffmpeg_ok else "degraded",
        "ffmpeg": ffmpeg_ok,
        "ollama": ollama_ok,
        "douyin_api": douyin_api_ok,
        "media_tmp_dir": str(MEDIA_TMP_DIR),
        "free_gb": round(usage.free / (1024**3), 2),
    }


@app.post("/douyin/discover")
async def api_discover(req: DiscoverRequest) -> dict[str, Any]:
    """Discover candidate videos from Douyin by keyword or creator UID."""
    try:
        items = await discover_videos(req.source_type, req.query_or_uid, req.count)
        return {"ok": True, "count": len(items), "items": items}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/process")
async def api_process(req: ProcessRequest) -> dict[str, Any]:
    """Download/ingest a Douyin video, transcribe, translate VI+EN, dub, burn subs, and output 2 MP4s."""
    if not req.douyin_url and not req.local_video_path:
        raise HTTPException(status_code=400, detail="Provide douyin_url or local_video_path")

    if req.local_video_path:
        raw_path = Path(req.local_video_path).resolve()
        if not raw_path.exists():
            raise HTTPException(status_code=404, detail=f"Local file not found: {raw_path}")
        probe = await asyncio.to_thread(_probe_video, raw_path)
        meta = {
            "douyin_id": raw_path.stem,
            "resolved_url": req.douyin_url or str(raw_path),
            "title": req.title_hint or raw_path.stem,
            "author": "local",
            "raw_path": str(raw_path),
            **probe,
        }
    else:
        clean_url = extract_douyin_url(req.douyin_url)
        try:
            meta = await fetch_and_download(clean_url)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Douyin download failed: {exc}") from exc
        raw_path = Path(meta["raw_path"])

    dur = float(meta.get("duration_sec") or 0)
    if dur < MIN_VIDEO_SEC or dur > MAX_VIDEO_SEC:
        return {
            "ok": False,
            "skipped": True,
            "reason": f"duration_out_of_range ({dur}s, allowed {MIN_VIDEO_SEC}-{MAX_VIDEO_SEC}s)",
            "douyin_id": meta["douyin_id"],
        }

    work_dir = MEDIA_TMP_DIR / "work" / meta["douyin_id"]
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = MEDIA_TMP_DIR / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    stt = await asyncio.to_thread(transcribe_video, raw_path, work_dir)
    adapted = await translate_and_adapt(
        raw_title=meta.get("title") or req.title_hint,
        author=meta.get("author", ""),
        duration_sec=dur,
        segments=stt["segments"],
        category_hint=req.category_hint,
    )

    if adapted["score"] < req.min_score:
        return {
            "ok": False,
            "skipped": True,
            "reason": f"low_pickleball_score ({adapted['score']} < {req.min_score}): {adapted['score_reason']}",
            "douyin_id": meta["douyin_id"],
            "score": adapted["score"],
            "score_reason": adapted["score_reason"],
        }

    outputs: dict[str, Any] = {}
    lang_voices = {"vi": req.voice_vi, "en": req.voice_en}

    for lang in req.langs:
        if lang not in ("vi", "en"):
            continue
        dub_clips = await synthesize_dub_track(
            segments=adapted["segments"],
            lang_key=lang,
            voice=lang_voices[lang],
            work_dir=work_dir,
            video_duration_sec=dur,
        )
        ass_name = f"sub_{lang}.ass"
        ass_path = work_dir / ass_name
        sub_segments = dub_clips if dub_clips else adapted["segments"]
        write_ass_subtitles(sub_segments, lang, ass_path)

        out_mp4 = out_dir / f"{meta['douyin_id']}_{lang}.mp4"
        final_dur = await asyncio.to_thread(
            render_dubbed_video,
            raw_video=raw_path,
            output_video=out_mp4,
            work_dir=work_dir,
            ass_filename=ass_name,
            dub_clips=dub_clips,
            width=int(meta.get("width") or 1080),
            height=int(meta.get("height") or 1920),
            duration_sec=dur,
            has_orig_audio=bool(meta.get("has_audio")),
        )
        outputs[lang] = {
            "host_path": str(out_mp4),
            "container_path": _to_container_path(out_mp4),
            "file_name": out_mp4.name,
            "size_bytes": out_mp4.stat().st_size,
            "duration_sec": final_dur,
        }

    return {
        "ok": True,
        "skipped": False,
        "douyin_id": meta["douyin_id"],
        "douyin_url": meta["resolved_url"],
        "raw_title": meta.get("title", ""),
        "author": meta.get("author", ""),
        "duration_sec": dur,
        "whisper_device": stt["device"],
        "segments_count": len(adapted["segments"]),
        "score": adapted["score"],
        "score_reason": adapted["score_reason"],
        "category": adapted["category"],
        "title_vi": adapted["title_vi"],
        "title_en": adapted["title_en"],
        "caption_vi": adapted["caption_vi"],
        "caption_en": adapted["caption_en"],
        "script_vi": " ".join(s["vi"] for s in adapted["segments"]),
        "script_en": " ".join(s["en"] for s in adapted["segments"]),
        "outputs": outputs,
    }


@app.post("/cleanup")
async def api_cleanup(req: CleanupRequest) -> dict[str, Any]:
    """Delete specific output files and/or stale temp files older than older_than_hours."""
    deleted: list[str] = []
    for fpath in req.files:
        if not fpath:
            continue
        p = Path(fpath)
        if not p.is_absolute():
            p = MEDIA_TMP_DIR / fpath.lstrip("/")
        try:
            resolved = p.resolve()
            if MEDIA_TMP_DIR in resolved.parents and resolved.exists() and resolved.is_file():
                resolved.unlink()
                deleted.append(str(resolved))
        except Exception:
            continue

    cutoff = time.time() - req.older_than_hours * 3600
    for sub in ("raw", "work", "output"):
        folder = MEDIA_TMP_DIR / sub
        if not folder.exists():
            continue
        for item in folder.iterdir():
            try:
                if item.stat().st_mtime < cutoff:
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        item.unlink(missing_ok=True)
                    deleted.append(str(item))
            except Exception:
                continue

    return {"ok": True, "deleted_count": len(deleted), "deleted": deleted[:50]}


if __name__ == "__main__":
    import uvicorn

    get_whisper_model()
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)
