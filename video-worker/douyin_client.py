"""Douyin video discovery, metadata extraction, and no-watermark downloader."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from config import DOUYIN_API_KEY, DOUYIN_API_URL, DOUYIN_COOKIES_FILE, MEDIA_TMP_DIR

DOUYIN_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.douyin.com/",
}

URL_PATTERN = re.compile(r"https?://(?:v\.douyin\.com|www\.douyin\.com|www\.iesdouyin\.com)/\S+", re.I)
VIDEO_ID_PATTERN = re.compile(r"/(?:video|note)/(\d+)|modal_id=(\d+)")


def _dtk_headers() -> dict[str, str]:
    if DOUYIN_API_KEY:
        return {"X-API-Key": DOUYIN_API_KEY, "Authorization": f"Bearer {DOUYIN_API_KEY}"}
    return {}


def extract_douyin_url(text: str) -> str:
    """Extract the first Douyin URL from raw share text or return cleaned string."""
    match = URL_PATTERN.search(text or "")
    if match:
        return match.group(0).rstrip(".,!?;:\"'）)】」")
    return (text or "").strip()


def extract_aweme_id(url: str) -> str | None:
    """Extract numeric aweme_id from a resolved Douyin URL if present."""
    match = VIDEO_ID_PATTERN.search(url or "")
    if not match:
        return None
    return match.group(1) or match.group(2)


async def resolve_share_url(url: str) -> str:
    """Follow short v.douyin.com redirects to get the canonical Douyin URL."""
    clean = extract_douyin_url(url)
    if "v.douyin.com" not in clean:
        return clean
    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0, headers=DOUYIN_HEADERS) as client:
        resp = await client.get(clean)
        return str(resp.url)


def _probe_video(path: Path) -> dict[str, Any]:
    """Read duration and resolution via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(proc.stdout or "{}")
    vstream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    astream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration") or vstream.get("duration") or 0.0)
    return {
        "duration_sec": round(duration, 2),
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
        "has_audio": astream is not None,
    }


def _extract_nwm_url_from_payload(data: dict[str, Any]) -> str | None:
    """Extract a clean no-watermark MP4 URL from dtk v2 or v1 payloads."""
    video_data = data.get("video_data") or {}
    if isinstance(video_data, dict):
        for k in ("nwm_video_url_HQ", "nwm_video_url", "play_url"):
            if video_data.get(k):
                return str(video_data[k])

    video = data.get("video") or {}
    if isinstance(video, dict):
        for k in ("play_url", "download_url", "url"):
            val = video.get(k)
            if isinstance(val, str) and val.startswith("http"):
                return val
            if isinstance(val, list) and val:
                return str(val[0])
        url_list = (video.get("play_addr") or {}).get("url_list") or []
        if url_list:
            return str(url_list[0]).replace("playwm", "play")

    media = data.get("media") or {}
    if isinstance(media, dict):
        media_video = media.get("video")
        if isinstance(media_video, dict):
            if media_video.get("url"):
                return str(media_video["url"])
            mv_urls = media_video.get("urls") or []
            if mv_urls:
                return str(mv_urls[0])
        urls = media.get("video_urls") or media.get("urls") or []
        if urls:
            return str(urls[0])

    raw = data.get("raw")
    if isinstance(raw, dict):
        return _extract_nwm_url_from_payload(raw)
    return None


