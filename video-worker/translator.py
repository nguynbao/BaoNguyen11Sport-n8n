"""Translate and adapt Douyin transcripts into timed Vietnamese & English scripts via Ollama."""

from __future__ import annotations

import json
from typing import Any

import httpx

from config import OLLAMA_BASE_URL, OLLAMA_MODEL

SYSTEM_PROMPT = """# VAI TRÒ
Bạn là biên tập viên video TikTok của 11 SPORT – Pickleball Shop (24 Tố Hữu, Đà Nẵng; Hotline: 076 576 3456).
Nhiệm vụ:
1. Chấm điểm mức độ liên quan Pickleball (1-10) cho video Douyin (trận đấu, highlight, review vợt/bóng/giày/phụ kiện, kỹ thuật).
2. Dịch và biên tập lại lời thoại tiếng Trung sang Tiếng Việt và Tiếng Anh tự nhiên, ngắn gọn kiểu TikTok:
   - Tiếng Việt: gần gũi, xưng "mình", gọi "anh em" hoặc "bạn", giữ đúng thuật ngữ Pickleball (dink, drive, third shot drop, kitchen, sweet spot, carbon T700...).
   - Tiếng Anh: tự nhiên, năng lượng thể thao, ngắn gọn dễ nghe.
   - BẮT BUỘC giữ khớp khung thời gian từng đoạn (không viết quá dài so với số giây của đoạn).
3. Viết caption TikTok + hashtags riêng cho bản Tiếng Việt và bản Tiếng Anh.

# ĐẦU RA JSON BẮT BUỘC
Trả về duy nhất 1 JSON object hợp lệ với các key:
{
  "score": <số nguyên 1-10>,
  "score_reason": "<lý do ngắn>",
  "category": "<match|review|tips|news|other>",
  "title_vi": "<tiêu đề ngắn tiếng Việt <= 70 ký tự>",
  "title_en": "<short English title <= 70 chars>",
  "caption_vi": "<caption TikTok tiếng Việt 1-2 câu + 4-6 hashtag #pickleball #11sport ...>",
  "caption_en": "<TikTok English caption 1-2 sentences + 4-6 hashtags #pickleball #pickleballhighlights ...>",
  "segments": [
    {
      "id": <int>,
      "start": <float>,
      "end": <float>,
      "vi": "<lời thoại/sub tiếng Việt ngắn khớp thời lượng>",
      "en": "<English voiceover/sub line matching duration>"
    }
  ]
}"""


def _build_placeholder_slots(duration_sec: float) -> list[dict[str, Any]]:
    """Create evenly spaced commentary slots when a video has no spoken dialogue."""
    usable_end = max(3.5, duration_sec - 1.5)
    if usable_end <= 14:
        return [
            {"id": 1, "start": 0.6, "end": round(min(usable_end, 6.5), 2), "text": "[Mở đầu pha bóng / sản phẩm]"},
            {"id": 2, "start": 6.8, "end": round(usable_end, 2), "text": "[Điểm nhấn & nhận xét nhanh]"},
        ]
    slots = [
        {"id": 1, "start": 0.6, "end": 5.5, "text": "[Hook mở đầu thu hút về tình huống / sản phẩm]"},
        {"id": 2, "start": 6.0, "end": round(min(usable_end - 3.5, 13.5), 2), "text": "[Phân tích nhanh kỹ thuật / điểm nổi bật]"},
    ]
    if usable_end > 15:
        slots.append(
            {
                "id": 3,
                "start": round(max(14.0, usable_end - 5.5), 2),
                "end": round(usable_end, 2),
                "text": "[Kết luận & kêu gọi bình luận]",
            }
        )
    return slots


def _normalize_segments(
    raw_segments: list[dict[str, Any]],
    source_segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = {int(s["id"]): s for s in source_segments if "id" in s}
    out: list[dict[str, Any]] = []
    for idx, seg in enumerate(raw_segments, start=1):
        seg_id = int(seg.get("id") or idx)
        src = by_id.get(seg_id) or (source_segments[idx - 1] if idx - 1 < len(source_segments) else {})
        start = float(src.get("start", seg.get("start", 0.0)))
        end = float(src.get("end", seg.get("end", start + 2.5)))
        if end <= start:
            end = start + 2.0
        vi_text = str(seg.get("vi") or "").strip()
        en_text = str(seg.get("en") or "").strip()
        if not vi_text and not en_text:
            continue
        out.append(
            {
                "id": seg_id,
                "start": round(start, 2),
                "end": round(end, 2),
                "vi": vi_text or en_text,
                "en": en_text or vi_text,
            }
        )
    return out


async def translate_and_adapt(
    raw_title: str,
    author: str,
    duration_sec: float,
    segments: list[dict[str, Any]],
    category_hint: str = "",
) -> dict[str, Any]:
    """Call Ollama qwen3:14b to score and generate timed VI/EN voiceover & TikTok captions."""
    has_speech = len(segments) > 0
    working_segments = segments if has_speech else _build_placeholder_slots(duration_sec)

    lines_desc = "\n".join(
        f"- id={s['id']} [{s['start']}s -> {s['end']}s] (tối đa ~{max(4, int((s['end']-s['start'])*3.5))} từ Việt / ~{max(3, int((s['end']-s['start'])*2.6))} từ Anh): {s['text']}"
        for s in working_segments
    )

    user_prompt = (
        f"Tiêu đề Douyin gốc: {raw_title or '(không có tiêu đề)'}\n"
        f"Kênh gốc: {author or 'Douyin'}\n"
        f"Gợi ý chủ đề: {category_hint or 'tự phân loại'}\n"
        f"Thời lượng video: {duration_sec:.1f} giây\n"
        f"Trạng thái thoại gốc: {'Có lời thoại tiếng Trung' if has_speech else 'Video không có lời thoại (hãy viết lời bình luận phù hợp tiêu đề theo các mốc thời gian sau)'}\n\n"
        f"Danh sách đoạn cần biên tập:\n{lines_desc}"
    )

    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "think": False,
        "format": "json",
        "options": {
            "temperature": 0.4,
            "num_ctx": 6144,
            "num_predict": 2400,
        },
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }

    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()

    content = data.get("message", {}).get("content", "{}")
    parsed = json.loads(content)

    norm_segments = _normalize_segments(parsed.get("segments") or [], working_segments)
    return {
        "score": int(parsed.get("score") or 7),
        "score_reason": str(parsed.get("score_reason") or "").strip(),
        "category": str(parsed.get("category") or category_hint or "other").strip().lower(),
        "title_vi": str(parsed.get("title_vi") or raw_title or "Pickleball Highlight").strip(),
        "title_en": str(parsed.get("title_en") or raw_title or "Pickleball Highlight").strip(),
        "caption_vi": str(parsed.get("caption_vi") or "#pickleball #11sport").strip(),
        "caption_en": str(parsed.get("caption_en") or "#pickleball #pickleballhighlights").strip(),
        "segments": norm_segments,
    }
