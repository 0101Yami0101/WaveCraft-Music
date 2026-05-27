"""
Train a LoRA adapter on the processed dataset.

Reads image/caption pairs from PROCESSED_DIR (written by prepare_dataset.py)
and trains a LoRA adapter on top of SD 1.5's UNet using peft + diffusers.

The trained adapter is saved to WEIGHTS_DIR and is loaded at inference time
by sd_env/generate_imgs.py via pipe.load_lora_weights(WEIGHTS_DIR).

Run from the sd_env venv (Python 3.10):

    sd_env/venv/Scripts/python.exe sd_env/lora/train_lora.py
"""

import math
import os
import random

os.environ["HF_HOME"] = r"D:\HuggingFace"
from pathlib import Path

import torch
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader

from PIL import Image
from torchvision import transforms

from diffusers import (
    AutoencoderKL,
    DDPMScheduler,
    StableDiffusionPipeline,
    UNet2DConditionModel,
)
from transformers import CLIPTextModel, CLIPTokenizer
from peft import LoraConfig, get_peft_model
from peft.utils import get_peft_model_state_dict
from diffusers.utils import convert_state_dict_to_diffusers


# ============================================================
# CONFIG
# ============================================================

LORA_DIR       = Path(__file__).resolve().parent
PROCESSED_DIR  = LORA_DIR / "processed"
WEIGHTS_DIR    = LORA_DIR / "weights" / "wcraft_anime"

BASE_MODEL     = "stablediffusionapi/anything-v5"
TRAIN_SIZE     = 512
BATCH_SIZE     = 1
LR             = 1e-4
EPOCHS         = 40               # ~40 epochs on ~60 images ≈ 2400 steps
LORA_RANK      = 16
LORA_ALPHA     = 16
SEED           = 42
LOG_EVERY      = 50

DEVICE         = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE          = torch.float16 if DEVICE == "cuda" else torch.float32


# ============================================================
# DATASET
# ============================================================

class CaptionedImageDataset(Dataset):
    def __init__(self, root: Path, tokenizer, size: int = 512):
        self.root = root
        self.tokenizer = tokenizer
        self.size = size

        self.items = []
        for img_path in sorted(root.glob("*.png")):
            txt_path = img_path.with_suffix(".txt")
            if txt_path.exists():
                self.items.append((img_path, txt_path))

        if not self.items:
            raise RuntimeError(f"No image/caption pairs in {root}")

        self.tf = transforms.Compose([
            transforms.Resize(size, interpolation=transforms.InterpolationMode.LANCZOS),
            transforms.CenterCrop(size),
            transforms.RandomHorizontalFlip(),
            transforms.ToTensor(),
            transforms.Normalize([0.5], [0.5]),
        ])

    def __len__(self):
        return len(self.items)

    def __getitem__(self, idx):
        img_path, txt_path = self.items[idx]
        img = Image.open(img_path).convert("RGB")
        pixel_values = self.tf(img)
        caption = txt_path.read_text(encoding="utf-8").strip()

        tokens = self.tokenizer(
            caption,
            max_length=self.tokenizer.model_max_length,
            padding="max_length",
            truncation=True,
            return_tensors="pt",
        )
        return {
            "pixel_values": pixel_values,
            "input_ids": tokens.input_ids[0],
        }


# ============================================================
# TRAIN
# ============================================================

