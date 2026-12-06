"""
Anime "live wallpaper" motion for the video background: Wan 2.2 image-to-video.

The artwork is animated for 5 seconds (hair, blinks, breathing, drifting
light), and the clip is played forward then backward, so its end meets its
start with no seam and no blend. The renderer loops that cycle for the
whole song. The motion is kept small (the prompt pins the pose, and
animate_calm re-makes any clip whose optical flow shows a big move).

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

# The pose is pinned in words because Lightning runs at guidance 1.0, which
# skips the negative prompt entirely: for the default recipe, this prompt is
# the only thing asking for restraint. "Clearly visible character animation"
# used to be in here, and it is what licensed the occasional big arm or head move.
PROMPT = (
    "An anime girl, a calm live wallpaper. She holds the same pose the whole time: her body, "
    "shoulders, arms, hands and fingers stay where they are, and her head stays still, facing "
    "the same way. Only small, gentle motion: her hair and loose strands flow and sway softly in "
    "the wind, her eyelids close and open in a slow natural blink, her chest rises and falls "
    "gently as she breathes. Glowing particles and sparks float and drift around her, the light "
    "flickers softly. Subtle, slow, natural movement. Fixed camera, no zoom, no pan."
)
NEGATIVE = (
    "still image, frozen, static, camera movement, zoom, pan, fast motion, large movement, exaggerated "
    "motion, moving arms, waving hands, gesturing, reaching, turning head, head turn, shifting pose, "
    "leaning, dancing, morphing, distorted face, changing face, extra fingers, deformed hands, blurry, "
    "flicker, jitter, scene change, text, watermark"
)

# The guard behind the prompt: a clip in which more than MOTION_LIMIT of the
# picture strays further than MOTION_FAR (a share of the frame's width) from
# where it started is thrown away and made again on the next seed. Measured on
# the published videos: hair, breath and particles score ~0.07, a small arm
# shift ~0.13, the big reaching / whole-body moves 0.38-0.44.
MOTION_FAR = 0.025
MOTION_LIMIT = 0.20
TRIES = 4
# Tries from this one on use STILL_PROMPT, which asks for even less.
STILL_FROM_TRY = 2

# Motion is measured against the first frame, so it builds up through a clip:
# a clip that goes over the limit late usually has a calm opening. Rather
# than throw it all away (on 2026-12-01 "Heads Up" went out as a still after
# three clips scored 0.26, 0.21 and 0.31), its calm opening is kept and
# ping-ponged like a full clip. GOOD_PREFIX is long enough to take at once;
# MIN_PREFIX is the shortest still worth more than the still artwork.
GOOD_PREFIX = 57          # ~3.8 s, ~7.5 s per forward-and-back cycle
MIN_PREFIX = 33           # ~2.2 s, ~4.4 s per cycle

STILL_PROMPT = (
    "An anime girl, an almost motionless live wallpaper, like a held film frame that breathes. "
    "Her whole body, face, head, arms and hands are completely still for the entire clip. "
    "The only movement: a few strands of hair stir very slightly, she blinks once slowly, and a "
    "few faint particles drift. Everything else stays exactly where it is. Locked-off camera, "
    "no zoom, no pan."
)


class TooMuchMotion(RuntimeError):
    pass


def pingpong(frames: list) -> list:
    """Forward then backward, without repeating the two turning frames, so cycling never holds a frame."""
    return list(frames) + list(frames[-2:0:-1])


def _load(recipe: str):
    import torch
    from diffusers import WanImageToVideoPipeline

    pipe = WanImageToVideoPipeline.from_pretrained(MODEL, torch_dtype=torch.bfloat16)
    if RECIPES[recipe]["lightning"]:
        # One add-on per expert: high-noise on `transformer`, low-noise on `transformer_2`.
        pipe.load_lora_weights(LIGHTNING_REPO, weight_name=f"{LIGHTNING_DIR}/high_noise_model.safetensors",
                               adapter_name="lightning")
        pipe.load_lora_weights(LIGHTNING_REPO, weight_name=f"{LIGHTNING_DIR}/low_noise_model.safetensors",
                               adapter_name="lightning_2", load_into_transformer_2=True)
        pipe.set_adapters(["lightning", "lightning_2"], adapter_weights=[1.0, 1.0])
    pipe.enable_model_cpu_offload()          # two 14B experts + the text encoder don't all fit at once
    return pipe


def _still(image_bytes: bytes):
    import io

    from PIL import Image

    return Image.open(io.BytesIO(image_bytes)).convert("RGB").resize((WIDTH, HEIGHT))


def _generate(pipe, still, recipe: str, prompt: str, seed: int, steps: int | None = None) -> list:
    import numpy as np
    import torch

    r = RECIPES[recipe]
    out = pipe(
        image=still, prompt=prompt, negative_prompt=NEGATIVE, height=HEIGHT, width=WIDTH,
        num_frames=FRAMES, num_inference_steps=steps or r["steps"],
        guidance_scale=r["guidance"], guidance_scale_2=r["guidance"],
        generator=torch.Generator("cuda").manual_seed(seed),
    ).frames[0]
    return [(np.clip(np.asarray(f), 0, 1) * 255).round().astype("uint8") for f in out]


def animate(image_bytes: bytes, recipe: str = "lightning", prompt: str = PROMPT, seed: int = SEED,
            steps: int | None = None) -> list:
    """5 seconds of motion from the artwork, as 8-bit RGB frames. One try, unguarded."""
    return _generate(_load(recipe), _still(image_bytes), recipe, prompt, seed, steps)


def calm_length(profile: list[tuple[int, float]], total: int, limit: float = MOTION_LIMIT) -> int:
    """How many frames from the start stay within `limit` (all of them if none goes over)."""
    return next((i for i, share in profile if share > limit), total)


def animate_calm(image_bytes: bytes, recipe: str = "lightning", tries: int = TRIES) -> tuple[list, float, int]:
    """
    Like animate, but guarded against big moves. Per try (a new seed each
    time, and the stiller prompt from STILL_FROM_TRY on):

      - a clip within MOTION_LIMIT throughout is used whole;
      - a clip that only goes over late is cut to its calm opening and used
        at once if that's at least GOOD_PREFIX frames;
      - otherwise the next try.

    After the last try, the longest calm opening of at least MIN_PREFIX
    frames is used. Returns (frames, score, seed). Raises TooMuchMotion only
    if no try had even that: the still artwork beats a flailing loop.
    """
    pipe, still = _load(recipe), _still(image_bytes)
    scores, best = [], None                     # best: (frames, score, seed) of the longest calm opening
    for n, seed in enumerate(range(SEED, SEED + tries)):
        prompt = STILL_PROMPT if n >= STILL_FROM_TRY else PROMPT
        frames = _generate(pipe, still, recipe, prompt, seed)
        profile = motion_profile(frames)
        score = max((s for _, s in profile), default=0.0)
        scores.append(score)
        calm = calm_length(profile, len(frames))
        print(f"  Wan loop, seed {seed}{' (stiller prompt)' if prompt is STILL_PROMPT else ''}: "
              f"motion {score:.3f} (limit {MOTION_LIMIT}), calm for {calm}/{len(frames)} frames")
        if score <= MOTION_LIMIT:
            return frames, score, seed
        calm_score = max((s for i, s in profile if i < calm), default=0.0)
        if calm >= MIN_PREFIX and (best is None or calm > len(best[0])):
            best = (frames[:calm], calm_score, seed)
        if calm >= GOOD_PREFIX:
            break
    if best:
        print(f"  Wan loop: using the calm first {len(best[0])} frames of seed {best[2]}")
        return best
    raise TooMuchMotion(f"every try moved too much too soon (motion {', '.join(f'{s:.2f}' for s in scores)}; "
                        f"limit {MOTION_LIMIT})")


def motion_profile(frames: list) -> list[tuple[int, float]]:
    """
    [(frame index, share of the picture moved)] through the clip: the share
    (0-1) that has strayed further than MOTION_FAR from where it was in the
    first frame. Optical flow, not pixel difference: the model re-renders
    texture and light every frame, which a pixel difference counts as motion.
    Hair and drifting particles cover little area; a moved arm, a turned head
    or the whole figure shifting covers a lot.
    """
    import cv2
    import numpy as np

    def grey(f):
        return cv2.resize(cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_RGB2GRAY), (WIDTH // 2, HEIGHT // 2),
                          interpolation=cv2.INTER_AREA)

    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    first, out = grey(frames[0]), []
    for i in range(2, len(frames), 4):
        moved = np.linalg.norm(flow.calc(first, grey(frames[i]), None), axis=2) / first.shape[1]
        out.append((i, float((moved > MOTION_FAR).mean())))
    return out


def motion_score(frames: list) -> float:
    """The largest share of the picture that strays too far, at any point in the clip."""
    return max((share for _, share in motion_profile(frames)), default=0.0)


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
