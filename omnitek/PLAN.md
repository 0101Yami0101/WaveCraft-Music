# OmniteK: full plan

Folder `omnitek/`. Planned 2026-11-30.

**The channel:** each episode picks one tech topic that is trending right now and explains
what it is, how it works and why it matters, in 6 to 9 minutes, with Shorts cut from it.
It is faceless: narration over animated diagrams, real screenshots, b-roll and a few AI
"hero" shots. It runs in the cloud on its own; you steer it from Telegram, and every
control has a default.

**Budget:** the whole Modal Starter credit ($30 a month), because only one channel runs at
a time. WaveCraft gets paused when this one goes live.

---

## 1. Decisions (defaults chosen, change any)

| Question | Default in this plan | Alternatives |
|---|---|---|
| Format | Long explainer **3x a week** + **1 Short a day** cut from them | Shorts only; daily long |
| Topics | All tech, weighted to AI, software, dev tools, gadgets, space/science tech | AI only |
| Off-limits | Politics, medical, financial or legal advice, breaking tragedies | |
| Voice | **Kokoro** stock voice, one fixed "host" voice for the channel | Your own cloned voice (later) |
| Your involvement | Telegram: pick 1 of 3 topics (auto-picks after 3 h), approve the script (auto-approves after 6 h) | Fully automatic; manual approve only |
| Paid AI clips | **Off** ($0); a monthly cap setting allows fal.ai or Higgsfield later | Small budget from day one |
| Own MCP server | Phase 6 (after the pipeline works) | Earlier |
| Name and tone | Clear, curious, lightly witty; name TBD | Serious; casual |

---

## 2. How an episode is made

```
discover ─► research ─► script ─► voice ─► visuals ─► render ─► publish (+ Shorts)
   │            │          │                    │
 Telegram:   fact sheet  Telegram:          safe intake for
 pick topic  (sources)   approve script     every download
```

### 2.1 Discover the topic (daily, cloud)
- **Sources** (free, official APIs or feeds only):
  - Hacker News API (top and best stories with scores)
  - arXiv API (cs.AI, cs.LG, cs.CL, cs.RO)
  - GitHub API (fast-rising new repos)
  - RSS feeds of official engineering blogs (Google, OpenAI, Anthropic, Meta AI, Hugging Face, Microsoft, Apple, NVIDIA)
  - RSS feeds of established tech news (The Verge, Ars Technica, TechCrunch, IEEE Spectrum)
- **Scoring** (Gemini, JSON out), for each candidate:
  - how fast it's rising (mentions across sources, HN points per hour);
  - whether it can be explained (is there a real "what is it / how does it work" story?);
  - novelty against topics already covered, using a small open embedding model on CPU, so near-duplicates are rejected;
  - shelf life (still interesting in 3 months?);
  - safety against the off-limits list.
- **Output:** the top 3 sent to Telegram with one-line pitches and Pick buttons. With no answer, the top one wins after `topic_pick_hours` (3).

### 2.2 Research: the fact sheet
- Fetch 4 to 8 sources for the chosen topic, primary sources first: the official announcement, documentation, the paper, the repo README. Fetching goes through the safe intake (section 3), text only.
- Gemini builds a **fact sheet**: numbered claims, each tied to the source URL it came from, plus key numbers, dates and names, and "what people get wrong".
- The fact sheet is what the script is allowed to say. Its sources go in the video description.

### 2.3 Script (the lyric-writer pattern: separate passes)
1. **Angle and outline:** the hook (a question or surprising fact), then 5 to 8 beats. The structure is picked from a rotating set so episodes don't feel templated:
   - how it works under the hood
   - problem, then solution
   - then vs now
   - myths vs facts
   - X vs Y
   - "explain like I'm new", then deeper
2. **Script by scene:** the narration text plus a **visual spec** per scene, chosen from a fixed list of scene types (2.5). Specs are JSON data, never code.
3. **Fact check:** every factual sentence is matched to a fact-sheet claim. Unsupported ones are cut or softened, and numbers must match the source exactly.
4. **Edit:** spoken rhythm, no filler, no clichés (a banned list, as with the lyrics), a hook in the first 10 seconds, and a clear payoff.
- **Output:** `episode.json` (title, scenes[], sources[], chapters[]), sent to Telegram as a readable preview with Approve / Rewrite / Skip buttons.
- **Model:** Gemini (free) as the main writer, with patient retries (already built for WaveCraft). The fallback is an **open model on Modal** (Qwen-class around 30B on an L40S), used only when Gemini is down; it replaces the Groq idea.

### 2.4 Voice
- **Kokoro** (open, Apache, runs on CPU) speaks each scene separately, so the timing of every scene is known exactly.
- **faster-whisper** (open) aligns word timestamps, for captions and on-screen word highlights.
- Loudness normalised to YouTube's level; light de-ess and compression via FFmpeg.

### 2.5 Visuals (scene types)