def main():
    random.seed(SEED)
    torch.manual_seed(SEED)

    if not PROCESSED_DIR.exists():
        raise RuntimeError(
            f"Processed dataset not found at {PROCESSED_DIR}. "
            f"Run prepare_dataset.py first."
        )

    WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Device: {DEVICE}, dtype: {DTYPE}")
    print(f"Loading base model: {BASE_MODEL}")

    tokenizer = CLIPTokenizer.from_pretrained(BASE_MODEL, subfolder="tokenizer")
    text_encoder = CLIPTextModel.from_pretrained(BASE_MODEL, subfolder="text_encoder").to(DEVICE, dtype=DTYPE)
    vae = AutoencoderKL.from_pretrained(BASE_MODEL, subfolder="vae").to(DEVICE, dtype=DTYPE)
    unet = UNet2DConditionModel.from_pretrained(BASE_MODEL, subfolder="unet").to(DEVICE)
    noise_scheduler = DDPMScheduler.from_pretrained(BASE_MODEL, subfolder="scheduler")

    text_encoder.requires_grad_(False)
    vae.requires_grad_(False)
    unet.requires_grad_(False)

    # Attach LoRA adapters to UNet attention layers
    lora_config = LoraConfig(
        r=LORA_RANK,
        lora_alpha=LORA_ALPHA,
        init_lora_weights="gaussian",
        target_modules=["to_k", "to_q", "to_v", "to_out.0"],
    )
    unet = get_peft_model(unet, lora_config)
    unet.print_trainable_parameters()
    unet.to(DEVICE)

    dataset = CaptionedImageDataset(PROCESSED_DIR, tokenizer, size=TRAIN_SIZE)
    loader = DataLoader(dataset, batch_size=BATCH_SIZE, shuffle=True, num_workers=0)
    print(f"Training samples: {len(dataset)}")

    optimizer = torch.optim.AdamW(
        [p for p in unet.parameters() if p.requires_grad],
        lr=LR,
    )

    total_steps = EPOCHS * math.ceil(len(dataset) / BATCH_SIZE)
    print(f"Training {EPOCHS} epochs = {total_steps} steps")

    step = 0
    unet.train()
    for epoch in range(EPOCHS):
        for batch in loader:
            pixel_values = batch["pixel_values"].to(DEVICE, dtype=DTYPE)
            input_ids = batch["input_ids"].to(DEVICE)

            with torch.no_grad():
                latents = vae.encode(pixel_values).latent_dist.sample() * vae.config.scaling_factor

            # VAE/text_encoder are in fp16 (frozen) but the LoRA-wrapped UNet
            # stays in fp32 for stable gradient updates. Cast inputs to fp32.
            latents = latents.to(torch.float32)

            noise = torch.randn_like(latents)
            bsz = latents.shape[0]
            timesteps = torch.randint(
                0, noise_scheduler.config.num_train_timesteps,
                (bsz,), device=DEVICE,
            ).long()
            noisy_latents = noise_scheduler.add_noise(latents, noise, timesteps)

            with torch.no_grad():
                encoder_hidden_states = text_encoder(input_ids)[0]
            encoder_hidden_states = encoder_hidden_states.to(torch.float32)

            model_pred = unet(
                noisy_latents,
                timesteps,
                encoder_hidden_states=encoder_hidden_states,
            ).sample

            if noise_scheduler.config.prediction_type == "epsilon":
                target = noise
            else:
                target = noise_scheduler.get_velocity(latents, noise, timesteps)

            loss = F.mse_loss(model_pred.float(), target.float(), reduction="mean")
            loss.backward()
            optimizer.step()
            optimizer.zero_grad()

            step += 1
            if step % LOG_EVERY == 0 or step == 1:
                print(f"  step {step}/{total_steps}  epoch {epoch+1}/{EPOCHS}  loss {loss.item():.4f}")

    # Save LoRA weights in diffusers-compatible format.
    # get_peft_model_state_dict returns keys like "base_model.model.X";
    # strip that prefix so pipe.load_lora_weights() sees plain "X" paths.
    raw_state = get_peft_model_state_dict(unet)
    stripped = {k.replace("base_model.model.", ""): v for k, v in raw_state.items()}
    unet_lora_state = convert_state_dict_to_diffusers(stripped)
    StableDiffusionPipeline.save_lora_weights(
        save_directory=str(WEIGHTS_DIR),
        unet_lora_layers=unet_lora_state,
        safe_serialization=True,
    )

    print(f"\nLoRA weights saved to: {WEIGHTS_DIR}")
    print(f"Inference will load from this directory automatically.")


if __name__ == "__main__":
    main()
