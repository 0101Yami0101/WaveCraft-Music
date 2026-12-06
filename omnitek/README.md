# OmniteK

A tech explainer channel: each episode explains one trending tech topic. The full design is in
[PLAN.md](PLAN.md); this file tracks what's built.

## Status

| Phase | What | State |
|---|---|---|
| 0 | Safe intake (every download goes through it) | **Done**: tests + cloud self-test |
| 1 | Topic discovery + Telegram picker | **Code done**: tests + real collection in the cloud; goes live after the parked steps |
| 2 | Research (fact sheet) + script + Telegram approval | **Code done**: tests; real Gemini run via `script_test` |
| 3 | Voice (Kokoro) + animated render (Remotion) | **Code done**: tests; first episode rendered in the cloud |
| 4 | Real media (illustrations, screenshots, stock b-roll) + thumbnail | **Code done**: tests; tested in the cloud (10 scenes) |
| 4b | Motion library (characters, icons, motion templates, transitions, Lottie) | **Code done**: tests; preview render pending |
| 5-7 | Shorts + publishing, MCP, analytics | Planned |

## Parked: steps outside the code (do when ready to go live)

1. **Telegram bot:** done 2026-12-05 (@omnitek_bot).
2. **Modal secrets** (done 2026-12-05):
   - `omnitek` holds OmniteK's own entries, stored as `OMNITEK_SECRET_<NAME>`: the bot token and webhook password
     (later also the YouTube login).
   - The Gemini key is reused from WaveCraft's `ytauto` secret. At container start `_own_secrets()` in `modal_app.py`
     drops every other WaveCraft entry and puts OmniteK's own entries under their usual names.
3. **Pause WaveCraft's crons first** (Modal allows 5; WaveCraft has 3, OmniteK adds `discover` and `tick`).
4. **Deploy and link the bot:** `modal deploy modal_app.py`, then
   `modal run modal_app.py::connect_bot --url <telegram_webhook URL printed by the deploy>`, then send
   `/start` to the bot (the first sender becomes its owner).
