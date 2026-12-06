# YTAuto

Home for the YouTube automation projects, one folder per channel.

| Folder | Channel | What it makes |
|---|---|---|
| [wavecraft/](wavecraft/) | WaveCraft Music | A daily AI song with anime artwork, its music video and Short, uploaded and shared automatically. See [wavecraft/README.md](wavecraft/README.md). |
| [omnitek/](omnitek/) | OmniteK (in development) | Explainers on trending tech topics, plus Shorts. See [omnitek/PLAN.md](omnitek/PLAN.md) and [omnitek/README.md](omnitek/README.md). |

## Conventions

- **Each project is self-contained**: its own code, `venv`, `.env`, `data/`, `.gitignore` and
  Modal app. Run everything from inside the project's folder, for example:

  ```
  cd wavecraft
  modal deploy modal_app.py
  python art_agent.py --now
  ```

- **New channel = new sibling folder** (e.g. `tech-news/`). Shared code is pulled out into a common
  folder only when a second project actually needs it, so the split follows real reuse.
- **Modal**: each project uses its own app, secret and volume names. The free plan allows 5
  scheduled jobs across the whole workspace and WaveCraft uses 3, so a second scheduled channel
  needs its jobs merged into one dispatcher.
- `.github/` stays here at the root (GitHub only reads it here); each workflow sets
  `working-directory` to its project's folder.
