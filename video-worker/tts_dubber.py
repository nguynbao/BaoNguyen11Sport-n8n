"""Text-to-speech synthesis (edge-tts) and ASS subtitle generation for TikTok 9:16."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import edge_tts


async def _synthesize_tts_with_fallback(text: str, voice: str, lang_key: str, mp3_path: Path) -> None:
    """Try edge-tts with retries & fallback voice, then gTTS if Microsoft WS fails."""
    clean_text = " ".join(text.split()).strip()
    fallback_voices = (
        [voice, "vi-VN-HoaiMyNeural"]
        if lang_key == "vi"
        else [voice, "en-US-JennyNeural", "en-US-GuyNeural"]
    )

    last_err: Exception | None = None
    for v in fallback_voices:
        for attempt in range(2):
            try:
                comm = edge_tts.Communicate(text=clean_text, voice=v, rate="+5%")
                await comm.save(str(mp3_path))
                if mp3_path.exists() and mp3_path.stat().st_size > 200:
                    return
            except Exception as exc:
                last_err = exc
                await asyncio.sleep(0.8 * (attempt + 1))

    from gtts import gTTS

    def _run_gtts() -> None:
        gTTS(text=clean_text, lang="vi" if lang_key == "vi" else "en").save(str(mp3_path))

    try:
        await asyncio.to_thread(_run_gtts)
    except Exception as gtts_exc:
        raise RuntimeError(f"All TTS backends failed (edge={last_err}, gtts={gtts_exc})") from gtts_exc


def _probe_audio_duration(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(proc.stdout or "{}")
    return float(info.get("format", {}).get("duration") or 0.0)


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def write_ass_subtitles(
    segments: list[dict[str, Any]],
    lang_key: str,
    out_ass_path: Path,
) -> None:
    """Create a 1080x1920 TikTok-safe ASS subtitle file."""
    header = """[Script Info]
Title: 11Sport Pickleball TikTok Subtitles
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Sans,56,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,360,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.rstrip("\n")]
    for seg in segments:
        text = str(seg.get(lang_key) or "").strip()
        if not text:
            continue
        start_str = _format_ass_time(float(seg.get("start_sec", seg.get("start", 0.0))))
        end_str = _format_ass_time(float(seg.get("end_sec", seg.get("end", 0.0))))
        lines.append(f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{_escape_ass_text(text)}")

    out_ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _fit_audio_to_slot(src_mp3: Path, dst_wav: Path, max_slot_sec: float) -> float:
    """Convert TTS MP3 to 44.1kHz stereo WAV, speeding up gently if it overflows the slot."""
    raw_dur = _probe_audio_duration(src_mp3)
    tempo = 1.0
    if raw_dur > 0 and max_slot_sec > 0.6 and raw_dur > max_slot_sec:
        tempo = min(1.32, max(1.0, raw_dur / max_slot_sec))

    cmd = ["ffmpeg", "-y", "-i", str(src_mp3), "-ar", "44100", "-ac", "2"]
    if tempo > 1.02:
        cmd.extend(["-filter:a", f"atempo={tempo:.3f}"])
    cmd.extend(["-c:a", "pcm_s16le", str(dst_wav)])
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return _probe_audio_duration(dst_wav)


async def synthesize_dub_track(
    segments: list[dict[str, Any]],
    lang_key: str,
    voice: str,
    work_dir: Path,
    video_duration_sec: float,
) -> list[dict[str, Any]]:
    """Generate per-segment TTS WAV files and align non-overlapping placement timestamps."""
    clips: list[dict[str, Any]] = []
    prev_audio_end = 0.0

    for idx, seg in enumerate(segments):
        text = str(seg.get(lang_key) or "").strip()
        if not text:
            continue

        seg_start = max(float(seg["start"]), prev_audio_end + 0.05)
        if idx + 1 < len(segments):
            next_start = float(segments[idx + 1]["start"])
            slot_budget = max(float(seg["end"]) - float(seg["start"]), next_start - seg_start - 0.06)
        else:
            slot_budget = max(1.2, video_duration_sec - seg_start - 0.15)

        if seg_start >= video_duration_sec - 0.4:
            break

        mp3_path = work_dir / f"seg_{lang_key}_{seg['id']}.mp3"
        wav_path = work_dir / f"seg_{lang_key}_{seg['id']}.wav"

        await _synthesize_tts_with_fallback(text, voice, lang_key, mp3_path)

        actual_dur = _fit_audio_to_slot(mp3_path, wav_path, max(0.8, slot_budget))
        prev_audio_end = seg_start + actual_dur

        clips.append(
            {
                "id": seg["id"],
                "wav_path": wav_path,
                "start_ms": int(round(seg_start * 1000)),
                "start_sec": round(seg_start, 2),
                "end_sec": round(min(video_duration_sec, max(float(seg["end"]), prev_audio_end)), 2),
                lang_key: text,
            }
        )

    return clips
