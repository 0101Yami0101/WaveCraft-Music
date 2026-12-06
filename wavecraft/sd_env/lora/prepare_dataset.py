"""
Prepare a LoRA training dataset from raw sample images.

Reads images from RAW_DIR, generates BLIP captions, prepends the LoRA trigger
word, resizes to TRAIN_SIZE (center-cropped), and writes the result to
PROCESSED_DIR as image/caption pairs:

    processed/
        0000.png   0000.txt
        0001.png   0001.txt
        ...
        metadata.jsonl

Run from the sd_env venv (Python 3.10):

    sd_env/venv/Scripts/python.exe sd_env/lora/prepare_dataset.py
"""

import os
import json
import sys

os.environ["HF_HOME"] = r"D:\HuggingFace"
from pathlib import Path

from PIL import Image
import torch
from transformers import BlipProcessor, BlipForConditionalGeneration


# ============================================================
# CONFIG
# ============================================================

LORA_DIR       = Path(__file__).resolve().parent
RAW_DIR        = LORA_DIR / "dataset"
PROCESSED_DIR  = LORA_DIR / "processed"

TRIGGER_WORD   = "wcraft_anime"
STYLE_HINT     = "anime style, vibrant colors, cinematic"
TRAIN_SIZE     = 512                       # SD 1.5 native
BLIP_MODEL     = "Salesforce/blip-image-captioning-base"
IMG_EXTS       = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


# ============================================================
# IMAGE PREP
# ============================================================

def center_crop_square(img: Image.Image, size: int) -> Image.Image:
    img = img.convert("RGB")
    w, h = img.size
    scale = size / min(w, h)
    new_w, new_h = int(round(w * scale)), int(round(h * scale))
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - size) // 2
    top  = (new_h - size) // 2
    return img.crop((left, top, left + size, top + size))


# ============================================================
# CAPTIONING
# ============================================================

def load_blip():
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Loading BLIP on {device}...")
    processor = BlipProcessor.from_pretrained(BLIP_MODEL)
    model = BlipForConditionalGeneration.from_pretrained(BLIP_MODEL).to(device)
    model.eval()
    return processor, model, device


def caption_image(img: Image.Image, processor, model, device) -> str:
    inputs = processor(img, return_tensors="pt").to(device)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=40)
    return processor.decode(out[0], skip_special_tokens=True).strip()


# ============================================================
# MAIN
# ============================================================

def main():
    if not RAW_DIR.exists():
        print(f"Raw dataset folder not found: {RAW_DIR}")
        print(f"Create it and drop your sample images there, then re-run.")
        sys.exit(1)

    raw_images = sorted(
        p for p in RAW_DIR.iterdir() if p.suffix.lower() in IMG_EXTS
    )

    if not raw_images:
        print(f"No images found in {RAW_DIR}")
        sys.exit(1)

    print(f"Found {len(raw_images)} images in {RAW_DIR}")
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # Clear all previous processed files
    for old in PROCESSED_DIR.iterdir():
        if old.is_file():
            old.unlink()

    processor, model, device = load_blip()

    metadata = []
    for i, src in enumerate(raw_images):
        stem = src.stem
        img_out = PROCESSED_DIR / f"{stem}.png"
        txt_out = PROCESSED_DIR / f"{stem}.txt"

        try:
            img = Image.open(src)
        except Exception as e:
            print(f"  Skipped {src.name}: {e}")
            continue

        cropped = center_crop_square(img, TRAIN_SIZE)
        raw_caption = caption_image(cropped, processor, model, device)
        full_caption = f"{TRIGGER_WORD} style, {raw_caption}, {STYLE_HINT}"

        cropped.save(img_out, "PNG")
        txt_out.write_text(full_caption, encoding="utf-8")

        metadata.append({"file_name": img_out.name, "text": full_caption})
        print(f"  [{i+1}/{len(raw_images)}] {src.name} -> {img_out.name}")
        print(f"      caption: {full_caption}")

    (PROCESSED_DIR / "metadata.jsonl").write_text(
        "\n".join(json.dumps(m) for m in metadata),
        encoding="utf-8",
    )

    print(f"\nDone. Processed dataset at: {PROCESSED_DIR}")
    print(f"Trigger word: {TRIGGER_WORD}")
    print(f"You can hand-edit any .txt file to fix captions before training.")


if __name__ == "__main__":
    main()