| Scene type | Made with | Cost |
|---|---|---|
| `title`, `bullets`, `quote`, `stat` (big number) | Remotion components | free |
| `diagram` (boxes, arrows, flows, layers) | Remotion components | free |
| `compare` (table, X vs Y), `timeline`, `chart` | Remotion components | free |
| `code` (syntax highlighted, typed on) | Remotion components | free |
| `screenshot` (official page, slow pan/zoom) | headless browser in a no-secrets container | free |
| `broll` | Pexels / Pixabay API via safe intake | free |
| `ai_image` (abstract concepts) | Z-Image / FLUX on Modal | cents |
| `ai_clip` (2 to 4 hero shots per video) | image-to-video with Wan 2.2 or LTX on Modal | ~$0.30 each |

- **Remotion** (React video as code, rendered headless) is the backbone. A library of about 12 components takes props from `episode.json`, so the LLM fills in data rather than writing code. That's safer and keeps the visual quality consistent.
- **Against the "template" look:** a per-episode **theme roll** (palette, font pair, transition style, background motif, like WaveCraft's variety roll) plus the rotating script structures.
- License: Remotion is free for individuals and small companies; confirm the current terms before launch.

### 2.6 Render
- One `episode.json` renders two compositions:
  - **Long:** 1920x1080, chapters, subtle captions off (YouTube's own CC is used instead).
  - **Shorts:** 1080x1920, the best 30 to 55 second stretch, picked by the script pass marking "standalone" moments, with big burned-in captions.
- Renders on a Modal CPU container (Node + headless Chrome), about 5 to 10 minutes per long video.

### 2.7 Sound bed
- About 20 instrumental beds (lo-fi, ambient, light electronic), generated once with our own **AceStep** and stored on the Volume. They rotate per episode and are ducked under the voice. No per-video music cost, no licence risk.

### 2.8 Thumbnail
- An AI background (Z-Image) plus 2 to 4 big words, laid out by a Remotion still template, rotated through 3 layouts. It's checked for text legibility at small size.

### 2.9 Publish
- Reused from WaveCraft (copied now, shared code extracted later):
  - YouTube upload with the publish lock;
  - Shorts scheduled hours after the video;
  - Telegram links;
  - `/status`, `/settings` and `/set`.
- **New:**
  - **chapters** in the description, from scene timings;
  - **sources** listed in the description;
  - the `containsSyntheticMedia` flag set when AI clips show realistic scenes;
  - the first 3 episodes uploaded **unlisted**, for your review, before going public.

---

## 3. Safe intake: malware protection for every download (built first)

Rule: **nothing from the internet is ever downloaded or opened on your PC.**

1. **Throwaway containers.** All fetching runs in a dedicated Modal function that is created
   per run and destroyed afterwards.
2. **No secrets inside it.** The intake function gets no API keys, YouTube token or Telegram
   token, and can write only to `/data/quarantine/`. Even if something malicious ran, it would
   find nothing to steal and nowhere to go.
3. **Allowlist for files:** Pexels, Pixabay, Wikimedia Commons, arXiv, api.github.com,
   official vendor documentation domains. Any other site: **text only**, never files.
4. **Per type:**
   - *Web pages:* plain HTTP fetch, readable-text extraction, no JavaScript. Screenshots: a
     headless browser in its own no-secrets container with downloads disabled.
   - *Images, video, audio:* size cap, file-signature check (is it really a PNG or MP4?),
     probe with ffprobe, then **re-encode into a brand-new file** with FFmpeg. That strips
     any embedded payload and metadata. Archives, executables, PDFs, office documents and
     scripts are rejected.
   - *AI models:* official repos only, pinned to an exact revision, **safetensors / GGUF only**
     (never pickle .bin/.pt/.ckpt, the format behind ~95% of malicious models),
     `trust_remote_code` never enabled, baked into the Modal image once.
   - *Code:* never executed. GitHub is read through its API (README, stars, dates) only.
   - *Python and Node packages:* pinned versions with lockfiles; nothing installed at runtime.
5. **ClamAV** (open-source antivirus) scans every file in quarantine; anything flagged is
   deleted and reported on Telegram.
6. **Prompt-injection defence:** fetched text is wrapped as data and the LLM is told it can't
   change instructions; the pipeline never lets fetched text trigger an action (no tool calls
   from content).
7. **Audit log:** URL, SHA-256, size, type, scanner verdict and outcome for every download.
8. **MCP servers and plugins count as code:** only official vendor-hosted ones; any community
   server is reviewed before it's installed.

---

## 4. Models: open where they're good enough

| Job | Model | Where | Why |
|---|---|---|---|
| Script, research, scoring | Gemini Flash (free) | API | Better writing than any open model we can afford daily |
| Fallback writer | Qwen-class ~30B, open | Modal L40S, only when Gemini fails | Removes the single point of failure |
| Voice | Kokoro 82M, open | Modal CPU | Good narration, free |
| Word timing | faster-whisper, open | Modal CPU/L4 | |
| Topic de-duplication | small open embedding model | Modal CPU | |
| Images | Z-Image / FLUX, open | Modal L40S | |
| Video clips | Wan 2.2 (have) / LTX, open | Modal H100/L40S | |
| Music beds | AceStep (have), open | Modal L4, once | |

---

## 5. MCP and "Claude makes the video"

- **Our own MCP server (Phase 6):** a small server exposing our Modal functions as tools:
  `make_image`, `make_clip`, `speak`, `render_scene`, `render_episode`, `status`. Claude Code (or
  your future manager agent) can then make or fix videos on **our own models and credit**:
  the workflow from those reels without a subscription.
- **Remotion's Claude Code skills** help while building the component library.
- **Paid MCPs** (Higgsfield: Kling, Veo, Seedance; fal.ai; Runway) are optional upgrades for
  premium hero shots, behind a monthly spending cap setting (default $0). For the unattended
  pipeline we'd call fal's API directly; MCP is for interactive and agent use.
- **Blender MCP** (already configured in your Claude Code) is an option for 3D scenes later.

---

## 6. Controls (Telegram, all with defaults)

`/status`, `/settings`, `/set` · topic pick buttons (`topic_pick_hours` 3) · script Approve /
Rewrite / Skip (`script_approve_hours` 6; `0` = fully automatic) · `/topic <idea>` (queue your
own) · `/next`, `/hold` · `/schedule` (days of week, default Mon/Wed/Fri) · `/shortdelay` ·
`/voice` · `/clips on|off` and `clip_budget_usd` (default 0) · `/pause`, `/resume`.

---

## 7. Budget ($30 a month Modal credit)

| Per long video | Estimate |
|---|---|
| Discover + research + script (Gemini) | $0 (fallback LLM run, if needed, ~$0.20) |
| Voice + alignment (CPU) | ~$0.05 |
| 6 to 10 AI images | ~$0.10 |
| 2 to 4 AI clips (Wan Lightning) | ~$0.60 to $1.20 |
| Remotion render, long + Shorts | ~$0.20 |
| Thumbnail | ~$0.02 |
| **Total** | **about $1 to $1.60** |

3 videos a week (about 13 a month) comes to roughly **$13 to $21**, plus a one-off ~$2 for
the music beds. That leaves headroom for re-renders and the fallback LLM. Gemini, Pexels,
Pixabay, YouTube and Telegram are free.

---

## 8. YouTube policy and quality

- July 2026 clarification: **generic, repetitive or template-based** content can't be monetised;
  AI use itself is allowed with disclosure. The defences built into this plan:
  - real research with sources;
  - one consistent voice and point of view;
  - rotating structures and themes;
  - a fact-check pass;
  - an approval step (default on);
  - 3 long videos a week, not a flood.
- Accuracy over speed: topics need at least one primary source, and nothing is made from
  rumours or a story that broke in the last few hours.
- Only licensed media (own, Pexels, Pixabay, Wikimedia with licence check, official
  screenshots for commentary).

---

## 9. Build phases (one step at a time, each tested before the next)

| Phase | What gets built | Done when |
|---|---|---|
| 0 | Folder, Modal app, secret, Volume, new Telegram bot; **safe intake** + ClamAV + tests | A hostile test file is caught; a clean image is re-encoded and logged |
| 1 | Topic discovery + scoring + Telegram picker | 3 sensible topics arrive daily with buttons |
| 2 | Research fact sheet + script passes + Telegram preview | A script you'd publish, every claim sourced |
| 3 | Kokoro voice + alignment; Remotion core components; motion-only render | First watchable video (private) |
| 4 | Screenshots, stock b-roll, AI images and clips, music beds, thumbnail, theme roll | Full-feature episode (unlisted) |
| 5 | Shorts, chapters, description, publishing + scheduler, controls | 3 unlisted episodes approved, then go public |
| 6 | Own MCP server; optional paid clips with a cap | Claude Code can make a scene on request |
| 7 | YouTube Analytics feedback (retention by topic and structure, fed into scoring) | The scorer learns what works |

WaveCraft is paused when Phase 5 ships (its crons are stopped; the code stays in `wavecraft/`).

---

## 10. Risks

- **Gemini free-tier flakiness:** patient retries plus the open fallback writer.
- **Factual errors:** fact sheet, fact-check pass, approval step, sources shown.
- **Template look:** theme roll, rotating structures, varied scene mix.
- **Licences to confirm before launch:** Remotion, Kokoro (Apache), Z-Image, LTX (free for small orgs), Pexels, Pixabay.
- **Remotion in Modal:** needs Node + headless Chrome in the image; prove it in Phase 3 before building the full library.
- **Modal's 5-cron limit:** discover, produce and publish fit once WaveCraft is paused.
