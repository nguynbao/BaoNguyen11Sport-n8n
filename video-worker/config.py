"""Configuration settings for the 11Sport Douyin/TikTok video worker."""

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

MEDIA_TMP_DIR = Path(os.environ.get("MEDIA_TMP_DIR", str(ROOT_DIR / "media_tmp"))).resolve()
MEDIA_TMP_DIR.mkdir(parents=True, exist_ok=True)
(MEDIA_TMP_DIR / "raw").mkdir(exist_ok=True)
(MEDIA_TMP_DIR / "work").mkdir(exist_ok=True)
(MEDIA_TMP_DIR / "output").mkdir(exist_ok=True)

CONTAINER_MEDIA_DIR = os.environ.get("CONTAINER_MEDIA_DIR", "/data/media_tmp").rstrip("/")

OLLAMA_BASE_URL = os.environ.get("OLLAMA_HOST_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "auto")

DOUYIN_API_URL = os.environ.get("DOUYIN_API_URL", "http://douyin-api:8000").rstrip("/")
DOUYIN_API_KEY = os.environ.get("DOUYIN_API_KEY", "").strip()
DOUYIN_COOKIES_FILE = os.environ.get("DOUYIN_COOKIES_FILE", str(ROOT_DIR / "video-worker" / "douyin_cookies.txt"))

TTS_VOICE_VI = os.environ.get("TTS_VOICE_VI", "vi-VN-NamMinhNeural")
TTS_VOICE_EN = os.environ.get("TTS_VOICE_EN", "en-US-AndrewMultilingualNeural")

DOUYIN_OUTRO_TRIM_SEC = float(os.environ.get("DOUYIN_OUTRO_TRIM_SEC", "1.6"))
MIN_VIDEO_SEC = float(os.environ.get("MIN_VIDEO_SEC", "8"))
MAX_VIDEO_SEC = float(os.environ.get("MAX_VIDEO_SEC", "180"))
