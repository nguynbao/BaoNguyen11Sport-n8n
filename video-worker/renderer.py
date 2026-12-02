"""FFmpeg video framing (9:16), audio mixing (ducking), and subtitle burning."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from config import DOUYIN_OUTRO_TRIM_SEC


def render_dubbed_video(
    raw_video: Path,
    output_video: Path,
    work_dir: Path,
    ass_filename: str,
    dub_clips: list[dict[str, Any]],
    width: int,
    height: int,
    duration_sec: float,
    has_orig_audio: bool,
) -> float:
    """Render a 1080x1920 MP4 with preserved background audio, TTS dubbing, and burned ASS subs."""
    trimmed_dur = duration_sec
    if duration_sec > (DOUYIN_OUTRO_TRIM_SEC + 4.5):
        trimmed_dur = round(duration_sec - DOUYIN_OUTRO_TRIM_SEC, 2)

    is_landscape = width > height and width > 0 and height > 0
    if is_landscape:
        video_chain = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:6[bg_blur];"
            "[fg]scale=1080:-2[fg_scaled];"
            f"[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2,ass={ass_filename},format=yuv420p[vout]"
        )
    else:
        video_chain = (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,ass={ass_filename},format=yuv420p[vout]"
        )

    cmd = ["ffmpeg", "-y", "-i", str(raw_video)]
    for clip in dub_clips:
        cmd.extend(["-i", str(clip["wav_path"])])

    filter_parts = [video_chain]

    if dub_clips:
        tts_labels = []
        for idx, clip in enumerate(dub_clips, start=1):
            delay_ms = max(0, int(clip["start_ms"]))
            lbl = f"tts{idx}"
            filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms},aresample=44100[{lbl}]")
            tts_labels.append(f"[{lbl}]")

        if len(tts_labels) == 1:
            filter_parts.append(f"{tts_labels[0]}volume=1.15[tts_bus]")
        else:
            filter_parts.append(
                f"{''.join(tts_labels)}amix=inputs={len(tts_labels)}:duration=longest:normalize=0,volume=1.15[tts_bus]"
            )

        if has_orig_audio:
            filter_parts.append(
                "[0:a]aresample=44100,volume=0.28[orig_bg];"
                "[tts_bus]asplit=2[tts_sc][tts_mix];"
                "[orig_bg][tts_sc]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=250[ducked];"
                "[ducked][tts_mix]amix=inputs=2:duration=first:normalize=0[aout]"
            )
        else:
            filter_parts.append("[tts_bus]anull[aout]")
    else:
        if has_orig_audio:
            filter_parts.append("[0:a]aresample=44100[aout]")
        else:
            filter_parts.append("anullsrc=r=44100:cl=stereo[aout]")

    filter_complex = ";".join(filter_parts)

    cmd.extend(
        [
            "-t",
            f"{trimmed_dur:.2f}",
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )

    proc = subprocess.run(cmd, cwd=str(work_dir), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg render failed: {proc.stderr[-1200:]}")
    return trimmed_dur