5. **YouTube upload login** (once, at the PC; reuses WaveCraft's Google login app, so there's no new Google Cloud
   setup, and WaveCraft's Python, so nothing is installed):
   `..\wavecraft\venv\Scripts\python.exe tools\youtube_login.py`. It opens a browser: choose the OmniteK channel.
   The token goes straight into the Modal secret `omnitek-youtube`. Approved videos then upload by themselves
   (`/set upload_privacy public|unlisted|private`).
6. **PARKED (owner, 2026-12-05): a separate billed Gemini key for the Google Search step only.** Search
   grounding is "not available" on the free tier (it answers 429), so research currently uses free, keyless sources:
   Gemini-picked search terms, Bing News + Hacker News search, and Wikipedia (`research/gather.py`). The plan:
   - a key from a Google project with billing enabled (OmniteK's own project, not another business's), stored as its
     own Modal secret and used ONLY by `gather.grounded_urls`;
   - every other Gemini call keeps the free key, because billing moves a whole project to paid tokens (about
     $7/month for our usage, about $14/month from 2027-01-01, when Gemini 3.6 Flash prices double);
   - cost of the search-only key: 5,000 searches/month are free on the paid tier (one Short a day uses roughly
     30-120), so only that one small call's tokens are billed: a few cents a month.
   Not set up yet. When it is: add the secret, point `grounded_urls` at it, deploy.
7. **Stock footage keys (free):** a Pexels API key and/or a Pixabay API key, added to the `omnitek` secret as
   `PEXELS_API_KEY` / `PIXABAY_API_KEY`. Until then b-roll scenes become AI illustrations.

## Topics (`topics/`, Phase 1)

- `sources.py`: Hacker News, Hugging Face papers, and RSS from tech news and AI labs, fetched
  only through the intake. No standalone GitHub search: its "rising repos" were fake-star malware
  lures (2026-11-30); projects arrive when a trusted source links to them.
- `scoring.py`: Gemini groups and scores candidates (shown to it as untrusted text); the code
  enforces the rules: off-limits topics, unknown references and repeats of covered topics are dropped.
- `picker.py`: one record per publishing day: suggested, then picked / auto-picked / skipped.
  `tick` (every 30 min) auto-picks #1 at the deadline. `/topic <idea>` queues your own.
- `bot.py`: `/topics /pick /skip /topic /discover /status /settings /set`, plus pick buttons.
  Only the owner is answered; the webhook refuses calls without the secret header.

## Safe intake (`intake/`)

The only way anything from the internet enters the project. It runs in its own Modal
container with **no secrets and no storage**, so a bad download has nothing to steal and
nowhere to go.

- `fetch_text(url)`: readable text from any public https site; never a file.
- `fetch_media(url, kind)`: image, video or audio, from the allowlisted sites only
  (`intake/policy.py`): checked for what it really is, size and length capped, scanned with
  ClamAV, and **re-encoded into a brand-new file**.
- `as_untrusted(text, url)` + `UNTRUSTED_RULE`: how fetched text is shown to an LLM.
- `intake/models.py`: AI weights only as safetensors/GGUF, pinned to a commit.

## Research and script (`research/`, `script/`, `episodes/`, Phase 2)

- `research/gather.py`: reads the topic's own sources (+ the arXiv page of a paper), pages found by
  Gemini's Google Search grounding (optional), and Wikipedia background, all through the intake.
- `research/factsheet.py`: numbered claims, each tied to a source; claims citing nothing real are
  dropped, and fewer than 6 sourced facts means no episode (better none than a thin one).
- `script/writer.py`: outline (rotating structure) → scenes → fact check → spoken edit. Then code
  checks: unknown fact ids dropped, broken visuals repaired (`script/scenes.py`), every spoken number
  must be in the fact sheet (one repair pass; anything left is flagged for your approval), clichés flagged.
- `episodes/runner.py`: topic_picked → researching → scripting → script_ready → approved (or
  auto-approved after `script_approve_hours`). Failures retry hourly up to 3 times; a run that dies
  mid-way is picked up again. `/rewrite <note>` re-scripts from the same research.
- Telegram: the script arrives as a summary (hook, chapters, things to check) plus the full text
  as a file, with Approve / Rewrite / Skip.

Until OmniteK has its own secret, `script_test` borrows WaveCraft's Gemini key and strips every
other variable (Telegram, YouTube) from it first.

## Voice and video (`voice/`, `video/`, `render/`, Phase 3)

- `voice/speak.py`: Kokoro (open, Apache 2.0) via its **ONNX** build: the official weights are pickle
  files, which our model rules refuse. Both model files are pinned by SHA-256 and checked on every run.
- `voice/timeline.py` + `voice/mix.py`: scenes placed on a timeline (pauses between scenes and longer
  ones between chapters), one narration track normalised to YouTube's -14 LUFS, and YouTube chapters.
- `video/themes.py`: palette, font and background motif rolled per episode, never the same as the
  last ones (against the "template" look).
- `render/`: the Remotion project, one animated component per scene type, with a slow push-in so
  nothing is ever still. npm packages are locked by `render/package-lock.json` (generated in the
  cloud by `tools/lock_render.py`) and installed only in the cloud, without install scripts.
  Media scenes show a placeholder card until Phase 4.

## Media (`media/`, Phase 4)

- `media/gather.py`: real media for each media scene, with fallbacks (a failed screenshot or missing
  stock footage becomes an illustration; a failed illustration keeps the placeholder card). Stock
  footage credits go in the description.
- Illustrations: **Z-Image-Turbo** (Apache 2.0, ungated) on an L40S, safetensors only, pinned to a commit
  and checked by the model rules at image build. No Hugging Face login needed.
- `media/screenshot.py`: a real browser in its own no-secrets, no-storage container; page requests to
  private/internal addresses are blocked, downloads disabled, cookie banners hidden.
- `media/stock.py`: Pexels/Pixabay search runs where the keys are; the files themselves come through
  the intake (allowlisted CDNs, scanned, re-encoded).
- `render/src/Thumbnail.tsx`: 1280x720 thumbnail (illustration + big subject text), rendered as a still.
- `ai_clip` scenes are illustrations with stronger camera motion for now; real AI video clips are a later step.

## Motion library (`render/src/motion/`, Phase 4b)

The look is an animated infographic, not a slideshow: the picture shows the idea while the narration
explains it. Everything is drawn in code, so there's nothing to download and no per-scene GPU cost.

- `Character.tsx`: our own flat characters. A pose (talk, point, wave, think, celebrate, shrug, walk)
  moves the hands each frame and a two-bone solver places the elbows; eyes blink, the mouth talks. The
  look (skin, hair, clothes) comes from the episode title, so each episode keeps one host.
- `icons.tsx`: Lucide icons (MIT) in springy badges. `script/scenes.py` lists the names the script may
  use; `tools/lock_render.py` checks they all exist in the locked lucide-react version.
- `templates.tsx`: `explain` (host + icons), `flow` (steps, arrows, travelling particles), `count`
  (icons multiplying + counter), `versus` (winner grows), `meter` (gauge), `orbit` (hub + satellites),
  `character` (host acting the moment + props + a short caption). Diagram nodes get icons too.
- `transitions.tsx`: slide, wipe, zoom, circle reveal between scenes (each scene overlaps the next by 12 frames).
- `LottieScene.tsx` + `intake/lottie.py`: Lottie files play only after cleaning: expressions (JavaScript),
  image/font URLs and text/audio layers are removed, and size, length and nesting are capped.
- Rules in code (`script/scenes.py`): text cards (title, bullets, stat, quote, code) at most 1 scene in 6;
  extras are turned into motion templates. On-screen labels are cut to 4 words. A broken visual becomes the
  host acting it out with a short caption.

## Continuous stage and narrator (`video/stage.py`, `render/src/reel/`, `voice/qwen.py`)

The video plays as one reel instead of separate scenes: each sentence is a beat (`say`, a delivery
`note` and `do` actions), things that stay glide to their new places, and the camera follows them.

- `video/stage.py` turns the beats into one full layout per beat (positions, sizes, links, camera, mood,
  backdrop), so the layout is tested in Python and the script can't break it. Items the frame edge would
  slice are faded out; a spotlight also points the camera at its target.
- Actions between things show the verb: `send` (haul something out of one thing into another, stream items
  across, throw into a bin, fly) and `check` (a red pen ticks or crosses each word). Characters act on their
  own around them (pull and strain, inspect with a magnifier, look at the action, turn to face it), and take
  props (pen, coffee, trophy, magnifier...) and moods (smug, strained, confused, excited...).
- `render/src/reel/`: the drawn things (robots, chips, word tiles, races, conveyors), energy-beam links,
  effects (slam, stamp, burst, glitch, spotlight, big words), themed backdrops with parallax, a slow
  camera push during each line, labels that grow when the camera pulls back, and a final grain/vignette.
- Colours (`video/themes.py`, `render/src/theme.ts`): brand cyan plus the episode's second colour for
  subjects; a quiet steel blue for backdrops so subjects stand out; fixed meaning colours (green right/fast,
  red wrong/slow, orange caution, gold highlights). Fonts: Fredoka (display) and Nunito (labels).
- Brand: `brand/` holds the logo; it opens the video and then sits small in the top-left corner.
- Narrator: Qwen3-TTS (Apache 2.0, safetensors, pinned) on an L4, about $0.08 an episode. Each line is
  voiced with its delivery note, trimmed of dead air and sped up without changing pitch.
  Telegram `/set` settings: `voice` (ryan, aiden, designed, kokoro), `tone` (sarcastic, normal),
  `voice_speed` (percent, default 100).

## Commands

```
cd omnitek
venv\Scripts\python.exe -m unittest discover -s tests -t .   # local tests (no downloads)
venv\Scripts\modal.exe run modal_app.py::selftest            # real downloads, in the cloud
$env:OMNITEK_DRY=1; venv\Scripts\modal.exe run modal_app.py::preview   # real topic collection, no secrets
$env:OMNITEK_DRY=1; venv\Scripts\modal.exe run modal_app.py::script_test --title "What is X?" --urls "https://..."
                                                             # research + script with real Gemini; saved to data/test_scripts/
      ... script_test --sheet data/test_scripts/x.json --minutes 2 --suffix -v2   # re-script from a saved fact sheet (no research)
$env:OMNITEK_DRY=1; venv\Scripts\modal.exe run modal_app.py::video_test [--scenes 4]
                                                             # voice + render that script; MP4 saved to data/test_videos/
$env:OMNITEK_DRY=1; venv\Scripts\modal.exe run modal_app.py::reel_demo [--speed 100] [--full]
                                                             # the hand-written stage demo (video/demo_reel.py), voiced and rendered
$env:OMNITEK_DRY=1; venv\Scripts\modal.exe run modal_app.py::shot_test --url https://...   # one screenshot via the browser container
venv\Scripts\modal.exe run tools/lock_render.py             # re-lock render/ packages after changing render/package.json
```
