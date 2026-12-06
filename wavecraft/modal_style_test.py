"""
Throwaway style probe — does an anime-specialised SDXL checkpoint reproduce
the look of sd_env/lora/dataset well enough to replace the Cloudflare Flux
artwork step?

Deliberately a separate app from modal_app.py so the deployed daily cron is
untouched while we judge the output.

    modal run modal_style_test.py
"""
import modal

app = modal.App("ytauto-style-test")

MODEL_REPO = "Laxhar/noobai-XL-1.1"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "torch",
        "diffusers>=0.31",
        "transformers>=4.44",
        "accelerate>=0.34",
        "safetensors",
        "sentencepiece",
        "peft",
        "huggingface_hub",
    )
    # Bake the weights into the image layer: cached forever, costs nothing
    # against the 10 GB free Volume tier, and no re-download per run.
    .run_commands(
        "python -c \"from huggingface_hub import snapshot_download; "
        # Skip the standalone single-file checkpoint: the diffusers folders
        # below it are the same weights, and pulling both doubles the download.
        f"snapshot_download('{MODEL_REPO}', ignore_patterns=['NoobAI-XL-v1.1.safetensors'])\"",
        gpu="L4",
    )
)

# NoobAI/Illustrious are danbooru-tag driven — comma-separated tags, with
# quality tags up front. Prose prompts (what the pipeline feeds Flux today)
# underperform badly on these models.
QUALITY = "masterpiece, best quality, amazing quality, very aesthetic, absurdres, newest"

STYLE = (
    "dark fantasy, gothic, extremely detailed, intricate detail, ornate lace, "
    "filigree, chains, jewelry, detailed fabric texture, "
    "dramatic rim lighting, backlighting, glowing light, volumetric lighting, "
    "dark background, night, deep shadows, high contrast, "
    "floating particles, embers, glowing particles, atmospheric haze, "
    "depth of field, bokeh, cinematic, film grain, "
    "detailed face, detailed eyes, realistic skin texture"
)

NEGATIVE = (
    "worst quality, low quality, bad quality, lowres, jpeg artifacts, "
    "flat color, flat shading, cel shading, simple background, plain background, "
    "bad anatomy, bad hands, extra digits, watermark, signature, text, "
    "bright, daylight, washed out, oversaturated"
)

SCENES = [
    "1girl, solo, silver hair, long hair, torn crimson coat, black gloves, "
    "holding cracked hourglass, looking down, melancholy, upper body, "
    "rain, wet street, distant neon lights, magenta lighting",

    "1girl, solo, black hair, tattered black gown, holding shattered porcelain mask, "
    "looking at viewer, sorrowful, upper body, ruined throne room, "
    "broken stained glass, cold blue light, golden rim light",

    "1girl, solo, white hair, dark ornate armor, glowing red heart in cupped hands, "
    "looking down, upper body, dark cathedral, purple and crimson lighting, embers",
]


@app.function(image=image, gpu="L4", timeout=1800)
def generate() -> list[bytes]:
    import io

    import torch
    from diffusers import StableDiffusionXLPipeline

    print("loading pipeline...")
    # No variant="fp16" — this repo ships plain safetensors only; the dtype
    # arg still casts them to half precision on load.
    pipe = StableDiffusionXLPipeline.from_pretrained(
        MODEL_REPO, torch_dtype=torch.float16, use_safetensors=True
    ).to("cuda")
    pipe.set_progress_bar_config(disable=True)

    out = []
    for i, scene in enumerate(SCENES):
        prompt = f"{QUALITY}, {scene}, {STYLE}"
        print(f"[{i + 1}/{len(SCENES)}] generating...")
        img = pipe(
            prompt=prompt,
            negative_prompt=NEGATIVE,
            width=1344,
            height=768,          # 16:9-ish, SDXL-friendly dims
            num_inference_steps=28,
            guidance_scale=5.0,
        ).images[0]
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        out.append(buf.getvalue())
        print(f"    done: {img.size}")
    return out


@app.local_entrypoint()
def main():
    import os
    import pathlib

    outdir = pathlib.Path(os.environ["TEMP"]) / "style_test"
    outdir.mkdir(parents=True, exist_ok=True)
    for i, blob in enumerate(generate.remote()):
        path = outdir / f"noobai_{i}.png"
        path.write_bytes(blob)
        print("saved", path)