async def _try_douyin_api_video(url: str) -> dict[str, Any] | None:
    """Query local dtk (Douyin_TikTok_Download_API v2 or v1) if reachable."""
    if not DOUYIN_API_URL:
        return None
    headers = _dtk_headers()

    # Try dtk v2 first (/api/v1/douyin/video), then v1 fallback (/api/hybrid/video_data)
    endpoints = [
        f"{DOUYIN_API_URL}/api/v1/douyin/video?url={quote(url, safe='')}&wait=25&include_raw=true",
        f"{DOUYIN_API_URL}/api/hybrid/video_data?url={quote(url, safe='')}&minimal=false",
    ]
    async with httpx.AsyncClient(timeout=35.0, headers=headers) as client:
        for endpoint in endpoints:
            try:
                resp = await client.get(endpoint)
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
                if not isinstance(data, dict):
                    continue
                nwm_url = _extract_nwm_url_from_payload(data)
                if not nwm_url:
                    continue
                aweme_id = str(data.get("aweme_id") or data.get("content_id") or data.get("id") or extract_aweme_id(url) or "")
                author_obj = data.get("author") or {}
                return {
                    "aweme_id": aweme_id,
                    "title": str(data.get("desc") or data.get("title") or data.get("description") or "").strip(),
                    "author": str(author_obj.get("nickname") or author_obj.get("name") or "").strip(),
                    "nwm_url": nwm_url,
                }
            except Exception:
                continue
    return None


async def _download_stream(stream_url: str, dest: Path) -> None:
    async with httpx.AsyncClient(follow_redirects=True, timeout=90.0, headers=DOUYIN_HEADERS) as client:
        async with client.stream("GET", stream_url) as resp:
            resp.raise_for_status()
            with dest.open("wb") as f:
                async for chunk in resp.aiter_bytes(chunk_size=1024 * 128):
                    f.write(chunk)


