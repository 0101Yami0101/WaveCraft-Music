"""
Try the background loop on one image, rendered on Modal, sent to Telegram.

The pipeline itself makes these in modal_app.render_bg_loop; this is only
for trying a recipe, image or prompt by hand. Both use wan_loop.py.

    modal run loopvid.py --image data/shared/xxx_bg.png                  # Lightning, 4 steps (~$0.30)
    modal run loopvid.py --image data/shared/xxx_bg.png --recipe full    # the 40-step version (~$1)

What was tried and dropped, so it isn't tried again:
  - First and last frame both pinned to the artwork: the model keeps still.
  - LTX-Video: barely moves, or melts the face when pushed.
  - Wan first-and-last-frame model, however it was used (a closing leg, anchor
    poses, a short bridge): stiff and rushed next to the image-to-video motion.
  - Chaining image-to-video segments: the pose drifts further with each one.
  - A cross-dissolve at the join: shows a double image of the face and flute.
"""
import os

import modal

APP_NAME = os.environ.get("YTAUTO_MODAL_APP", "ytauto")

app = modal.App(f"{APP_NAME}-loopvid")
volume = modal.Volume.from_name(f"{APP_NAME}-data", create_if_missing=True)
secrets = [modal.Secret.from_name(APP_NAME)]

# Same layers as modal_app.wan_image, so the two share one cached build.
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git")
    .pip_install(
        "torch==2.7.1", "diffusers>=0.35", "transformers>=4.50", "accelerate",
        "sentencepiece", "ftfy", "protobuf", "imageio", "imageio-ffmpeg",
        "Pillow", "requests", "huggingface_hub", "numpy",
    )
    .env({"HF_HOME": "/data/hf", "HF_HUB_ENABLE_HF_TRANSFER": "0"})
    .pip_install("peft")
    .pip_install("fastapi")
    .pip_install("opencv-python-headless>=4.10,<5")
    .add_local_python_source("wan_loop")
)


def _send(video_path: str, caption: str) -> str:
    """Telegram the clip to the bot's owner."""
    import json
    from pathlib import Path

    import requests

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    try:
        owner = int(json.loads(Path("/data/telegram/owner_id.json").read_text())["owner_id"])
    except Exception:
        owner = None
    if not (token and owner):
        return "no Telegram token/owner on the Volume; clip left at /data/loopvid/"
    with open(video_path, "rb") as fh:
        body = requests.post(
            f"https://api.telegram.org/bot{token}/sendVideo",
            data={"chat_id": owner, "caption": caption, "supports_streaming": "true"},
            files={"video": (Path(video_path).name, fh, "video/mp4")}, timeout=300,
        ).json()
    return "sent to Telegram" if body.get("ok") else f"Telegram refused it: {body.get('description')}"


@app.function(image=image, gpu="H100", volumes={"/data": volume}, secrets=secrets,
              timeout=3600, memory=98304)
def make_loop(image_bytes: bytes, recipe: str, prompt: str, seed: int, seconds: int) -> str:
    import subprocess
    import time

    import wan_loop

    t0 = time.time()
    frames = wan_loop.animate(image_bytes, recipe, prompt or wan_loop.PROMPT, seed)
    took = time.time() - t0
    motion = wan_loop.motion_score(frames)
    cycle =wan_loop.write_loop(frames, f"/data/loopvid/try_{recipe}_s{seed}_cycle.mp4")
    looped = cycle.with_name(f"try_{recipe}_s{seed}_{seconds}s.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(cycle),
                    "-t", str(seconds), "-vf", "scale=1280:720:flags=lanczos,format=yuv420p",
                    "-c:v", "libx264", "-crf", "18", "-movflags", "+faststart", "-an", str(looped)],
                   check=True)
    volume.commit()
    note = _send(str(looped), f"[Wan 2.2 loop, {recipe}] {len(frames)} frames, forward and back, "
                              f"repeated to {seconds}s. Generated in {took:.0f}s. Motion {motion:.3f} "
                              f"(the pipeline re-makes anything over {wan_loop.MOTION_LIMIT}).")
    return f"{len(frames)} frames in {took:.0f}s, motion {motion:.3f}; {note}"


@app.local_entrypoint()
def main(image: str, recipe: str = "lightning", prompt: str = "", seed: int = 7, seconds: int = 20):
    from pathlib import Path

    print(make_loop.remote(Path(image).read_bytes(), recipe, prompt, seed, seconds))
