"""
Anime "live wallpaper" motion for the video background: Wan 2.2 image-to-video.

The artwork is animated for 5 seconds (hair, blinks, breathing, drifting
light), and the clip is played forward then backward, so its end meets its
start with no seam and no blend. The renderer loops that cycle for the
whole song.

Two recipes, same model (Wan 2.2 I2V-A14B):

  lightning  4 steps with the lightx2v "Lightning" add-on. ~3 min on an H100,
             about $0.30 a video. The default.
  full       40 steps, no add-on: the first version you approved. About
             12 min, about $1 a video.

GPU-side only. Imports nothing from the rest of YTAuto, because it runs in
its own slim image; modal_app.py (render_bg_loop) and loopvid.py (the test
tool) both call it.
"""
from pathlib import Path

MODEL = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"
LIGHTNING_REPO = "lightx2v/Wan2.2-Lightning"
LIGHTNING_DIR = "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1"

RECIPES = {
    "lightning": {"steps": 4, "guidance": 1.0, "lightning": True},
    "full": {"steps": 40, "guidance": 3.5, "lightning": False},
}

WIDTH, HEIGHT, FRAMES = 832, 480, 81      # 81 frames = 5 s at the model's 16 fps
# Written at 15 fps, not 16: the video renders at 30 fps, so every frame is
# then shown exactly twice. At 16 fps some frames would show once and some
# twice, a hitch twice a second. The motion runs ~6% slower, which suits it.
CLIP_FPS = 15
SEED = 7                                   # the seed behind the approved renders

PROMPT = (
    "An anime girl. Her hair and loose strands flow and sway in the wind, her eyelids close "
    "and open in a slow natural blink, her eyes glance slightly, her chest rises and falls as "
    "she breathes, her head tilts a little. Glowing particles and sparks float and drift around "
    "her, the light flickers softly. Smooth, natural, clearly visible character animation. "
    "Fixed camera, no zoom."
)
NEGATIVE = (
    "still image, frozen, static, camera movement, zoom, pan, fast motion, morphing, distorted face, "
    "changing face, extra fingers, deformed hands, blurry, flicker, jitter, scene change, text, watermark"
)


def pingpong(frames: list) -> list:
    """Forward then backward, without repeating the two turning frames, so cycling never holds a frame."""
    return list(frames) + list(frames[-2:0:-1])


def animate(image_bytes: bytes, recipe: str = "lightning", prompt: str = PROMPT, seed: int = SEED,
            steps: int | None = None) -> list:
    """5 seconds of motion from the artwork, as 8-bit RGB frames."""
    import io

    import numpy as np
    import torch
    from diffusers import WanImageToVideoPipeline
    from PIL import Image

    r = RECIPES[recipe]
    still = Image.open(io.BytesIO(image_bytes)).convert("RGB").resize((WIDTH, HEIGHT))
    pipe = WanImageToVideoPipeline.from_pretrained(MODEL, torch_dtype=torch.bfloat16)
    if r["lightning"]:
        # One add-on per expert: high-noise on `transformer`, low-noise on `transformer_2`.
        pipe.load_lora_weights(LIGHTNING_REPO, weight_name=f"{LIGHTNING_DIR}/high_noise_model.safetensors",
                               adapter_name="lightning")
        pipe.load_lora_weights(LIGHTNING_REPO, weight_name=f"{LIGHTNING_DIR}/low_noise_model.safetensors",
                               adapter_name="lightning_2", load_into_transformer_2=True)
        pipe.set_adapters(["lightning", "lightning_2"], adapter_weights=[1.0, 1.0])
    pipe.enable_model_cpu_offload()          # two 14B experts + the text encoder don't all fit at once
    out = pipe(
        image=still, prompt=prompt, negative_prompt=NEGATIVE, height=HEIGHT, width=WIDTH,
        num_frames=FRAMES, num_inference_steps=steps or r["steps"],
        guidance_scale=r["guidance"], guidance_scale_2=r["guidance"],
        generator=torch.Generator("cuda").manual_seed(seed),
    ).frames[0]
    return [(np.clip(np.asarray(f), 0, 1) * 255).round().astype("uint8") for f in out]


def write_loop(frames: list, path, fps: int = CLIP_FPS) -> Path:
    """One forward-and-back cycle, near-lossless, for the renderer to loop and upscale."""
    import imageio

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = imageio.get_writer(str(path), fps=fps, codec="libx264", macro_block_size=1, quality=None,
                                pixelformat="yuv420p", ffmpeg_params=["-crf", "14", "-preset", "medium"])
    for f in pingpong(frames):
        writer.append_data(f)
    writer.close()
    return path
