# YTAuto

AI music generation and processing → YouTube upload automation pipeline.

One command produces a finished, uploaded music video: song, cover artwork,
thumbnail, animated background, waveform vignette, logo auras, upload.

```bash
cp .env.example .env     # fill in the keys for the backends you pick
python main.py           # or: python main.py "Punk rock song about dreams"
```

## Pipeline

| Step | Module | What it does |
|---|---|---|
| 1 | `services/music.py` | Song + lyrics (local AceStep, or hosted) |
| 2 | `bg_process/bg.py` | Scene prompt, metadata, artwork, thumbnail, motion clip |
| 3 | `visuals/render.py` | Vignette pulse + logo auras + audio, one ffmpeg encode |
| 4 | `upload/upload_vid.py` | YouTube upload + thumbnail |

Every step is checkpointed to `data/checkpoints`, so an interrupted run
resumes at the step that failed instead of starting over.

## Backends

Each stage is swappable by environment variable, so the same code runs fully
local on a workstation or entirely on hosted free tiers in a container.

| Variable | Options |
|---|---|
| `MUSIC_BACKEND` | `local` (AceStep + CUDA) · `fal` (hosted) |
| `LLM_BACKEND` | `gemini` · `groq` · `ollama` |
| `IMAGE_BACKEND` | `together` · `cloudflare` |
| `BG_MOTION` | `ffmpeg` · `svd` |

## Running it in the cloud

See **[CLOUD.md](CLOUD.md)** — daily unattended runs on Modal for $0, or on
GitHub Actions for about $1/month. Includes the measured render benchmarks and
quality verification.
