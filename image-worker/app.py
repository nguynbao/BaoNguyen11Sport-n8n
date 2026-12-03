"""Image worker: SDXL-Lightning (4 bước) chạy cục bộ trên GPU, miễn phí.

Model (đều là weights mở trên Hugging Face, không cần token):
  - stabilityai/stable-diffusion-xl-base-1.0   (CreativeML OpenRAIL++-M, cho phép dùng thương mại)
  - ByteDance/SDXL-Lightning  (sdxl_lightning_4step_unet.safetensors, OpenRAIL++)
  - madebyollin/sdxl-vae-fp16-fix

GPU chỉ có 8 GB và Ollama (qwen3:14b) đang chiếm VRAM, nên trước khi vẽ worker gọi Ollama
`keep_alive: 0` để nhả model; lượt gọi Ollama kế tiếp sẽ tự nạp lại.
"""
import gc
import io
import json
import os
import threading
import urllib.request

import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

BASE = os.environ.get("SDXL_BASE", "stabilityai/stable-diffusion-xl-base-1.0")
LIGHTNING_REPO = os.environ.get("SDXL_LIGHTNING_REPO", "ByteDance/SDXL-Lightning")
LIGHTNING_CKPT = os.environ.get("SDXL_LIGHTNING_CKPT", "sdxl_lightning_4step_unet.safetensors")
VAE_REPO = os.environ.get("SDXL_VAE", "madebyollin/sdxl-vae-fp16-fix")
OLLAMA_URL = os.environ.get("OLLAMA_HOST_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")

app = FastAPI(title="11Sport image worker")
_pipe = None
_lock = threading.Lock()
_idle_timer: threading.Timer | None = None
IDLE_UNLOAD_SEC = int(os.environ.get("IMAGE_IDLE_UNLOAD_SEC", "60"))


def unload_pipe():
    """Giải phóng SDXL pipeline khỏi RAM & VRAM khi không dùng."""
    global _pipe
    if _pipe is not None:
        del _pipe
        _pipe = None
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def _unload_idle():
    if _lock.acquire(blocking=False):
        try:
            unload_pipe()
        finally:
            _lock.release()


def _schedule_idle_unload():
    global _idle_timer
    if _idle_timer is not None:
        _idle_timer.cancel()
    if IDLE_UNLOAD_SEC > 0:
        _idle_timer = threading.Timer(IDLE_UNLOAD_SEC, _unload_idle)
        _idle_timer.daemon = True
        _idle_timer.start()

STYLE_SUFFIX = ", professional sports photography, sharp focus, vibrant colors, natural light, high detail"
NEGATIVE = "text, letters, watermark, logo, signature, deformed hands, extra fingers, blurry, low quality"


def unload_ollama():
    """Nhả model Ollama khỏi VRAM để có chỗ cho SDXL."""
    try:
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/generate",
            data=json.dumps({"model": OLLAMA_MODEL, "keep_alive": 0}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:  # không chặn việc vẽ ảnh nếu Ollama lỗi
        print("unload_ollama failed:", e)


def load_pipe():
    global _pipe
    if _pipe is not None:
        return _pipe
    from diffusers import AutoencoderKL, EulerDiscreteScheduler, StableDiffusionXLPipeline, UNet2DConditionModel
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file

    dtype = torch.float16
    unet = UNet2DConditionModel.from_config(BASE, subfolder="unet").to(dtype)
    unet.load_state_dict(load_file(hf_hub_download(LIGHTNING_REPO, LIGHTNING_CKPT)))
    vae = AutoencoderKL.from_pretrained(VAE_REPO, torch_dtype=dtype)
    pipe = StableDiffusionXLPipeline.from_pretrained(BASE, unet=unet, vae=vae, torch_dtype=dtype, variant="fp16")
    pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
    pipe.enable_model_cpu_offload()  # 8 GB VRAM: chuyển từng khối sang GPU khi cần
    pipe.enable_vae_tiling()
    _pipe = pipe
    return pipe


class GenReq(BaseModel):
    prompt: str = Field(min_length=3, max_length=1000)
    width: int = 1024
    height: int = 1024
    seed: int | None = None
    unload_ollama: bool = True


@app.get("/health")
def health():
    return {
        "ok": True,
        "cuda": torch.cuda.is_available(),
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "model_loaded": _pipe is not None,
    }


@app.post("/unload")
def unload():
    with _lock:
        unload_pipe()
    return {"ok": True, "model_loaded": _pipe is not None}


@app.post("/generate")
def generate(req: GenReq):
    if not torch.cuda.is_available():
        raise HTTPException(503, "Không thấy GPU trong container image-worker")
    w = max(512, min(req.width, 1024)) // 8 * 8
    h = max(512, min(req.height, 1024)) // 8 * 8
    with _lock:
        if _idle_timer is not None:
            _idle_timer.cancel()
        if req.unload_ollama:
            unload_ollama()
        pipe = load_pipe()
        gen = torch.Generator("cpu").manual_seed(req.seed) if req.seed is not None else None
        prompt = req.prompt.strip().rstrip(".") + STYLE_SUFFIX
        try:
            image = pipe(prompt=prompt, num_inference_steps=4, guidance_scale=0.0, width=w, height=h, generator=gen).images[0]
        except torch.cuda.OutOfMemoryError:
            gc.collect()
            torch.cuda.empty_cache()
            image = pipe(prompt=prompt, num_inference_steps=4, guidance_scale=0.0, width=768, height=768, generator=gen).images[0]
        finally:
            gc.collect()
            torch.cuda.empty_cache()
            _schedule_idle_unload()
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")
