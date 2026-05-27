"""
FLUX.1-schnell image generation for the YTAuto pipeline.

Uses Black Forest Labs FLUX.1-schnell with sequential CPU offload so it
runs on 6GB VRAM (uses system RAM for the rest). First run downloads ~23GB.
Generation takes 5-15 minutes per image depending on hardware.

Called from bg_process/bg.py via subprocess:

    sd_env/venv/Scripts/python.exe sd_env/generate_imgs.py <prompt> <out_path>
"""

import os
import sys

# Redirect HuggingFace cache to D drive before any HF imports touch the path
os.environ["HF_HOME"] = r"D:\HuggingFace"

# Load HF_TOKEN from .env if not already set
_env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
if os.path.exists(_env_path):
    for _line in open(_env_path):
        if _line.startswith("HF_TOKEN="):
            os.environ.setdefault("HF_TOKEN", _line.strip().split("=", 1)[1])

import torch
from PIL import Image
from diffusers import FluxPipeline


# ============================================================
# CONFIG
# ============================================================

BASE_MODEL  = "black-forest-labs/FLUX.1-schnell"

GEN_WIDTH   = 1024
GEN_HEIGHT  = 1024
OUT_WIDTH   = 1920
OUT_HEIGHT  = 1080

# schnell is guidance-distilled — scale must be 0, 4 steps is enough
INFERENCE_STEPS = 4
GUIDANCE_SCALE  = 0.0

# Prepended to every prompt to lock in the anime aesthetic
STYLE_PREFIX = (
    "anime illustration, 2D cel shaded anime art, hand drawn anime style, "
    "vibrant anime colors, dark gothic anime, ultra detailed anime, "
    "sharp anime linework, professional anime key visual, "
)



# ============================================================
# PIPELINE
# ============================================================

_pipe = None


def load_pipeline():
    global _pipe
    if _pipe is not None:
        return _pipe

    print(f"Loading FLUX.1-schnell (first run downloads ~23GB)...")
    pipe = FluxPipeline.from_pretrained(
        BASE_MODEL,
        torch_dtype=torch.bfloat16,
    )

    # Model CPU offload: moves whole components (transformer/VAE/encoders)
    # between RAM and VRAM. Much faster than sequential offload on low VRAM.
    pipe.enable_model_cpu_offload()
    pipe.enable_vae_slicing()
    pipe.enable_attention_slicing()

    _pipe = pipe
    return pipe


def generate_bg_image(prompt: str, output_path: str) -> str:
    """Generate one bg image at 1920x1080, return output_path."""
    pipe = load_pipeline()

    print(f"Prompt: {prompt}")
    print("Generating (FLUX 4 steps — this takes a few minutes on 6GB VRAM)...")

    image = pipe(
        prompt,
        num_inference_steps=INFERENCE_STEPS,
        guidance_scale=GUIDANCE_SCALE,
        width=GEN_WIDTH,
        height=GEN_HEIGHT,
    ).images[0]

    image = image.resize((OUT_WIDTH, OUT_HEIGHT), Image.LANCZOS)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    image.save(output_path, "PNG")
    print(f"Saved: {output_path}")
    return output_path


# ============================================================
# CLI ENTRY
# ============================================================

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: generate_imgs.py <prompt> <output_path>")
        sys.exit(1)

    prompt = sys.argv[1]
    output_path = sys.argv[2]

    generate_bg_image(prompt, output_path)
