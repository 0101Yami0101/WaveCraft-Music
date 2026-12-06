# Running YTAuto in the cloud

The pipeline no longer needs your PC. Four things that were workstation-only
were replaced:

| Was | Now | Cost |
|---|---|---|
| Selenium driving a logged-in chatgpt.com for DALL·E 3 | Together AI `FLUX.1-schnell-Free` | free |
| Ollama `mistral:7b-instruct` | Gemini 2.5 Flash (1500 req/day) | free |
| Stable Video Diffusion for a 1.5 s loop | seamless ffmpeg zoom/drift | free |
| numpy 1080p render + MoviePy logo pass | one ffmpeg graph | ~10× faster |

Music generation is the only step that still wants a GPU. Pick a route below.

---

## Route A — Modal (recommended, $0)

Modal's Starter plan carries **$30 of compute credit that resets monthly**, no
card required, and allows GPUs plus 5 deployed crons. A daily run costs about
$0.20, so this is free with roughly 4× headroom for retries.

```bash
pip install modal && modal setup

# Mint YouTube credentials once, on your machine:
python -m upload.upload_vid --auth      # prints the JSON to paste below

modal secret create ytauto \
  GEMINI_API_KEY=...        \
  TOGETHER_API_KEY=...      \
  MUSIC_BACKEND=fal         \
  FAL_KEY=...               \
  YOUTUBE_TOKEN_JSON='{"token":...}'

modal run modal_app.py       # one run now, logs streamed to your terminal
modal deploy modal_app.py    # arm the 03:00 UTC daily cron
```

Change the schedule with `YTAUTO_CRON` (UTC, standard cron syntax) before
deploying.

### Using your own AceStep instead of fal

Set `MUSIC_BACKEND=local` in the secret. `modal_app.py` then dispatches the
audio step to a GPU function that installs AceStep, runs your Gradio server
inside the container, and drives it with the **existing** `gradio_client` code
— so your tuned parameter set produces exactly what it does locally.

Two caveats, stated plainly:

- **I could not test this path from here** — it needs a Modal account and a
  first run that downloads the checkpoints. The CPU path is fully tested; treat
  the GPU path as a scaffold to verify on your first `modal run`.
- The checkpoints land on the Volume, whose **free tier is 10 GB**. AceStep
  v1.5-turbo plus the 0.6B LM is close to that. Overflow bills at $0.15/GB-month,
  so a few GB over costs pennies — but it is not strictly $0.
- Pin `ACESTEP_GIT_REF` to a tag you have tested rather than tracking `main`.

---

## Route B — GitHub Actions (~$1/month, no GPU)

A **public** repo gets unlimited free Actions minutes, so the compute is free
and only the music is paid: fal.ai's hosted ACE-Step at $0.0002 per audio
second, about **$0.036 a song, ~$1.08/month**.

Add these repository secrets: `GEMINI_API_KEY`, `TOGETHER_API_KEY`, `FAL_KEY`,
`YOUTUBE_TOKEN_JSON`. Then `.github/workflows/daily.yml` runs at 03:00 UTC, and
`workflow_dispatch` lets you trigger a run by hand with a custom prompt.

On a **private** repo the Free plan gives 2000 minutes/month, which a daily run
of this length will exhaust. Make the repo public or use Route A.

The workflow's last step appends to `data/runs.log` and commits it. That is
deliberate: GitHub disables scheduled workflows on a public repo after 60 days
with no activity, and the daily commit resets that clock.

---

## Getting the API keys

| Key | Where | Free tier |
|---|---|---|
| `GEMINI_API_KEY` | aistudio.google.com/apikey | 1500 req/day on 2.5-flash |
| `TOGETHER_API_KEY` | api.together.xyz/settings/api-keys | `FLUX.1-schnell-Free`, 10 req/min |
| `GROQ_API_KEY` | console.groq.com/keys | 30 req/min — LLM fallback |
| `FAL_KEY` | fal.ai/dashboard/keys | paid, ~$0.036/song |

The pipeline makes 2–4 LLM calls and 1 image call per run, so every free tier
above has hundreds of times the headroom for one song a day.

---

## Verification notes

Measured on this machine, 150-second song, 1920×1080 @ 30 fps:

- **Render time**: 164 s, versus ~27 min for the old two-stage path
  (128 s waveform + 88 s MoviePy for a *20 s* clip, scaled up).
- **Blend fidelity**: the ffmpeg overlay chain matches the old float32 maths to
  a max of 2/255 on 3 pixels in 172,800 — pure 8-bit rounding.
- **Glow downscaling**: `RENDER_GLOW_SCALE=0.5` scores 45.7 dB PSNR against a
  full-resolution render; 0.25 scores 45.3, meaning nearly all of that gap is
  the two independent x264 encodes rather than the downscaling. Set `1.0` for
  bit-exact parity.
- **Output bitrate**: ~10 Mbps at CRF 17, up from the old path's 3.7 Mbps —
  MoviePy's default re-encode was silently throwing away quality. Raise
  `RENDER_X264_CRF` if you want smaller files.
- **Background motion**: 2× supersampling takes the per-frame motion minimum
  from 0.00 (frozen frames, visible stutter) to 0.58 and cuts jitter ~3×. 4×
  measured no better.

Two pre-existing bugs surfaced and were fixed along the way: the old renderer
consumed background frame 0 for colour extraction and then composited from
frame 1 (a one-frame offset), and `seewav_standalone` crashed printing `✓` to a
cp1252 console.

---

## Local runs still work

`MUSIC_BACKEND=local`, `LLM_BACKEND=ollama`, `BG_MOTION=svd` restores the
original all-local behaviour. Nothing was removed — `fg_process/logo_overlay.py`
and `seewav_standalone.visualize` are still there if you want to A/B the old
renderer. Copy `.env.example` to `.env` to configure.