def _download_with_ytdlp(url: str, out_dir: Path) -> tuple[Path, dict[str, Any]]:
    """Fallback downloader using yt-dlp (supports DOUYIN_COOKIES_FILE if present)."""
    out_tpl = str(out_dir / "%(id)s.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--write-info-json",
        "--merge-output-format",
        "mp4",
        "-o",
        out_tpl,
    ]
    cookies_path = Path(DOUYIN_COOKIES_FILE)
    if cookies_path.exists() and cookies_path.stat().st_size > 0:
        cmd.extend(["--cookies", str(cookies_path)])
    cmd.append(url)

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "Douyin download failed via both dtk API and yt-dlp. "
            "Initialize dtk at http://localhost:8080/setup and set DOUYIN_API_KEY, or add douyin_cookies.txt. "
            f"stderr: {proc.stderr[-500:]}"
        )

    mp4s = sorted(out_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        raise RuntimeError("yt-dlp finished but produced no .mp4 file.")
    video_path = mp4s[0]
    info_path = video_path.with_suffix(".info.json")
    meta = {}
    if info_path.exists():
        meta = json.loads(info_path.read_text(encoding="utf-8"))
        info_path.unlink(missing_ok=True)
    return video_path, {
        "aweme_id": str(meta.get("id") or video_path.stem),
        "title": str(meta.get("title") or meta.get("description") or "").strip(),
        "author": str(meta.get("uploader") or meta.get("channel") or "").strip(),
    }


async def fetch_and_download(url: str) -> dict[str, Any]:
    """Resolve Douyin share link and download a clean no-watermark MP4."""
    resolved_url = await resolve_share_url(url)
    raw_dir = MEDIA_TMP_DIR / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    api_meta = await _try_douyin_api_video(resolved_url)
    if api_meta and api_meta.get("nwm_url"):
        aweme_id = api_meta["aweme_id"] or str(abs(hash(resolved_url)))
        dest = raw_dir / f"{aweme_id}.mp4"
        await _download_stream(api_meta["nwm_url"], dest)
        meta = api_meta
    else:
        dest, meta = await asyncio.to_thread(_download_with_ytdlp, resolved_url, raw_dir)

    probe = await asyncio.to_thread(_probe_video, dest)
    return {
        "douyin_id": meta.get("aweme_id") or extract_aweme_id(resolved_url) or dest.stem,
        "resolved_url": resolved_url,
        "title": meta.get("title", ""),
        "author": meta.get("author", ""),
        "raw_path": str(dest),
        **probe,
    }


async def discover_videos(source_type: str, query_or_uid: str, count: int = 10) -> list[dict[str, Any]]:
    """Query dtk v2 for Douyin creator posts, related/mix/collection/music posts, or trending feed."""
    if not DOUYIN_API_URL:
        raise RuntimeError("DOUYIN_API_URL is not configured for automated Douyin discovery.")

    st = (source_type or "").strip().lower()
    raw_q = query_or_uid.strip()
    q = quote(raw_q, safe="")
    if st == "user":
        param = f"url={q}" if raw_q.startswith("http") else f"sec_user_id={q}"
        url = f"{DOUYIN_API_URL}/api/v1/douyin/user/posts?{param}&count={count}&wait=25"
    elif st == "related":
        param = f"url={q}" if raw_q.startswith("http") else f"aweme_id={q}"
        url = f"{DOUYIN_API_URL}/api/v1/douyin/video/related?{param}&count={count}&wait=25"
    elif st == "mix":
        param = f"url={q}" if raw_q.startswith("http") else f"mix_id={q}"
        url = f"{DOUYIN_API_URL}/api/v1/douyin/mix/posts?{param}&count={count}&wait=25"
    elif st == "collection":
        param = f"url={q}" if raw_q.startswith("http") else f"collection_id={q}"
        url = f"{DOUYIN_API_URL}/api/v1/douyin/collection/posts?{param}&count={count}&wait=25"
    elif st == "music":
        param = f"url={q}" if raw_q.startswith("http") else f"music_id={q}"
        url = f"{DOUYIN_API_URL}/api/v1/douyin/music/posts?{param}&count={count}&wait=25"
    elif st in ("hashtag", "keyword"):
        url = f"{DOUYIN_API_URL}/api/v1/douyin/hashtag/posts?ch_name={q}&count={count}&wait=25"
    else:
        url = f"{DOUYIN_API_URL}/api/v1/douyin/trending?count={count}&wait=25"

    async with httpx.AsyncClient(timeout=35.0, headers=_dtk_headers()) as client:
        resp = await client.get(url)
        if resp.status_code == 400 and st in ("hashtag", "keyword"):
            raise RuntimeError(
                "douyin-api (dtk v2) does not support Douyin hashtag/keyword discovery yet. "
                "Use source_type='user' (Douyin profile URL or sec_user_id), 'related' (sample video URL), "
                "'mix', 'collection', or paste Douyin video links directly to Zalo."
            )
        resp.raise_for_status()
        payload = resp.json()

    data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
    raw_items = []
    if isinstance(data, dict):
        raw_items = data.get("items") or data.get("aweme_list") or data.get("data") or []
    elif isinstance(data, list):
        raw_items = data

    results: list[dict[str, Any]] = []
    for entry in raw_items:
        aweme = entry.get("aweme_info") if isinstance(entry, dict) and "aweme_info" in entry else entry
        if not isinstance(aweme, dict):
            continue
        aweme_id = str(aweme.get("aweme_id") or aweme.get("content_id") or aweme.get("id") or "").strip()
        if not aweme_id:
            continue
        desc = str(aweme.get("desc") or aweme.get("title") or aweme.get("description") or "").strip()
        duration_ms = float(
            aweme.get("duration_ms")
            or (aweme.get("video") or {}).get("duration")
            or aweme.get("duration")
            or 0
        )
        stats = aweme.get("statistics") or aweme.get("stats") or {}
        author_obj = aweme.get("author") or {}
        results.append(
            {
                "douyin_id": aweme_id,
                "douyin_url": str(aweme.get("web_url") or f"https://www.douyin.com/video/{aweme_id}"),
                "raw_title": desc,
                "author": str(author_obj.get("nickname") or author_obj.get("name") or "").strip(),
                "duration_sec": round(duration_ms / 1000.0, 2) if duration_ms > 200 else round(duration_ms, 2),
                "digg_count": int(stats.get("digg_count") or stats.get("likes") or 0),
                "comment_count": int(stats.get("comment_count") or stats.get("comments") or 0),
                "share_count": int(stats.get("share_count") or stats.get("shares") or 0),
            }
        )
    return results
