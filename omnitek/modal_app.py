"""
OmniteK on Modal.

Two kinds of container, kept apart on purpose:

  Intake   does every download. It gets NO secrets and NO storage (no
           Volume): results go back to the caller, the only side that can
           save anything. A bad download finds nothing to steal and nowhere
           to go. Virus definitions refresh at start-up; if they can't and
           the baked-in ones are 14+ days old, every file is refused.
  the rest hold the secrets (Gemini, Telegram) and the Volume, and never
           fetch web content themselves: they ask Intake.

Phase 1 (topics):
  discover          cron, daily 09:00 IST: on publishing days, collect
                    candidates, score them, send 3 suggestions to Telegram
  tick              cron, every 30 min: deadlines (auto-pick for now; later
                    phases add theirs here, so the cron count stays at 2)
  telegram_webhook  the bot; only accepts calls carrying the webhook secret

    modal run modal_app.py::selftest       # prove the intake works, in the cloud
    OMNITEK_DRY=1 modal run modal_app.py::preview   # real topic collection, no secrets needed
    modal run modal_app.py::connect_bot --url <telegram_webhook URL>   # once, after deploy
"""
import os

import modal

# Cloud names: OMNITEK_NS=<name> deploys under neutral names in another workspace (e.g. yami, yami-data, yami-film);
# the same OMNITEK_NS sits in every secret there, so containers resolve the same names. Unset: the usual names.
_NS = os.environ.get("OMNITEK_NS", "").strip()
_NS_MAP = {"ytauto": "base", "ytauto-social": "social", "film-assets": "assets"}


# `modal run` makes a throwaway app with every function in it, schedules included: a test run would also tick the
# daily bot (twice, beside the deployed one). Schedules exist only in `modal deploy`, which sets OMNITEK_DEPLOY=1.
def _sched(cron: str):
    return modal.Cron(cron) if os.environ.get("OMNITEK_DEPLOY") == "1" else None


def _n(name: str) -> str:
    if not _NS:
        return name
    return f"{_NS}-{_NS_MAP[name]}" if name in _NS_MAP else name.replace("omnitek", _NS, 1)


APP_NAME = _n("omnitek")
_HERE = os.path.dirname(os.path.abspath(__file__))
# OMNITEK_DRY=1 runs without the "omnitek" secret (for previews before it exists).
_DRY = os.environ.get("OMNITEK_DRY") == "1"
DISCOVER_CRON = os.environ.get("OMNITEK_DISCOVER_CRON", "30 3 * * *")     # 09:00 IST
TICK_CRON = os.environ.get("OMNITEK_TICK_CRON", "*/30 * * * *")

app = modal.App(APP_NAME)
volume = modal.Volume.from_name(f"{APP_NAME}-data", create_if_missing=True)
# Live secrets (2026-12-05, owner: reuse the same Gemini key, no extra setup): WaveCraft's "ytauto" secret for its
# GEMINI_API_KEY only, plus "omnitek" with OmniteK's own entries stored as OMNITEK_SECRET_<NAME> (so they can never
# be confused with WaveCraft's bot). _own_secrets() below strips everything else of WaveCraft's at container start.
OWN_PREFIX = "OMNITEK_SECRET_"
secrets = [] if _DRY else [modal.Secret.from_name(_n("ytauto"), required_keys=["GEMINI_API_KEY"]),
                           modal.Secret.from_name(APP_NAME),
                           modal.Secret.from_name(f"{APP_NAME}-youtube"),     # made by tools/youtube_login.py
                           modal.Secret.from_name(f"{APP_NAME}-gemini-2")]    # a second Gemini key: extra quota

intake_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "clamav", "clamav-freshclam", "ca-certificates")
    .pip_install("requests>=2.32", "trafilatura>=2.0", "defusedxml>=0.7", "python-dotenv>=1.0")
    # Baked-in definitions, so a container can scan even if the refresh at
    # start-up fails (scan.py still refuses everything once they're 14 days old).
    .run_commands("freshclam --stdout || true")
    # Containers rebuild this app from the same file; they must agree with
    # the launching side on whether it's a test run (which secrets exist).
    .env({"OMNITEK_DRY": "1" if _DRY else "0"})
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py")
    .add_local_dir(os.path.join(_HERE, "intake"), "/root/intake", ignore=["__pycache__"])
)


@app.cls(image=intake_image, cpu=2.0, memory=4096, timeout=1800, scaledown_window=60)
class Intake:
    """Deliberately no `secrets=` and no `volumes=` here."""

    @modal.enter()
    def refresh_definitions(self):
        import subprocess

        proc = subprocess.run(["freshclam", "--stdout", "--quiet"], capture_output=True, text=True, timeout=300)
        from intake.scan import signature_age_days
        age = signature_age_days()
        print(f"Virus definitions: {'refreshed' if proc.returncode == 0 else 'refresh failed, using baked-in'}"
              f" ({age:.1f} days old)" if age is not None else "Virus definitions: none found")

    @modal.method()
    def batch(self, jobs: list[dict]) -> list[dict]:
        """
        jobs: [{"url": ..., "kind": "text" | "image" | "video" | "audio"}, ...]
        Returns one dict per job: the IntakeResult fields, with `data` holding
        the clean file for media. One container serves the whole batch.
        """
        from dataclasses import asdict

        import requests

        from intake import fetch_media, fetch_text
        from intake.core import audit_line

        session = requests.Session()
        out = []
        for job in jobs:
            kind = job.get("kind", "text")
            res = fetch_text(job["url"], session) if kind == "text" else fetch_media(job["url"], kind, session)
            print(audit_line(res))
            out.append(asdict(res))
        return out

    @modal.method()
    def scanner_selftest(self) -> dict:
        """Does ClamAV really catch something? Uses the standard harmless EICAR test file."""
        import tempfile
        from pathlib import Path

        from intake.scan import scan

        # The EICAR string is assembled here, in the container, so the file on
        # the PC never contains it (local antivirus would rightly flag it).
        parts = ["X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-", "TEST-FILE!$H+H*"]
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "eicar.com"
            bad.write_text("".join(parts))
            good = Path(tmp) / "note.txt"
            good.write_text("just a note")
            v_bad, v_good = scan(bad), scan(good)
        return {"eicar_caught": not v_bad.clean, "eicar_detail": v_bad.detail,
                "clean_file_passed": v_good.clean, "clean_detail": v_good.detail}


@app.local_entrypoint()
def selftest():
    """Real downloads through the intake: what should pass passes, what shouldn't is refused."""
    intake = Intake()

    scanner = intake.scanner_selftest.remote()
    print(f"\nScanner: EICAR caught={scanner['eicar_caught']} ({scanner['eicar_detail']}); "
          f"clean file passed={scanner['clean_file_passed']}")

    cases = [
        # (job, should it pass?, what it shows)
        ({"url": "https://arxiv.org/abs/1706.03762", "kind": "text"}, True, "a web page becomes readable text"),
        ({"url": "https://hacker-news.firebaseio.com/v0/topstories.json", "kind": "text"}, True, "an API's JSON is text"),
        ({"url": "https://upload.wikimedia.org/wikipedia/commons/4/47/PNG_transparency_demonstration_1.png", "kind": "image"}, True, "an allowlisted image is re-encoded"),
        ({"url": "https://upload.wikimedia.org/wikipedia/commons/4/47/PNG_transparency_demonstration_1.png", "kind": "text"}, False, "an image can't sneak in as text"),
        ({"url": "https://upload.wikimedia.org/wikipedia/commons/4/47/PNG_transparency_demonstration_1.png", "kind": "video"}, False, "an image can't pass as a video"),
        ({"url": "https://www.google.com/favicon.ico", "kind": "image"}, False, "files only from the allowlist"),
        ({"url": "http://upload.wikimedia.org/x.png", "kind": "image"}, False, "plain http is refused"),
        ({"url": "https://localhost/secret", "kind": "text"}, False, "private addresses are refused"),
        ({"url": "https://169.254.169.254/latest/meta-data/", "kind": "text"}, False, "cloud metadata address refused"),
    ]
    results = intake.batch.remote([c[0] for c in cases])
    failures = 0
    print()
    for (job, should_pass, what), res in zip(cases, results):
        good = res["ok"] == should_pass
        failures += not good
        extra = (f"{len(res['data']):,} clean bytes {res['suffix']}" if res["data"]
                 else f"{len(res['text']):,} chars" if res["text"] else res["reason"])
        print(f"{'PASS' if good else 'FAIL'}  {what}: {'accepted' if res['ok'] else 'refused'} - {extra[:110]}")
    ok = scanner["eicar_caught"] and scanner["clean_file_passed"] and not failures
    print(f"\n{'ALL GOOD' if ok else 'SOMETHING IS WRONG'}: {len(cases) - failures}/{len(cases)} download checks"
          f" + scanner check {'passed' if scanner['eicar_caught'] and scanner['clean_file_passed'] else 'FAILED'}")


# ============================================================
# PHASE 1: TOPICS
# ============================================================

app_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("requests>=2.32", "defusedxml>=0.7", "python-dotenv>=1.0", "fastapi[standard]>=0.115")
    .env({"OMNITEK_DATA_DIR": "/data", "OMNITEK_DRY": "1" if _DRY else "0"})
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py")
    .add_local_file(os.path.join(_HERE, "bot.py"), "/root/bot.py")
    .add_local_dir(os.path.join(_HERE, "intake"), "/root/intake", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "services"), "/root/services", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "topics"), "/root/topics", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "research"), "/root/research", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "script"), "/root/script", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "episodes"), "/root/episodes", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "video"), "/root/video", ignore=["__pycache__"])     # stage: checks Short scripts
    .add_local_dir(os.path.join(_HERE, "voice"), "/root/voice", ignore=["__pycache__", "refs"])   # delivery-note rules
)
# Until OmniteK has its own secret, test runs borrow WaveCraft's Gemini key.
# Functions using it strip every other variable from it first (_gemini_only).
borrowed = [modal.Secret.from_name(_n("ytauto"), required_keys=["GEMINI_API_KEY"])]


# The 3D model libraries' keys: only ever present where the `film-assets` secret is attached (the two model-search
# steps), so they are let through the scrub below rather than deleted with the borrowed logins.
MODEL_LIBRARY_KEYS = ("SKETCHFAB_TOKEN", "POLY_PIZZA_KEY")


def _gemini_only() -> None:
    """Keep only the Gemini settings from a borrowed secret (no Telegram, no YouTube, no other logins or keys)."""
    risky = ("TELEGRAM", "YOUTUBE", "TOKEN", "SOCIAL", "FAL", "TOGETHER", "GROQ", "SECRET", "PASSWORD", "OAUTH",
             "CLIENT", "REFRESH", "COOKIE", "YTAUTO", "KEY")
    for name in list(os.environ):
        if name.startswith("GEMINI_") or name.startswith(OWN_PREFIX) or name in MODEL_LIBRARY_KEYS:
            continue
        if any(word in name for word in risky):
            del os.environ[name]


def _own_secrets() -> None:
    """In a live container: drop WaveCraft's entries except the Gemini key, then put OmniteK's own entries
    (OMNITEK_SECRET_<NAME>) in place under their usual names (TELEGRAM_BOT_TOKEN, ...)."""
    own = {k[len(OWN_PREFIX):]: v for k, v in os.environ.items() if k.startswith(OWN_PREFIX)}
    # WaveCraft's Facebook Page (renamed OmniteK, 2026-12-10): its Page token is the one borrowed login kept, and
    # only where the `ytauto-social` secret is attached (_social_post); every other WaveCraft entry is dropped.
    page = os.environ.get("SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN", "")
    _gemini_only()
    if page:
        os.environ["OMNITEK_META_PAGE_TOKEN"] = page
    for k in [k for k in os.environ if k.startswith(OWN_PREFIX)]:
        del os.environ[k]
    os.environ.update(own)


if not _DRY and not modal.is_local():
    _own_secrets()


def _fetch_texts(urls: list[str]) -> list[dict]:
    """Every topic source goes through the no-secrets Intake container."""
    return Intake().batch.remote([{"url": u, "kind": "text"} for u in urls])


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=1800,
              schedule=_sched(DISCOVER_CRON))
def discover(force: bool = False) -> dict:
    """Daily: on a publishing day, suggest topics on Telegram. `force` runs on any day."""
    from services import telegram
    from topics import picker

    volume.reload()
    rec = picker.discover(_fetch_texts, notify=telegram.tell_owner, force=force)
    volume.commit()
    print({k: rec.get(k) for k in ("skipped", "status", "candidates", "report", "error") if k in rec})
    for s in rec.get("suggestions", []):
        print(f"  [{s['score']}] {s['title']}: {s['pitch']}")
    return rec


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=600,
              schedule=_sched(TICK_CRON))
def tick() -> list:
    """
    Every 30 min: deadlines that have passed (auto-pick a topic, auto-approve
    a script) and production work that's due (started in its own container).
    """
    from episodes import runner
    from services import telegram
    from topics import picker

    volume.reload()
    done = picker.tick(edit=telegram.edit) + runner.tick() + runner.set_thumbnails(_set_thumb)
    volume.commit()
    if done:
        telegram.tell_owner("\n".join(done))
    _analytics_due()
    _weekly_due()
    _social_due()
    try:
        _menu_due()
        volume.commit()
    except Exception as exc:                                  # noqa: BLE001 - a menu is never worth failing a tick
        print(f"menu not refreshed: {exc}")
    started = _start_due_work()
    print((done + [f"started {k}" for k in started]) or "nothing due")
    return done


SOCIAL_GAP = 28 * 60          # seconds between two backlog posts (measured from the last one, not per tick)


@app.function(image=app_image, secrets=secrets, timeout=900)          # no Volume: it can't touch an episode
def _custom_test(text: str) -> tuple[str, str]:
    import bot
    from script import custom, reel_writer
    script = custom.build(text, "Untitled")
    script.update(format="short", structure="short")
    ep = {"date": "test", "status": "script_ready", "deadline": 0, "topic": {"title": script["title"]}}
    return bot.script_message(ep, script)[0], reel_writer.as_readable(script)


@app.local_entrypoint()
def custom_test(path: str):
    """What the bot would send back for your own script file, without starting an episode:
    modal run modal_app.py::custom_test --path my-script.txt"""
    from pathlib import Path
    for part in _custom_test.remote(Path(path).read_text(encoding="utf-8")):
        print(part, end="\n\n----\n")


def _social_due(force: bool = False, key: str = "") -> str:
    """The next published Short waiting for Facebook/Instagram, at most one per SOCIAL_GAP since the LAST post
    (owner, 2026-12-11: "2 of them were uploaded in the span of about 5 minutes": the gap used to be per tick, and a
    manual run plus the next tick came minutes apart). force (/share <date>, /share all's first) posts now, and
    `key` picks which Short. A share already running (claimed in the last 25 min) isn't started twice."""
    import time
    from pathlib import Path

    from episodes import runner
    from services import settings, social, store, telegram
    now = time.time()
    if settings.get("social") != "on" and not force:
        return ""
    if not force and now - (store.read("social/last.json", default={}) or {}).get("at", 0) < SOCIAL_GAP:
        return ""
    waiting = social.pending(runner.all_episodes())
    if key:
        waiting = [e for e in waiting if e["date"] == key]
    if not waiting:
        return ""
    try:
        ep, hidden = social.next_up(waiting, social.on_youtube(waiting))
    except Exception as exc:                          # noqa: BLE001 - can't tell what's public: next tick tries again
        print(f"sharing waits, couldn't check YouTube: {str(exc)[:200]}")
        return ""
    if key and hidden and telegram.owner_id():
        telegram.send(telegram.owner_id(), f"⏳ \"{hidden[0].get('title', key)}\" isn't public on YouTube yet. It goes to "
                                           "Facebook + Instagram by itself within about half an hour of you making it public.")
    if not ep:
        return ""
    if now - (ep.get("social_busy_at") or 0) < 25 * 60:
        return ""
    ep["social_busy_at"] = now
    runner._save(ep)
    store.write("social/last.json", {"at": now, "key": ep["date"]})
    volume.commit()
    _social_post.spawn(ep["date"])
    return ep["date"]


@app.function(image=app_image, secrets=secrets + [modal.Secret.from_name(_n("ytauto-social"))], volumes={"/data": volume},
              timeout=2400)
def _social_post(key: str, notify: bool = True) -> dict:
    """One Short to the Facebook Page and Instagram as Reels (services/social.py), each platform once; results in
    ep["social"], the owner told on Telegram."""
    import time
    from pathlib import Path

    from episodes import runner
    from services import settings, social, telegram, youtube
    volume.reload()
    ep = runner.episode(key)
    script = runner.store.read(f"episodes/{key}/script.json") if ep else None
    if not ep or not script or not ep.get("video"):
        return {"error": f"nothing to share for {key}"}
    try:                                              # only what's still public on YouTube (owner, 2026-12-10)
        state = social.on_youtube([ep]).get(key, "gone")
    except Exception as exc:                          # noqa: BLE001 - can't tell: try again next tick
        ep = runner.episode(key)
        ep["social_busy_at"] = 0
        runner._save(ep)
        volume.commit()
        return {"error": f"couldn't check YouTube: {str(exc)[:200]}"}
    if state in social.HIDDEN:                        # made private again just now: it keeps waiting
        ep = runner.episode(key)
        ep["social_busy_at"] = 0
        runner._save(ep)
        volume.commit()
        return {"waiting": state}
    if state != "public":
        ep = runner.episode(key)
        ep["share"], ep["social_busy_at"], ep["social_skipped"] = False, 0, f"not public on YouTube ({state})"
        runner._save(ep)
        volume.commit()
        if notify and telegram.owner_id():
            telegram.send(telegram.owner_id(), f"⏭ Not shared: \"{ep.get('title', key)}\" is {state} on YouTube.")
        return {"skipped": state}
    video = _social_clip.remote(ep["video"])          # Meta's preferred format (Instagram refused the raw render)
    caps = social.captions(youtube.short_metadata(script, music=ep.get("music")), ep.get("youtube_url", ""))
    page = social.PAGE_ID
    thumb = Path("/data") / ep["thumb"] if ep.get("thumb") else None      # our own cover, where Meta allows one
    cover = thumb.read_bytes() if thumb and thumb.is_file() else None
    done = dict(ep.get("social") or {})
    for platform in social.PLATFORMS:
        rec = dict(done.get(platform) or {})
        if rec.get("url") or rec.get("tries", 0) >= social.MAX_TRIES:
            continue
        rec["tries"] = rec.get("tries", 0) + 1
        try:
            if platform == "facebook":
                out = social.post_facebook(page, video, caps["facebook"], caps["facebook_comment"], cover=cover)
            else:
                out = social.post_instagram(page, video, caps["instagram"], cover=cover)
            rec.update(url=out["url"] or "(posted)", id=out["id"], note=out.get("note", ""), at=time.time(), error="")
        except Exception as exc:                          # noqa: BLE001 - recorded and retried next tick
            rec["error"] = str(exc)[:300]
        done[platform] = rec
    ep = runner.episode(key)
    ep["social"], ep["social_busy_at"] = done, 0
    runner._save(ep)
    volume.commit()
    if notify and telegram.owner_id():
        telegram.send(telegram.owner_id(), f"📣 Shared \"{ep.get('title', key)}\"\n{social.summary(ep)}")
    return done


@app.function(image=app_image, secrets=secrets + [modal.Secret.from_name(_n("ytauto-social"))], volumes={"/data": volume},
              timeout=300)
def _social_check() -> str:
    """Does the Page token still work, and is the Instagram account linked? (/share check)"""
    from services import settings, social
    try:
        got = social.check(social.PAGE_ID)
    except Exception as exc:                              # noqa: BLE001
        return f"⚠️ Facebook/Instagram login problem: {str(exc)[:300]}"
    return (f"✅ Facebook Page \"{got['page']}\"" + (f" · Instagram @{got['instagram']}" if got["instagram"]
                                                       else " · no Instagram linked to it"))


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def _youtube_states() -> list:
    """Every published episode: title, YouTube state now (public/private/unlisted/gone), where it's shared."""
    from episodes import runner
    from services import social
    eps = [e for e in runner.all_episodes() if e.get("status") == "published"]
    state = social.on_youtube(eps)
    return [f"{e['date']} | {state.get(e['date'], '?'):8} | {e.get('title', '')[:45]} | {social.summary(e)[:90]}"
            for e in sorted(eps, key=lambda e: e.get("published_at") or 0)]


@app.local_entrypoint()
def youtube_states():
    """modal run modal_app.py::youtube_states: which published Shorts are still public on YouTube."""
    print("\n".join(_youtube_states.remote()))


@app.local_entrypoint()
def social_check():
    """modal run modal_app.py::social_check: the Facebook Page and Instagram the Reels would go to."""
    print(_social_check.remote())


def _weekly_due() -> None:
    """Sunday evening: build the week's compilation and ask for the OK (episodes/weekly.py)."""
    import time

    from episodes import weekly
    now = time.time()
    if weekly.due(now):
        weekly.mark(weekly.week_of(now), status="building")       # claimed, so the next tick doesn't start another
        volume.commit()
        weekly_compile.spawn()


@app.function(image=app_image, volumes={"/data": volume}, timeout=3600)
def _weekly_test() -> dict:
    """This week's compilation built to compilations/test/ (no record, no Telegram): to look at before it's live."""
    import time

    from episodes import weekly
    volume.reload()
    eps = weekly.shorts(time.time())
    built = _weekly_build.remote([weekly.video_of(e) for e in eps], "compilations/test/weekly.mp4")
    return {"videos": [weekly.video_of(e) for e in eps], "seconds": built["seconds"], "preview": built["preview"],
            **weekly.metadata(eps, built["seconds"])}


@app.local_entrypoint()
def weekly_test():
    out = _weekly_test.remote()
    print(out["videos"], [round(s, 1) for s in out["seconds"]])
    print(out["title"])
    print(out["description"])
    target = os.path.join(_HERE, "data", "test_videos", "weekly-preview.mp4")
    with open(target, "wb") as fh:
        fh.write(out["preview"])
    print(target)


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=3600)
def weekly_compile(force: bool = False, chat_id: int | None = None) -> None:
    """Build this week's compilation (episodes/weekly.py) and send it for the owner's OK. `force` (/weekly now):
    build now, with at least 2 Shorts."""
    import time

    from episodes import weekly
    from services import telegram
    volume.reload()
    now = time.time()
    week = weekly.week_of(now)
    chat = chat_id or telegram.owner_id()
    eps = weekly.shorts(now)
    if len(eps) < (2 if force else weekly.MIN_SHORTS):
        weekly.mark(week, status="skipped", reason=f"only {len(eps)} Short(s) this week")
        volume.commit()
        telegram.send(chat, f"📼 No weekly compilation for {week}: only {len(eps)} Short(s) published this week.")
        return
    try:
        built = _weekly_build.remote([weekly.video_of(e) for e in eps], f"compilations/{week}/weekly.mp4")
    except Exception as exc:
        weekly.mark(week, status="failed", error=f"{type(exc).__name__}: {exc}"[:300])
        volume.commit()
        telegram.send(chat, f"📼 The weekly compilation failed: {type(exc).__name__}: {exc}"[:500])
        return
    meta = weekly.metadata(eps, built["seconds"])
    weekly.mark(week, status="built", path=built["path"], shorts=[e["date"] for e in eps], **meta)
    volume.commit()
    minutes = sum(built["seconds"]) / 60
    telegram.send_video(chat, f"omnitek-weekly-{week}.mp4", built["preview"],
                        caption=(f"📼 {meta['title']}\n{len(eps)} Shorts, {minutes:.1f} min, widescreen with chapters and "
                                 "the music credits.\nSend /weekly approve to upload it, or /weekly skip.")[:1000])


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=3600)
def weekly_upload(chat_id: int | None = None) -> None:
    """After /weekly approve: upload this week's compilation (privacy from the settings)."""
    import time
    from pathlib import Path

    from episodes import weekly
    from services import settings, telegram, youtube
    volume.reload()
    week = weekly.week_of(time.time())
    rec = weekly.record(week)
    chat = chat_id or telegram.owner_id()
    if rec.get("status") != "built":
        telegram.send(chat, weekly.status_text(time.time()))
        return
    weekly.mark(week, status="uploading")
    volume.commit()
    try:
        done = youtube.upload((Path("/data") / rec["path"]).read_bytes(), rec["title"], rec["description"], rec["tags"],
                              privacy=settings.get("upload_privacy"))
    except Exception as exc:
        weekly.mark(week, status="built", error=f"{type(exc).__name__}: {exc}"[:300])
        volume.commit()
        telegram.send(chat, f"📼 Upload failed ({type(exc).__name__}: {exc}); send /weekly approve to try again."[:500])
        return
    weekly.mark(week, status="published", url=done.get("url"), youtube_id=done.get("id"))
    volume.commit()
    telegram.send(chat, f"📼 The weekly compilation is up: {done.get('url')}")


def _analytics_due() -> None:
    """Once a day: the latest numbers for every published Short; Mondays: the weekly report (services/analytics.py)."""
    import time

    from services import analytics, telegram
    now = time.time()
    refresh, weekly = analytics.due(now)
    if not (refresh or weekly):
        return
    try:
        recs = analytics.refresh(now)
    except Exception as exc:                          # never holds up production; tried again tomorrow
        analytics.mark(now, refreshed=True, reported=weekly)
        volume.commit()
        print(f"analytics refresh failed: {type(exc).__name__}: {exc}")
        if weekly:
            telegram.tell_owner(f"📊 The weekly report couldn't be made: {type(exc).__name__}: {exc}"[:500])
        return
    analytics.mark(now, refreshed=True, reported=weekly)
    volume.commit()
    if weekly:
        telegram.tell_owner(analytics.report(recs, "This week on OmniteK", now, days=7))


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def stats_report(chat_id: int | None = None) -> None:
    """/stats: refresh the numbers now and send the report (the last 7 days' Shorts, else the latest few)."""
    import time

    from services import analytics, telegram
    volume.reload()
    chat = chat_id or telegram.owner_id()
    try:
        recs = analytics.refresh(time.time())
        volume.commit()
    except analytics.NotAllowed as exc:
        telegram.send(chat, f"📊 YouTube won't share the numbers yet: {exc}\nThe YouTube Analytics API may need "
                            "switching on in the Google Cloud project, or the YouTube login redone (tools/youtube_login.py).")
        return
    except Exception as exc:
        recs = analytics.stored()
        if not recs:
            telegram.send(chat, f"📊 Couldn't fetch the numbers: {type(exc).__name__}: {exc}"[:500])
            return
    telegram.send(chat, analytics.report(recs, "OmniteK: the latest Shorts", days=7))


def _start_due_work() -> list[str]:
    """Start production for anything due (e.g. a topic just picked). Claimed first, so it never runs twice."""
    import time

    from episodes import runner

    started = []
    for key in runner.due(time.time()):
        if runner.claim(key, time.time()):
            volume.commit()
            produce.spawn(key)
            started.append(key)
    return started


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=5400)   # a 3D film: ~30 min
def produce(key: str) -> str:
    """One episode's next stage: research + script (then ask for approval), or, once the script is approved,
    voice + video (then ask for the final OK). Both on Telegram."""
    import bot
    from episodes import runner
    from services import settings

    volume.reload()
    status = (runner.episode(key) or {}).get("status")
    if status == "uploading":
        ep = runner.publish(key, _upload, notify=bot.send_published, set_thumb=_set_thumb)
        volume.commit()
        if ep.get("status") == "published" and ep.get("share"):      # Facebook + Instagram now, not at the next tick
            try:
                _social_due(force=True, key=key)
            except Exception as exc:                  # noqa: BLE001 - the tick picks it up
                print(f"sharing left to the next check: {exc}")
    elif status == "rendering":
        ep = runner.produce_video(key, _make_video, notify=bot.send_video_review)
    else:
        ep = runner.produce(key, _fetch_texts, notify=bot.send_script,
                            grounding=settings.get("search_grounding") == "on")
    volume.commit()
    print(f"{key}: {ep['status']} {ep.get('error', '')}")
    return ep["status"]


try:                      # only the webhook's signature needs FastAPI...
    from fastapi import Header
except ImportError:       # ...and the Intake image deliberately doesn't carry it
    def Header(default=""):
        return default


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=120)
@modal.fastapi_endpoint(method="POST")
def telegram_webhook(update: dict, x_telegram_bot_api_secret_token: str = Header(default="")):
    """
    Telegram calls this for every message and button tap. Telegram sends the
    secret we registered (connect_bot) in a header on every call; anything
    without it is refused, so nobody else can drive the bot through this URL.
    """
    import hmac

    from fastapi import HTTPException

    import bot

    expected = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not expected or not hmac.compare_digest(x_telegram_bot_api_secret_token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")
    volume.reload()
    try:
        _handle_update(bot, update)
    except Exception as exc:          # never answer Telegram with an error: it would resend this update forever
        import traceback               # and hold back every message after it
        traceback.print_exc()
        _tell_failure(update, exc)
    volume.commit()
    _start_due_work()            # a topic picked or a rewrite asked for starts now, not at the next tick
    return {"ok": True}


def _tell_failure(update: dict, exc: Exception) -> None:
    """Best effort: say in the chat that this message failed, so it isn't silently lost."""
    try:
        from services import telegram
        chat = ((update.get("message") or {}).get("chat") or {}).get("id") \
            or (((update.get("callback_query") or {}).get("message") or {}).get("chat") or {}).get("id")
        if chat:
            telegram.send(chat, f"⚠️ That failed ({type(exc).__name__}: {str(exc)[:200]}). Try again, or /status.")
    except Exception:
        pass


def _handle_update(bot, update: dict) -> None:
    bot.handle_update(update, hooks={"discover": lambda: discover.spawn(force=True),
                                     "share_check": lambda: _social_check.remote(),
                                     "tick": lambda: tick.spawn(),
                                     "share_now": lambda key="": _social_due(force=True, key=key),
                                     "stats": lambda chat: stats_report.spawn(chat),
                                     "weekly": lambda action, chat: (weekly_compile.spawn(True, chat) if action == "now"
                                                                     else weekly_upload.spawn(chat)),
                                     "fix": lambda key, first, last, chat: fix_part.spawn(key, first, last, chat)})


# The bot's "/" menu in Telegram (kept in step by _menu_due on every tick).
BOT_COMMANDS = [("topics", "Today's topic suggestions"), ("pick", "Choose suggestion n"),
            ("skip", "No video today"), ("topic", "Queue your own topic"),
            ("queue", "Your queued topics"), ("run", "Make a queued topic now (default #1)"),
            ("top", "Move a queued topic to the front"), ("unqueue", "Remove a queued topic"),
            ("clearqueue", "Empty the queue"),
            ("discover", "Look for topics now"), ("script", "The latest script again"),
            ("approve", "Approve the waiting script or video"), ("rewrite", "Rewrite the script (with a note)"),
            ("title", "Change the script's title"),
            ("question", "Change the comment question"), ("hashtags", "Change the hashtags"),
            ("music", "Change the music's mood"), ("thumbtext", "Change the thumbnail's words"),
            ("video", "The latest video again"), ("redo", "New voice-over and video"), ("retry", "Run a failed step again now"),
            ("restart", "Make the latest episode again from scratch"),
            ("thumb", "Set the latest Short's thumbnail again"),
            ("fix", "Re-render some sentences of the latest video"), ("stats", "How the Shorts are doing"), ("share", "Share Shorts to Facebook + Instagram"), ("weekly", "This week's compilation"), ("status", "What's happening"),
            ("settings", "All settings"), ("help", "Commands")]


@app.function(image=app_image, secrets=secrets, timeout=60)
def _register_webhook(url: str) -> dict:
    import requests

    token = os.environ["TELEGRAM_BOT_TOKEN"]
    base = f"https://api.telegram.org/bot{token}"
    hook = requests.post(f"{base}/setWebhook", json={
        "url": url, "secret_token": os.environ["TELEGRAM_WEBHOOK_SECRET"],
        "allowed_updates": ["message", "callback_query"], "drop_pending_updates": True,
    }, timeout=20).json()
    return {"webhook": hook, "commands": _set_menu(base)}


def _set_menu(base: str) -> dict:
    """The bot's "/" command menu in Telegram (BOT_COMMANDS)."""
    import requests
    return requests.post(f"{base}/setMyCommands", json={
        "commands": [{"command": c, "description": d} for c, d in BOT_COMMANDS]}, timeout=20).json()


def _menu_due() -> None:
    """Keep Telegram's "/" menu in step with the bot (owner, 2026-12-10: /fix, /stats, /share and /weekly were
    missing because the menu was only set when the bot was first connected): re-sent when the list changes."""
    import hashlib
    import json

    from services import store
    digest = hashlib.sha256(json.dumps(BOT_COMMANDS).encode()).hexdigest()[:16]
    if (store.read("bot/menu.json", default={}) or {}).get("digest") == digest:
        return
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if token and _set_menu(f"https://api.telegram.org/bot{token}").get("ok"):
        store.write("bot/menu.json", {"digest": digest})


@app.local_entrypoint()
def connect_bot(url: str):
    """Point the Telegram bot at the deployed webhook (once, after the first deploy)."""
    print(_register_webhook.remote(url))


@app.function(image=app_image, timeout=900)          # no secrets, no Volume: safe to run any time
def _preview_collect() -> dict:
    from topics.sources import collect_all

    candidates, report = collect_all(_fetch_texts)
    return {"report": report, "candidates": [c.as_dict() for c in candidates]}


@app.local_entrypoint()
def preview():
    """Real topic collection through the intake, without scoring (needs no secrets)."""
    out = _preview_collect.remote()
    print("\nSources:")
    for name, note in out["report"].items():
        print(f"  {name:22} {note}")
    cands = out["candidates"]
    print(f"\n{len(cands)} candidates. Strongest per source:")
    by_source: dict = {}
    for c in cands:
        by_source.setdefault(c["source"], []).append(c)
    for source, items in by_source.items():
        items.sort(key=lambda c: sum(v for k, v in c["signals"].items() if isinstance(v, int)), reverse=True)
        for c in items[:3]:
            sig = {k: v for k, v in c["signals"].items() if isinstance(v, int)}
            print(f"  [{source}] {c['title'][:90]} {sig if sig else ''}")


# ============================================================
# PHASE 2 TEST RUN (borrowed Gemini key, nothing saved or sent)
# ============================================================

@app.function(image=app_image, secrets=borrowed, timeout=3600)     # no Volume: a dry run leaves no trace
def _script_test(title: str, pitch: str, urls: list[str], sheet: dict | None = None, minutes: float = 0) -> dict:
    _gemini_only()
    import tempfile

    import config

    config.DATA_DIR = tempfile.mkdtemp()
    from research import factsheet, gather
    from script import writer

    topic = {"title": title, "pitch": pitch,
             "sources": [{"url": u, "title": "", "source": "test"} for u in urls]}
    notes = []
    if sheet is None:                      # a saved fact sheet skips the research (cheaper re-tests)
        sources, notes = gather.gather(topic, _fetch_texts)
        sheet = factsheet.build(topic, sources)
    script = writer.write(topic, sheet, **({"minutes": minutes} if minutes else {}))
    return {"notes": notes, "sheet": sheet, "script": script, "readable": writer.as_readable(script)}


@app.function(image=app_image, secrets=borrowed, timeout=1800)     # no Volume: a dry run leaves no trace
def _short_test(title: str, sheet: dict, seconds: int, tone: str) -> dict:
    _gemini_only()
    from script import reel_writer
    short = reel_writer.write_short({"title": title}, sheet, seconds=seconds, tone=tone)
    return {"short": short, "readable": reel_writer.as_readable(short)}


@app.function(image=app_image, secrets=borrowed, timeout=600)     # no Volume: a dry run leaves no trace
def _retag_short(short: dict) -> dict:
    _gemini_only()
    from script import reel_writer
    reel_writer.mark_jokes(short["beats"])
    return short


@app.local_entrypoint()
def short_test(sheet: str = "data/test_scripts/what-is-speculative-decoding.json", seconds: int = 50,
               tone: str = "deadpan", render: bool = False, suffix: str = "", saved_short: str = "", retag: bool = False):
    """
    A Short written by the real Gemini (borrowed key) from a saved fact sheet -> data/test_scripts/<topic>-short.txt/.json.
    --render also voices and renders it as a vertical Short (half resolution) -> data/test_videos/.
    --saved-short data/test_scripts/x-short.json renders that saved Short instead of writing a new one.
    """
    import json
    import time
    with open(os.path.join(_HERE, sheet), encoding="utf-8") as fh:
        saved = json.load(fh)["sheet"]
    title = saved.get("topic") or "Untitled"
    if saved_short:
        from script import reel_writer
        with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
            short = json.load(fh)["short"]
        if retag:                                     # the strict joke check (only real jokes get acted)
            short = _retag_short.remote(short)
        out = {"short": short, "readable": reel_writer.as_readable(short)}
    else:
        out = _short_test.remote(title, saved, seconds, tone)
        short = out["short"]
    folder = os.path.join(_HERE, "data", "test_scripts")
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, "".join(c if c.isalnum() else "-" for c in title.lower())[:60].strip("-") + "-short" + suffix)
    with open(base + ".txt", "w", encoding="utf-8") as fh:
        fh.write(out["readable"])
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump({"short": short, "sheet": saved}, fh, ensure_ascii=False, indent=1)
    print(f"Short: '{short['title']}', {len(short['beats'])} beats, {short['words']} words (~{short['est_seconds']} s); "
          f"{len(short['issues'])} issue(s) -> {base}.txt")
    for issue in short["issues"]:
        print("  - " + issue)
    if render:
        from script import reel_writer
        from video import themes
        script = reel_writer.as_reel_script(short)
        spoken = narrate(script, tone=tone, captions=True)
        theme = themes.roll()
        name = os.path.basename(base) + f"-{theme['name']}-{time.strftime('%m%d-%H%M')}.mp4"
        res = _wait(render_episode.spawn(script, spoken["wavs"], spoken["durations"], theme, save_as=f"test/{name}",
                                         scale=0.5, aspect="portrait", words=spoken.get("words")))
        target = os.path.join(_HERE, "data", "test_videos", name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _fetch_render(res, target)
        print(f"Rendered {res['timeline']['seconds']:.0f}s -> {target} (+ .voice.wav)")
        if res.get("notes"):
            print("Stage notes: " + "; ".join(res["notes"]))


@app.function(image=app_image, volumes={"/data": volume}, timeout=3600,     # the Gemini key only: Telegram stays off
              secrets=[modal.Secret.from_name(_n("ytauto"), required_keys=["GEMINI_API_KEY"])])
def _pipeline_test(short: dict, topic: dict) -> dict:
    """The live video stage on a throw-away episode: plant an approved Short, run produce_video exactly as the
    daily flow does, return the result + preview, then remove the episode so the live system never sees it."""
    import time

    import bot
    from episodes import runner
    from services import store

    key = "pipeline-test"
    volume.reload()
    store.write(f"episodes/{key}.json", {"date": key, "status": "approved", "topic": topic, "title": short["title"]})
    store.write(f"episodes/{key}/script.json", short)
    try:
        runner.claim(key, time.time())
        ep = runner.produce_video(key, _make_video, notify=bot.send_video_review)
        saved = store.path(f"episodes/{key}/preview.mp4")
        return {"episode": ep, "preview": saved.read_bytes() if saved.is_file() else None}
    finally:
        import shutil
        store.path(f"episodes/{key}.json").unlink(missing_ok=True)
        shutil.rmtree(store.path(f"episodes/{key}"), ignore_errors=True)
        volume.commit()


@app.local_entrypoint()
def pipeline_test(saved_short: str = "data/test_scripts/what-is-speculative-decoding-short.json"):
    """The daily flow's video stage in the cloud (full resolution, Telegram off) -> data/test_videos/pipeline-*.mp4."""
    import json
    import time
    with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
        saved = json.load(fh)
    short = dict(saved["short"], format="short", structure="short")
    out = _wait(_pipeline_test.spawn(short, {"title": saved["sheet"].get("topic", "Test")}))   # rides out drops
    ep = out["episode"]
    print(f"Episode: {ep['status']} {ep.get('error', '')} video={ep.get('video')} {ep.get('video_seconds')}s")
    if out.get("preview"):
        name = os.path.join(_HERE, "data", "test_videos", f"pipeline-preview-{time.strftime('%m%d-%H%M')}.mp4")
        with open(name, "wb") as fh:
            fh.write(out["preview"])
        print(f"Preview ({len(out['preview']) / 1e6:.1f} MB) -> {name}")
    if ep.get("video"):
        full = os.path.join(_HERE, "data", "test_videos", f"pipeline-full-{time.strftime('%m%d-%H%M')}.mp4")
        _fetch_render({"path": ep["video"]}, full)
        print(f"Full resolution -> {full}")


@app.local_entrypoint()
def script_test(title: str = "What is speculative decoding?", pitch: str = "", urls: str = "",
                sheet: str = "", minutes: float = 0, suffix: str = ""):
    """
    Research + script with the real Gemini (borrowed key); prints a summary, saves the script locally.
    --sheet data/test_scripts/x.json reuses that run's fact sheet (no research); --minutes sets the length.
    """
    import json
    saved = None
    if sheet:
        with open(os.path.join(_HERE, sheet), encoding="utf-8") as fh:
            saved = json.load(fh)["sheet"]
        title = saved.get("topic") or title
    out = _script_test.remote(title, pitch, [u for u in urls.split(",") if u], saved, minutes)
    sheet, script = out["sheet"], out["script"]
    print(f"\nSources used ({len(sheet['sources'])}):")
    for s in sheet["sources"]:
        print(f"  {s['id']} [{s['origin']}] {s['url'][:100]}")
    if out["notes"]:
        print("Skipped: " + "; ".join(out["notes"])[:600])
    print(f"Fact sheet: {len(sheet['facts'])} sourced facts")
    folder = os.path.join(_HERE, "data", "test_scripts")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, "".join(c if c.isalnum() else "-" for c in title.lower())[:60].strip("-") + suffix + ".txt")
    with open(name, "w", encoding="utf-8") as fh:
        fh.write(out["readable"])
    with open(name[:-4] + ".json", "w", encoding="utf-8") as fh:        # for video_test
        json.dump({"script": script, "sheet": sheet}, fh, ensure_ascii=False, indent=1)
    print(f"Script: {script['words']} words, ~{script['est_minutes']} min, {len(script['scenes'])} scenes, "
          f"structure {script['structure']}; {len(script['issues'])} issue(s) flagged")
    print(f"Readable script saved to {name}")


# ============================================================
# PHASE 3: VOICE AND RENDER
# ============================================================

# Kokoro via its ONNX build (plain data, not pickle; see voice/speak.py).
# Files are fetched once at image build and their SHA-256 printed in the
# build log; speak.verify_model_files() checks them against the pins.
_KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
tts_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ffmpeg")
    .pip_install("kokoro-onnx>=0.4,<0.5", "soundfile>=0.12", "numpy>=1.26", "python-dotenv>=1.0")
    .run_commands(
        "mkdir -p /models/kokoro",
        f"curl -fsSL -o /models/kokoro/kokoro-v1.0.onnx {_KOKORO}/kokoro-v1.0.onnx",
        f"curl -fsSL -o /models/kokoro/voices-v1.0.bin {_KOKORO}/voices-v1.0.bin",
        "sha256sum /models/kokoro/*",
    )
    .env({"OMNITEK_DRY": "1" if _DRY else "0"})
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py")
    .add_local_dir(os.path.join(_HERE, "voice"), "/root/voice", ignore=["__pycache__"])
)

# Remotion: Node 20 + headless Chrome's libraries; npm packages installed
# from the cloud-generated lockfile without running install scripts.
render_image = (
    modal.Image.from_registry("node:20-bookworm-slim", add_python="3.12")
    .apt_install("ffmpeg", "libnss3", "libdbus-1-3", "libatk1.0-0", "libgbm-dev", "libasound2", "libxrandr2",
                 "libxkbcommon-dev", "libxfixes3", "libxcomposite1", "libxdamage1", "libatk-bridge2.0-0",
                 "libpango-1.0-0", "libcairo2", "libcups2", "fonts-noto-color-emoji")
    .pip_install("python-dotenv>=1.0")
    .add_local_file(os.path.join(_HERE, "render", "package.json"), "/root/render/package.json", copy=True)
    .add_local_file(os.path.join(_HERE, "render", "package-lock.json"), "/root/render/package-lock.json", copy=True)
    .run_commands(
        "cd /root/render && npm ci --ignore-scripts --no-audit --no-fund",
        "cd /root/render && npx remotion browser ensure",
    )
    .env({"OMNITEK_DRY": "1" if _DRY else "0"})
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py")
    .add_local_dir(os.path.join(_HERE, "voice"), "/root/voice", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "video"), "/root/video", ignore=["__pycache__"])
    .add_local_file(os.path.join(_HERE, "script", "scenes.py"), "/root/script/scenes.py")    # icon names for video/stage.py
    .add_local_file(os.path.join(_HERE, "script", "__init__.py"), "/root/script/__init__.py")
    .add_local_file(os.path.join(_HERE, "script", "series.py"), "/root/script/series.py")      # series names (video/props.py)
    .add_local_dir(os.path.join(_HERE, "render", "src"), "/root/render/src")
    .add_local_dir(os.path.join(_HERE, "brand"), "/root/brand", ignore=["source"])
    .add_local_file(os.path.join(_HERE, "render", "tsconfig.json"), "/root/render/tsconfig.json")
)


@app.function(image=render_image, volumes={"/data": volume}, timeout=900, cpu=4.0)
def _social_clip(path: str) -> bytes:
    """A Short re-encoded the way Meta's Reels want it (WaveCraft's social/media.py did this before every post:
    Instagram refused our raw render with "ProcessingFailedError", 2026-12-10): H.264 high profile, yuv420p, 30 fps,
    AAC 48 kHz stereo, index at the front. No secrets here."""
    import subprocess
    import tempfile
    volume.reload()
    with tempfile.TemporaryDirectory() as d:
        out = f"{d}/reel.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"/data/{path}", "-vf", "format=yuv420p", "-r", "30",
                        "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "20",
                        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", out],
                       check=True, timeout=800)
        return open(out, "rb").read()



@app.function(image=tts_image, cpu=4.0, memory=4096, timeout=1800)
def speak_scenes(script: dict, voice: str = "am_michael") -> dict:
    """Narration per scene: {"wavs": {id: bytes}, "durations": {id: seconds}, "model": hashes}."""
    from voice import speak

    hashes = speak.verify_model_files()
    wavs, durations = speak.speak_scenes(script, voice=voice)
    return {"wavs": wavs, "durations": durations, "model": hashes}


def narrate(script: dict, voice: str = "british", tone: str = "deadpan", speed: int = 100, lock: str = "acted",
            captions: bool = False, fix_words: bool = True) -> dict:
    """Narration for every scene/beat with the chosen voice (services/settings.py "voice"/"tone"/"voice_speed"/
    "voice_lock", speed in percent)."""
    if voice == "kokoro":
        return speak_scenes.remote(script, "am_michael")
    from voice import pronounce

    lines = [{"id": s["id"], "text": s["narration"], "note": s.get("note", ""), "joke": bool(s.get("joke"))}
             for s in script["scenes"]]
    chat = None
    if fix_words and os.environ.get("GEMINI_API_KEY"):    # in the cloud; a local test run uses the grammar rules
        from services import llm
        chat = llm.tiered("light")
    for line in pronounce.fix_lines(lines, chat):          # "read" said "reed" or "red" as meant (voice/pronounce.py)
        if "speak" in line:
            line["show"], line["text"] = line["text"], line.pop("speak")     # voice the respelling, caption the word
    if voice == "gemini":
        # The Mad Scientist (owner, 2026-12-09): the whole script in ONE free Gemini request (one voice, one
        # performance), then cut back into lines where the recogniser hears each end. No quiet fallback to the old
        # voice (owner: "even the voice changed to that old AI like voice"): a take that can't be cut is made again,
        # and if Gemini still fails the video step fails, the owner is told, and the runner retries an hour later.
        for attempt in range(2):
            take = _gemini_speak.remote(lines)
            out = Narrator().split_take.remote(take, lines, speed / 100, captions)
            if out:
                return out
            print(f"Gemini narration take {attempt + 1} couldn't be cut into lines; trying a new take")
        raise RuntimeError("the Mad Scientist narration couldn't be lined up with the script twice; will retry")
    return Narrator().speak.remote(lines, voice, tone, speed / 100, lock, captions)


# ============================================================
# PHASE 4: MEDIA (illustrations, screenshots, stock b-roll)
# ============================================================

# Z-Image-Turbo (Apache 2.0, ungated): safetensors only, pinned to a commit,
# checked against the model rules, downloaded once while the image is built.
ZIMAGE_REPO = "Tongyi-MAI/Z-Image-Turbo"
ZIMAGE_REVISION = "f332072aa78be7aecdf3ee76d5c247082da564a6"     # pinned 2026-12-01


def _download_zimage():
    from pathlib import Path

    from huggingface_hub import snapshot_download

    from intake.models import SAFE_PATTERNS, check_pinned, refuse_unsafe

    check_pinned(ZIMAGE_REVISION)
    path = snapshot_download(ZIMAGE_REPO, revision=ZIMAGE_REVISION, allow_patterns=SAFE_PATTERNS,
                             local_dir="/models/zimage")
    refuse_unsafe([str(p.relative_to(path)) for p in Path(path).rglob("*") if p.is_file()])


zimage_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch>=2.6", "diffusers>=0.36", "transformers>=4.51", "accelerate>=1.0", "safetensors>=0.4",
                 "huggingface_hub>=0.26", "pillow>=11")
    .add_local_dir(os.path.join(_HERE, "intake"), "/root/intake", ignore=["__pycache__"], copy=True)
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py", copy=True)
    .pip_install("python-dotenv>=1.0", "requests>=2.32", "defusedxml>=0.7")
    .run_function(_download_zimage)
    .env({"OMNITEK_DRY": "1" if _DRY else "0"})
)

# Qwen3-TTS narrator (voice/qwen.py): pinned safetensors baked in, loaded offline.
def _download_qwen_tts():
    import qwen_models                     # voice/qwen_models.py, baked in on its own (see the image below)
    qwen_models.download()


def _download_aligner():
    import aligner_models                  # voice/aligner_models.py, baked in on its own (see the image below)
    aligner_models.download()


qwen_tts_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("sox", "libsox-fmt-all", "ffmpeg")
    .pip_install("torch==2.8.0", "torchaudio==2.8.0", "qwen-tts==0.1.1", "huggingface_hub>=0.26", "soundfile>=0.12",
                 "numpy>=1.26", "python-dotenv>=1.0", "requests>=2.32", "defusedxml>=0.7")
    # Only what the download needs is baked in before it, so editing the voice code doesn't re-download
    # the models (voice/qwen_models.py); the rest of the code is mounted afterwards.
    .add_local_dir(os.path.join(_HERE, "intake"), "/root/intake", ignore=["__pycache__"], copy=True)
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py", copy=True)
    .add_local_file(os.path.join(_HERE, "voice", "qwen_models.py"), "/root/qwen_models.py", copy=True)
    .run_function(_download_qwen_tts)
    .add_local_file(os.path.join(_HERE, "voice", "aligner_models.py"), "/root/aligner_models.py", copy=True)
    .run_function(_download_aligner)          # its own step: adding it didn't re-download the voice models
    .env({"OMNITEK_DRY": "1" if _DRY else "0", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    .add_local_dir(os.path.join(_HERE, "voice"), "/root/voice", ignore=["__pycache__"])
)


@app.cls(image=qwen_tts_image, gpu="L4", timeout=1800, scaledown_window=60)
class Narrator:
    """Human-sounding narration (Qwen3-TTS). No secrets: text in, WAV out."""

    def _model(self, name: str):
        import torch
        from qwen_tts import Qwen3TTSModel

        from voice import qwen
        return Qwen3TTSModel.from_pretrained(f"{qwen.MODEL_DIR}/{name}", device_map="cuda:0", dtype=torch.bfloat16,
                                             attn_implementation="sdpa")

    def _voiceprint(self, base, samples, sr: int):
        """Qwen's own speaker embedding of a clip (what the Base model clones from): one vector per voice."""
        import librosa
        import numpy as np
        import torch

        target = base.model.speaker_encoder_sample_rate
        y = np.asarray(samples, dtype=np.float32)
        if sr != target:
            y = librosa.resample(y, orig_sr=sr, target_sr=target)
        return torch.as_tensor(base.model.extract_speaker_embedding(audio=y, sr=target)).float().flatten().cpu()

    def _words_heard(self, samples, sr: int) -> list[tuple[str, float, float]]:
        """(word, start, end) in seconds, as the pinned recogniser hears the take (voice/aligner_models.py)."""
        import librosa
        import numpy as np
        import torch

        from voice.aligner_models import ALIGNER_DIR
        if getattr(self, "_asr", None) is None:
            from transformers import pipeline
            self._asr = pipeline("automatic-speech-recognition", model=ALIGNER_DIR, device="cuda:0", torch_dtype=torch.float16)
        y = np.asarray(samples, dtype=np.float32)
        if sr != 16000:
            y = librosa.resample(y, orig_sr=sr, target_sr=16000)
        out = self._asr({"raw": y, "sampling_rate": 16000}, return_timestamps="word")
        words = []
        for c in out.get("chunks", []):
            start, end = c.get("timestamp") or (None, None)
            if start is None:
                continue
            words.append((c.get("text", ""), float(start), float(end if end is not None else start + 0.3)))
        return words

    @modal.method()
    def hear(self, wav: bytes, start: float, end: float) -> list[list]:
        """Every word the recogniser hears in a stretch (<= 30 s) of a finished narration track, as
        [word, start, end] in seconds of the whole track (video/redo.py rebuilds older videos' timing from these)."""
        import io

        import soundfile as sf
        y, sr = sf.read(io.BytesIO(wav), dtype="float32")
        if y.ndim > 1:
            y = y.mean(axis=1)
        clip = y[int(start * sr):int(end * sr)]
        return [[w, round(s + start, 3), round(e + start, 3)] for w, s, e in self._words_heard(clip, sr)]

    @modal.method()
    def heard(self, wav: bytes, start: float, end: float, texts: list[str]) -> list[list]:
        """When each word of `texts` (consecutive lines) is said in a stretch of a finished narration track:
        one [[word, start, end], ...] per text, in seconds of the whole track (for redo_beat)."""
        import io
        import re

        import soundfile as sf

        from voice import qwen
        y, sr = sf.read(io.BytesIO(wav), dtype="float32")
        if y.ndim > 1:
            y = y.mean(axis=1)
        clip = y[int(start * sr):int(end * sr)]
        timed = qwen.word_times(self._words_heard(clip, sr), " ".join(texts))
        out, k = [], 0
        for t in texts:
            n = len(re.findall(r"\S+", t))
            out.append([[w, round(s + start, 3), round(e + start, 3)] for w, s, e in timed[k:k + n]])
            k += n
        return out

    @modal.method()
    def speak(self, lines: list[dict], voice: str = "ryan", tone: str = "deadpan", speed: float | None = None,
              lock: str = "anchor", captions: bool = False) -> dict:
        """One WAV per line ({"id", "text", "note"}): {"wavs", "durations", "model", "match"}.
        Acted lines are voiced a few sentences per take (one performance, so one voice) with feelings-only
        directions, then split back into lines at the pauses. lock (voice/qwen.py LOCKS): anchor = best of TAKES
        by closeness to the locked voice at the episode's usual pitch; clone = clones of the locked voice, no acting;
        off = one take. Every line is then trimmed, paced evenly and sped up to `speed` (pitch kept)."""
        import io

        import soundfile as sf
        import torch

        from voice import qwen
        speed = qwen.SPEED if speed is None else speed
        locked = qwen.locked_ref(voice)
        lock = lock if locked and lock in qwen.LOCKS else "off"
        ids, texts = [l["id"] for l in lines], [l["text"] for l in lines]
        takes, match, shifts, group_of = {}, {}, None, {}
        if lock != "off":
            base = self._model("base")
            ref, ref_sr = sf.read(io.BytesIO(locked[0]), dtype="float32")
        if lock == "acted":
            # Acted lines are PERFORMED the way the mood clips were made (owner, 2026-12-05: "make the actual clip
            # voice happen the same as how the mood clips were generated"): the voice description + the mood's
            # direction, ACTED_TAKES takes, the one most like the locked voice kept. Plain lines copy the locked clip.
            import torch
            main = base.create_voice_clone_prompt(ref_audio=(ref, ref_sr), ref_text=locked[1])[0]
            anchor = self._voiceprint(base, ref, ref_sr)
            _, _, feelings = qwen.plan(lines, voice, tone)
            line_moods = [qwen.line_mood(qwen.calm_note(f) if tone == "deadpan" else f, bool(l.get("joke")))
                          for f, l in zip(feelings, lines)]
            line_moods = ["calm" if i < qwen.HOOK_CALM else m for i, m in enumerate(line_moods)]
            calm = [i for i, m in enumerate(line_moods) if m == "calm"]
            acted = [i for i, m in enumerate(line_moods) if m != "calm"]
            sr = 24000
            for a in range(0, len(calm), qwen.BATCH):
                part = calm[a:a + qwen.BATCH]
                out, sr = base.generate_voice_clone(text=[texts[i] for i in part], language=["English"] * len(part),
                                                    voice_clone_prompt=[main])
                for i, w in zip(part, out):
                    for _ in range(2):                # a plain line with a laugh in it is voiced again
                        if not qwen.laughs(self._words_heard(w, sr), texts[i]):
                            break
                        w = base.generate_voice_clone(text=[texts[i]], language=["English"], voice_clone_prompt=[main])[0][0]
                    takes[ids[i]] = w
            if acted:
                design = self._model("design")
                persona = qwen.VOICE_PERSONAS.get(voice, qwen.DEADPAN_PERSONA)
                k = qwen.ACTED_TAKES
                step = max(1, qwen.BATCH // k)
                for a in range(0, len(acted), step):
                    part = acted[a:a + step]
                    words = [texts[i] for i in part for _ in range(k)]
                    notes = [qwen.acting(persona, line_moods[i]) for i in part for _ in range(k)]
                    out, sr = design.generate_voice_design(text=words, language=["English"] * len(words), instruct=notes)
                    for n, i in enumerate(part):
                        options = out[n * k:(n + 1) * k]
                        sims = [float(torch.nn.functional.cosine_similarity(self._voiceprint(base, o, sr), anchor, dim=0))
                                - (1.0 if qwen.laughs(self._words_heard(o, sr), texts[i]) else 0.0)   # never a laughing take
                                for o in options]
                        best = qwen.best_take(sims)
                        takes[ids[i]], match[ids[i]] = options[best], round(sims[best], 3)
            used = {m: line_moods.count(m) for m in dict.fromkeys(line_moods)}
            label = f"qwen3-tts {voice}: plain lines cloned, acted lines performed (best of {qwen.ACTED_TAKES}), moods {used}"
        moods = qwen.mood_refs(voice) if lock == "moods" else {}
        if lock == "moods" and not moods:
            lock = "clone"                            # no mood clips made for this voice yet
        if lock == "acted":
            pass                                      # done above
        elif lock in ("clone", "moods"):             # every line cloned: WHO from the locked clip...
            import dataclasses
            main = base.create_voice_clone_prompt(ref_audio=(ref, ref_sr), ref_text=locked[1])[0]
            items = {"calm": main}
            for name, (data, words) in moods.items():  # ...HOW from the mood clip matching the line's feeling
                audio, rate = sf.read(io.BytesIO(data), dtype="float32")
                item = base.create_voice_clone_prompt(ref_audio=(audio, rate), ref_text=words)[0]
                if qwen.MOOD_SWAP and dataclasses.is_dataclass(item):
                    item = dataclasses.replace(item, ref_spk_embedding=main.ref_spk_embedding)
                items[name] = item
            _, _, feelings = qwen.plan(lines, voice, tone) if voice in qwen.VOICES else (None, None, [""] * len(lines))
            line_moods = [qwen.line_mood(qwen.calm_note(f) if tone == "deadpan" else f, bool(l.get("joke"))) if moods else "calm"
                          for f, l in zip(feelings, lines)]
            for i in range(0, len(lines), qwen.BATCH):
                chunk, chunk_moods = lines[i:i + qwen.BATCH], line_moods[i:i + qwen.BATCH]
                out, sr = base.generate_voice_clone(text=[l["text"] for l in chunk], language=["English"] * len(chunk),
                                                    voice_clone_prompt=[items.get(m, main) for m in chunk_moods])
                for line, samples in zip(chunk, out):
                    takes[line["id"]] = samples
            used = {m: line_moods.count(m) for m in dict.fromkeys(line_moods)}
            label = (f"qwen3-tts clone of locked {voice}" + (f", moods {used}" if moods else ""))
        else:
            kind, speaker, feelings = qwen.plan(lines, voice, tone)
            model = self._model(kind)
            k = qwen.TAKES if lock == "anchor" else 1
            anchor = self._voiceprint(base, ref, ref_sr) if lock == "anchor" else None

            def ranked(options, rate, centre):
                """Takes best first: most like the locked voice, at the episode's usual pitch."""
                if lock != "anchor":
                    return [(o, None) for o in options]
                scored = []
                for o in options:
                    sim = float(torch.nn.functional.cosine_similarity(self._voiceprint(base, o, rate), anchor, dim=0))
                    spread = qwen.pitch_spread(o, rate) if tone == "deadpan" else 0.0     # calm narrator: steadiest take
                    scored.append((qwen.take_score(sim, qwen.median_pitch(o, rate), centre, spread), o, sim))
                return [(o, sim) for _, o, sim in sorted(scored, key=lambda x: -x[0])]

            # a few sentences per take (one performance, so one voice), cut back into sentence segments where the
            # recogniser heard each one end, and the segments joined back into lines. Staccato runs get takes of their own.
            segs = qwen.segments(texts)
            seg_texts = [sg["text"] for sg in segs]
            groups = qwen.chunk_segments(segs)

            def perform_groups(grps):
                jobs = [(" ".join(seg_texts[i] for i in grp), qwen.direction([feelings[segs[i]["line"]] for i in grp], voice, tone, kind))
                        for grp in grps]
                step, got, rate = max(1, qwen.BATCH // k), {}, 24000
                for a in range(0, len(jobs), step):
                    part = jobs[a:a + step]
                    words = [j[0] for j in part for _ in range(k)]
                    notes = [j[1] for j in part for _ in range(k)]
                    en = ["English"] * len(words)
                    if kind == "custom":
                        out, rate = model.generate_custom_voice(text=words, language=en, speaker=[speaker] * len(words), instruct=notes)
                    else:
                        out, rate = model.generate_voice_design(text=words, language=en, instruct=notes)
                    for n in range(len(part)):
                        got[a + n] = out[n * k:(n + 1) * k]
                return got, rate

            got, sr = perform_groups(groups)
            centre = qwen.pitch_centre([qwen.median_pitch(o, sr) for opts in got.values() for o in opts]) if lock == "anchor" else 0.0
            seg_audio, seg_take, seg_sim, retry = {}, {}, {}, []
            for g, grp in enumerate(groups):
                for take, sim in ranked(got[g], sr, centre):
                    if len(grp) == 1:
                        pieces = [take]
                    else:
                        cuts = qwen.cut_times(self._words_heard(take, sr), [seg_texts[i] for i in grp])
                        pieces = qwen.split_at_times(take, sr, cuts) if cuts else None
                    if pieces:
                        for i, piece in zip(grp, pieces):
                            seg_audio[i], seg_take[i], seg_sim[i] = piece, g, sim
                        break
                else:
                    retry += grp                      # no take lined up with the script: voice these segments alone
            if retry:
                singles = [[i] for i in retry]
                again, sr = perform_groups(singles)
                for n, grp in enumerate(singles):
                    take, sim = ranked(again[n], sr, centre)[0]
                    seg_audio[grp[0]], seg_take[grp[0]], seg_sim[grp[0]] = take, len(groups) + n, sim
            for li, line_id in enumerate(ids):        # each line = its segments, joined with a short natural gap
                mine = [i for i, sg in enumerate(segs) if sg["line"] == li]
                takes[line_id] = qwen.join_segments([seg_audio[i] for i in mine], sr)
                group_of[line_id] = seg_take[mine[0]]
                sims = [seg_sim[i] for i in mine if seg_sim[i] is not None]
                if sims:
                    match[line_id] = round(min(sims), 3)
            chunk_info = f"{len(groups)} takes for {len(segs)} segments, {len(retry)} segment(s) re-voiced alone"
            label = (f"qwen3-tts {kind}/{speaker or 'designed'}, {chunk_info}"
                     + (f", best of {k} matched to locked {voice}" if lock == "anchor" else ""))
        # all lines at once, so slow ones can be evened out against the episode's typical pace
        groups_for_pace = [group_of[i] for i in ids] if lock not in ("clone", "moods", "acted") else None
        done = qwen.finish_all(texts, [takes[i] for i in ids], sr, speed, shifts, groups_for_pace)
        words = {}
        if captions:                                  # when each word is said in the FINAL audio, for burned-in captions
            shown = {l["id"]: l.get("show", l["text"]) for l in lines}     # the script's word, not a respelling
            for line_id, (wav, _) in zip(ids, done):
                audio, rate = sf.read(io.BytesIO(wav), dtype="float32")
                words[line_id] = [list(w) for w in qwen.word_times(self._words_heard(audio, rate), shown[line_id])]
        return {"wavs": {i: w for i, (w, _) in zip(ids, done)}, "durations": {i: d for i, (_, d) in zip(ids, done)},
                "model": f"{label} ({tone}, x{speed:g})", "match": match, "words": words,
                "pitch_fixes": {i: s for i, s in zip(ids, shifts or []) if s}}

    def _heard_long(self, y, sr: int) -> list[tuple[str, float, float]]:
        """Every word heard in a take of any length: the recogniser takes up to 30 s, so the take is cut into
        windows at the quietest moment between 22 and 28 s of each one."""
        import numpy as np
        win = max(1, int(sr * 0.02))
        words, start = [], 0
        while start < len(y):
            end = len(y)
            if end - start > 28 * sr:
                lo, hi = start + 22 * sr, start + 28 * sr
                seg = y[lo:hi]
                n = len(seg) // win
                rms = np.sqrt((seg[:n * win].reshape(n, win) ** 2).mean(axis=1))
                end = lo + int(np.argmin(rms)) * win + win // 2
            words += [(w, s + start / sr, e + start / sr) for w, s, e in self._words_heard(y[start:end], sr)]
            start = end
        return words

    @modal.method()
    def split_take(self, wav: bytes, lines: list[dict], speed: float = 1.0, captions: bool = False) -> dict | None:
        """One whole-script take (the Gemini narrator) cut into its lines, shaped like speak()'s answer:
        {"wavs", "durations", "model", "match", "words", "pitch_fixes"}. None when the cut can't be trusted
        (the caller then uses the old narrator)."""
        import io
        import re

        import soundfile as sf

        from voice import gemini_tts, qwen
        y, sr = sf.read(io.BytesIO(wav), dtype="float32")
        if y.ndim > 1:
            y = y.mean(axis=1)
        texts = [l["text"] for l in lines]
        heard = self._heard_long(y, sr)
        timed = qwen.word_times(heard, " ".join(texts))
        per_line, k = [], 0
        for t in texts:
            n = len(re.findall(r"\S+", t))
            per_line.append(timed[k:k + n])
            k += n
        said = {t for w, _, _ in heard for t in qwen._tokens(w)}
        script = [t for x in texts for t in qwen._tokens(x)]
        if not script or sum(1 for t in script if t in said) / len(script) < 0.75:
            return None                                       # the take skipped or garbled a stretch
        cuts = gemini_tts.line_cuts(per_line)
        if cuts is None:
            return None
        pieces = qwen.split_at_times(y, sr, cuts)
        # The take's own pauses are kept (owner, 2026-12-09: "it feels sped up"): each piece keeps half of the gap
        # on either side of its cut; trimming them to 0.06 s squeezed every sentence break. Only a pause over 0.9 s
        # is shortened.
        # Pace check (owner, 2026-12-18: "some sentences sound rushed"): the narrator sets its own speed and sped up
        # through the take (the last line ran 4.4 words a second). Any line much faster than the take's own pace
        # is slowed to it, pitch kept, by at most 15%; nothing is ever sped up.
        slow = gemini_tts.pace_factors([len(w) for w in per_line],
                                       [(w[-1][2] - w[0][1]) if w else 0.0 for w in per_line])
        done = []
        for p, f in zip(pieces, slow):
            wav, seconds = qwen.wav_bytes(qwen.tighten_inside(p, sr, 0.9), sr)
            factor = speed * f
            if abs(factor - 1.0) >= 1e-3:
                wav = qwen.faster(wav, factor)
                seconds = round(sf.info(io.BytesIO(wav)).frames / sr, 3)
            done.append((wav, seconds))
        if any(f < 0.999 for f in slow):
            print("PACE slowed lines:", [(l["id"], round(f, 2)) for l, f in zip(lines, slow) if f < 0.999], flush=True)
        ids = [l["id"] for l in lines]
        words = {}
        if captions:
            shown = {l["id"]: l.get("show", l["text"]) for l in lines}
            for line_id, (w, _) in zip(ids, done):
                audio, rate = sf.read(io.BytesIO(w), dtype="float32")
                words[line_id] = [list(x) for x in qwen.word_times(self._words_heard(audio, rate), shown[line_id])]
        return {"wavs": {i: w for i, (w, _) in zip(ids, done)}, "durations": {i: d for i, (_, d) in zip(ids, done)},
                "model": f"gemini {gemini_tts.MODEL} {gemini_tts.NARRATOR_VOICE} (Mad Scientist), one take cut into "
                         f"{len(ids)} lines (x{speed:g})",
                "match": {}, "words": words, "pitch_fixes": {}}

    @modal.method()
    def mood_test(self, voice: str, text: str) -> dict:
        """Diagnosis: one line voiced calm, then in each mood with the locked voice's fingerprint swapped in and
        without it. {name: [WAV, pitch spread in semitones]} (more spread = more acting)."""
        import dataclasses
        import io

        import soundfile as sf

        from voice import qwen
        base = self._model("base")
        locked = qwen.locked_ref(voice)
        ref, ref_sr = sf.read(io.BytesIO(locked[0]), dtype="float32")
        main = base.create_voice_clone_prompt(ref_audio=(ref, ref_sr), ref_text=locked[1])[0]
        names, items = ["calm"], [main]
        for mood, (data, words) in qwen.mood_refs(voice).items():
            audio, rate = sf.read(io.BytesIO(data), dtype="float32")
            own = base.create_voice_clone_prompt(ref_audio=(audio, rate), ref_text=words)[0]
            swapped = dataclasses.replace(own, ref_spk_embedding=main.ref_spk_embedding) if dataclasses.is_dataclass(own) else own
            names += [f"{mood}-swapped", f"{mood}-own"]
            items += [swapped, own]
        out, sr = base.generate_voice_clone(text=[text] * len(items), language=["English"] * len(items), voice_clone_prompt=items)
        return {n: [qwen.wav_bytes(qwen.trim(w, sr), sr)[0], round(qwen.pitch_spread(w, sr), 2)] for n, w in zip(names, out)}

    @modal.method()
    def voice_lab(self, lines: list[dict], voice: str = "british", takes: int = 3) -> dict:
        """Voice-only comparison of ways to keep the locked voice AND act (owner, 2026-12-09: the video's voice
        "sounds nothing like the one we locked ... almost no acting ... switching to another between sentences").
        {name: {"wav", "seconds", "match", "heard", "how"}}: match = closeness to the locked clip by Qwen's speaker
        encoder (1 = identical), heard = share of the script's words the recogniser heard (whole takes are checked
        in 28 s windows, the recogniser's limit)."""
        import io

        import numpy as np
        import soundfile as sf
        import torch

        from voice import qwen
        texts = [l["text"] for l in lines]
        whole = " ".join(texts)
        locked = qwen.locked_ref(voice)
        base = self._model("base")
        ref, ref_sr = sf.read(io.BytesIO(locked[0]), dtype="float32")
        anchor = self._voiceprint(base, ref, ref_sr)
        main = base.create_voice_clone_prompt(ref_audio=(ref, ref_sr), ref_text=locked[1])[0]
        moods = qwen.mood_refs(voice)

        def heard(w, sr):
            words, step = [], 28 * sr
            for a in range(0, len(w), step):
                words += self._words_heard(w[a:a + step], sr)
            return words

        def best(options, sr, text):
            """The take most like the locked voice among those that said the script and didn't laugh."""
            scored = []
            for o in options:
                h = heard(o, sr)
                m = float(torch.nn.functional.cosine_similarity(self._voiceprint(base, o, sr), anchor, dim=0))
                scored.append((m, qwen.coverage(h, text), qwen.laughs(h, text), o))
            top = max(c for _, c, _, _ in scored)
            fair = [s for s in scored if s[1] >= top - 0.05 and not s[2]] or [s for s in scored if s[1] >= top - 0.05]
            m, c, _, o = max(fair, key=lambda s: s[0])
            return o, round(m, 3), round(c, 3)

        out = {}

        def keep(name, samples, sr, m, c, how):
            wav, seconds = qwen.wav_bytes(samples, sr)
            out[name] = {"wav": wav, "seconds": seconds, "match": m, "heard": c, "how": how}

        # A: the whole script in ONE take, cloned from the locked clip.
        wavs, sr = base.generate_voice_clone(text=[whole] * takes, language=["English"] * takes, voice_clone_prompt=[main] * takes)
        o, m, c = best(wavs, sr, whole)
        keep("A-locked-one-take", qwen.tighten(o, sr), sr, m, c,
             f"whole script in one take, cloned from the locked clip (best of {takes})")

        # C: the whole script in ONE take, cloned from the locked clip followed by two mood clips (same voice), so the
        # reference itself shows the range of delivery.
        mix = [ref]
        words = [locked[1]]
        for name in qwen.LAB_MIX:
            if name in moods:
                audio, rate = sf.read(io.BytesIO(moods[name][0]), dtype="float32")
                mix += [np.zeros(int(ref_sr * 0.4), dtype=np.float32), audio]
                words.append(moods[name][1])
        mixed = base.create_voice_clone_prompt(ref_audio=(np.concatenate(mix), ref_sr), ref_text=" ".join(words))[0]
        wavs, sr = base.generate_voice_clone(text=[whole] * takes, language=["English"] * takes, voice_clone_prompt=[mixed] * takes)
        o, m, c = best(wavs, sr, whole)
        keep("C-locked-mixed-ref-one-take", qwen.tighten(o, sr), sr, m, c,
             f"whole script in one take, cloned from the locked clip + the {' and '.join(qwen.LAB_MIX)} mood clips (best of {takes})")

        # D: the whole script PERFORMED in one take by the voice-design model from the locked voice's own casting
        # description (how the locked clip was born), the take most like the locked clip kept.
        design = self._model("design")
        k = takes + 1
        note = f"{qwen.VOICE_PERSONAS.get(voice, qwen.DEADPAN_PERSONA)} {qwen.WHOLE_READ}{qwen.NO_LAUGH}"
        wavs, sr = design.generate_voice_design(text=[whole] * k, language=["English"] * k, instruct=[note] * k)
        o, m, c = best(wavs, sr, whole)
        keep("D-performed-one-take", qwen.tighten(o, sr), sr, m, c,
             f"whole script performed in one take from the locked voice's casting description (best of {k} by voice match)")
        ref_wav, ref_s = qwen.wav_bytes(ref, ref_sr)
        out["0-locked-clip"] = {"wav": ref_wav, "seconds": ref_s, "match": 1.0, "heard": 1.0, "how": "the locked clip itself"}
        return out

    @modal.method()
    def mood_candidates(self, voice: str = "british", takes: int = 4) -> dict:
        """For each mood (voice/qwen.py MOODS): `takes` readings by the voice-design model in this voice's description,
        each scored by how much it sounds like the locked clip (speaker encoder). {mood: [[WAV, score], ...]}."""
        import io

        import soundfile as sf
        import torch

        from voice import qwen
        locked = qwen.locked_ref(voice)
        base = self._model("base")
        ref, ref_sr = sf.read(io.BytesIO(locked[0]), dtype="float32")
        anchor = self._voiceprint(base, ref, ref_sr)
        design = self._model("design")
        persona = qwen.VOICE_PERSONAS.get(voice, qwen.DEADPAN_PERSONA)
        out = {}
        for mood, (words, how) in qwen.MOODS.items():
            wavs, sr = design.generate_voice_design(text=[words] * takes, language=["English"] * takes,
                                                    instruct=[f"{persona} For this line: {how}."] * takes)
            out[mood] = []
            for w in wavs:
                clip = qwen.trim(w, sr)
                score = float(torch.nn.functional.cosine_similarity(self._voiceprint(base, clip, sr), anchor, dim=0))
                out[mood].append([qwen.wav_bytes(clip, sr)[0], round(score, 3)])
        return out

    @modal.method()
    def references(self, voice: str = "ryan", takes: int = 3, style: str = "smug") -> list[bytes]:
        """`takes` readings of a reference line (voice/qwen.py REF_STYLES) in a preset voice, trimmed, natural speed."""
        from voice import qwen
        _, speaker = qwen.VOICES[voice]
        text, note = qwen.REF_STYLES.get(style, qwen.REF_LINE)
        out, sr = self._model("custom").generate_custom_voice(text=[text] * takes, language=["English"] * takes,
                                                              speaker=[speaker] * takes, instruct=[note] * takes)
        return [qwen.wav_bytes(qwen.trim(w, sr), sr)[0] for w in out]

    @modal.method()
    def casting(self, cast: str = "first", clone_of: bytes | None = None) -> dict:
        """The casting line in each designed voice of a set (voice/qwen.py CAST_SETS): {name: WAV}. The first set adds the
        Aiden preset; clone_of (a picked clip) adds how that voice sounds once locked, reading another line."""
        import io

        import soundfile as sf

        from voice import qwen
        voices = qwen.CAST_SETS[cast]
        text, n = qwen.CAST_LINE, len(voices)
        out, sr = self._model("design").generate_voice_design(text=[text] * n, language=["English"] * n,
                                                              instruct=[d for _, d in voices])
        clips = {name: qwen.wav_bytes(qwen.trim(w, sr), sr)[0] for (name, _), w in zip(voices, out)}
        if cast == "first":
            aiden, sr = self._model("custom").generate_custom_voice(text=[text], language=["English"], speaker=["Aiden"],
                                                                    instruct=[qwen.CALM])
            clips["aiden-preset"] = qwen.wav_bytes(qwen.trim(aiden[0], sr), sr)[0]
        if clone_of:
            ref, ref_sr = sf.read(io.BytesIO(clone_of), dtype="float32")
            base = self._model("base")
            prompt = base.create_voice_clone_prompt(ref_audio=(ref, ref_sr), ref_text=qwen.CAST_LINE)
            wav, sr = base.generate_voice_clone(text=[qwen.CLONE_DEMO_LINE], language=["English"], voice_clone_prompt=prompt)
            clips["picked-locked"] = qwen.wav_bytes(qwen.trim(wav[0], sr), sr)[0]
        return clips

    @modal.method()
    def bakeoff(self, style: str = "normal") -> dict:
        """The same lines four ways, for choosing a voice by ear."""
        import gc
        import time

        import torch

        from voice import qwen
        persona, reference, sample = qwen.STYLES[style]
        texts = [t for t, _ in sample]
        notes = [n for _, n in sample]
        en = ["English"] * len(texts)
        out, timing = {}, {}

        t0 = time.time()
        custom = self._model("custom")
        for speaker in ("Ryan", "Aiden"):
            wavs, sr = custom.generate_custom_voice(text=texts, language=en, speaker=[speaker] * len(texts), instruct=notes)
            out[f"A-{speaker}" if speaker == "Ryan" else f"B-{speaker}"] = qwen.join(wavs, sr)
        timing["custom"] = round(time.time() - t0, 1)
        del custom; gc.collect(); torch.cuda.empty_cache()

        t0 = time.time()
        design = self._model("design")
        wavs, sr = design.generate_voice_design(text=texts, language=en,
                                                instruct=[f"{persona} For this line: {n}" for n in notes])
        out["C-designed-steered"] = qwen.join(wavs, sr)
        ref, ref_sr = design.generate_voice_design(text=reference, language="English", instruct=persona)
        out["reference"] = qwen.join(ref, ref_sr, gap=0.0)
        timing["design"] = round(time.time() - t0, 1)
        del design; gc.collect(); torch.cuda.empty_cache()

        t0 = time.time()
        base = self._model("base")
        prompt = base.create_voice_clone_prompt(ref_audio=(ref[0], ref_sr), ref_text=reference)
        wavs, sr = base.generate_voice_clone(text=texts, language=en, voice_clone_prompt=prompt)
        out["D-designed-consistent"] = qwen.join(wavs, sr)
        timing["clone"] = round(time.time() - t0, 1)
        return {"wavs": out, "timing": timing}


    @modal.method()
    def accents(self, lines: list[list[str]], speed: float | None = None) -> dict:
        """The same lines in each Indian English accent (voice/qwen.py ACCENTS), one WAV per accent."""
        import io

        import soundfile as sf

        from voice import qwen
        speed = qwen.SPEED if speed is None else speed
        design = self._model("design")
        out = {}
        for name, persona in qwen.ACCENTS.items():
            pairs = qwen.accent_lines([tuple(l) for l in lines], name)
            wavs, sr = design.generate_voice_design(text=[t for t, _ in pairs], language=["English"] * len(pairs),
                                                    instruct=[f"{persona} For this line: {n}" for _, n in pairs])
            parts = []
            for w in wavs:
                data, _ = qwen.finish(w, sr, speed)
                parts.append(sf.read(io.BytesIO(data), dtype="float32")[0])
            out[name] = qwen.join(parts, sr, gap=0.25)
        return out


# A real browser for screenshots: own container, no secrets, no storage.
browser_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright>=1.48", "python-dotenv>=1.0", "requests>=2.32", "defusedxml>=0.7")
    .run_commands("playwright install --with-deps chromium")
    .env({"OMNITEK_DRY": "1" if _DRY else "0"})
    .add_local_file(os.path.join(_HERE, "config.py"), "/root/config.py")
    .add_local_dir(os.path.join(_HERE, "intake"), "/root/intake", ignore=["__pycache__"])
    .add_local_dir(os.path.join(_HERE, "media"), "/root/media", ignore=["__pycache__"])
)


@app.cls(image=zimage_image, gpu="L40S", timeout=1800, scaledown_window=60)
class Painter:
    """Illustrations from Z-Image-Turbo. No secrets: prompts in, PNGs out."""

    @modal.enter()
    def load(self):
        import torch
        from diffusers import ZImagePipeline

        self.pipe = ZImagePipeline.from_pretrained("/models/zimage", torch_dtype=torch.bfloat16).to("cuda")

    @modal.method()
    def paint(self, prompts: list[str], width: int = 1536, height: int = 864, seed: int = 7) -> list[bytes]:
        import io

        import torch

        out = []
        for i, prompt in enumerate(prompts):
            gen = torch.Generator("cuda").manual_seed(seed + i)
            image = self.pipe(prompt=prompt, width=width, height=height, num_inference_steps=9,
                              guidance_scale=0.0, generator=gen).images[0]
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            out.append(buf.getvalue())
        return out


@app.cls(image=browser_image, cpu=2.0, memory=4096, timeout=900, scaledown_window=60)
class Browser:
    """Screenshots of source pages. Deliberately no secrets= and no volumes=."""

    @modal.method()
    def shoot(self, urls: list[str]) -> list[dict]:
        from media.screenshot import shoot

        return shoot(urls)


@app.function(image=render_image, cpu=2.0, memory=4096, timeout=600)
def render_thumb(thumb: dict, comp: str = "ShortThumb") -> bytes:
    """A Short's custom thumbnail (render/src/ShortThumb.tsx, 1080x1920 JPEG) from script/thumbs.py's pick.
    YouTube takes up to 2 MB; a JPEG of this flat, drawn picture is a few hundred KB."""
    import json
    import subprocess
    from pathlib import Path

    public = Path("/root/render/public")
    public.mkdir(exist_ok=True)
    (public / "brand_mark.png").write_bytes(Path("/root/brand/logo_mark.png").read_bytes())
    Path("/tmp/thumb.json").write_text(json.dumps(thumb), encoding="utf-8")
    subprocess.run(["npx", "remotion", "still", "src/index.ts", comp, "/tmp/thumb.jpg", "--props=/tmp/thumb.json",
                    "--image-format=jpeg", "--jpeg-quality=88", "--log=error"], cwd="/root/render", check=True, timeout=500)
    data = Path("/tmp/thumb.jpg").read_bytes()
    if len(data) > 2_000_000:
        raise RuntimeError(f"thumbnail is {len(data):,} bytes, over YouTube's 2 MB")
    return data


@app.function(image=render_image, cpu=16.0, memory=24576, timeout=3600, volumes={"/data": volume})
def render_episode(script: dict, wavs: dict, durations: dict, theme: dict, save_as: str = "",
                   assets: dict | None = None, thumbnail: dict | None = None, scale: float = 1.0,
                   aspect: str = "landscape", words: dict | None = None, preview: bool = False,
                   objects: dict | None = None, scenes: dict | None = None, music: dict | None = None) -> dict:
    """Timeline -> narration track -> Remotion render (+ thumbnail still). Saves to the Volume if save_as.
    music: {"slug", "volume"} of a track in the library (voice/music.py), laid under the voice."""
    import json
    import subprocess
    from pathlib import Path

    from video import props
    from voice import mix, timeline

    reel = bool(script.get("reel"))          # the continuous stage (video/stage.py) instead of separate scenes
    tl = timeline.build(script, durations, lead_in=timeline.REEL_LEAD_IN if reel else timeline.LEAD_IN,
                        gap=timeline.REEL_GAP if reel else timeline.SCENE_GAP,
                        outro=(timeline.SHORT_OUTRO if aspect == "portrait" else timeline.OUTRO) if reel else 0.0,
                        tail=(timeline.SHORT_TAIL if aspect == "portrait" else timeline.REEL_TAIL) if reel else timeline.TAIL)
    public = Path("/root/render/public")
    public.mkdir(exist_ok=True)
    for name in ("full", "mark"):                              # brand/ logo files (made from the owner's logo)
        (public / f"brand_{name}.png").write_bytes(Path(f"/root/brand/logo_{name}.png").read_bytes())
    for name, data in (assets or {}).items():
        (public / Path(name).name).write_bytes(data)          # our own generated or intake-cleaned files
    built = (props.build_reel(script, tl, theme, aspect=aspect, words=words, objects=objects, scenes=scenes) if reel
             else props.build(script, tl, theme))
    effects = None
    if reel:
        from voice import sfx
        outro_at = (tl["total_frames"] - tl["outro_frames"]) / tl["fps"] if tl["outro_frames"] else None   # no end card: no sting
        topic = " ".join(str(script.get(k, "")) for k in ("title", "topic", "description"))
        effects = sfx.track(sfx.cues(built["beats"], tl["fps"], outro_at=outro_at), tl["seconds"],
                            style=sfx.style_for(topic), quiet=sfx.first_words(tl))
    bed = Path("/data/music") / f"{music['slug']}.m4a" if music else None
    mix.narration_track(wavs, tl, public / "voice.wav", sfx=effects,
                        music=bed.read_bytes() if bed and bed.is_file() else None,
                        music_volume=(music or {}).get("volume"))
    if save_as:                                       # the narration alone too, so a moment you like can be reused as-is
        mix.narration_track(wavs, tl, Path("/tmp/voice_only.wav"))
    Path("/tmp/props.json").write_text(json.dumps(built), encoding="utf-8")
    subprocess.run(
        ["npx", "remotion", "render", "src/index.ts", "Reel" if reel else "Episode", "/tmp/out.mp4", "--props=/tmp/props.json",
         "--concurrency=16", "--crf=20", "--log=error", f"--scale={scale}"],
        cwd="/root/render", check=True, timeout=3300,
    )
    result = {"timeline": tl, "chapters": timeline.youtube_chapters(tl), "bytes": Path("/tmp/out.mp4").stat().st_size,
              "notes": built.get("notes", [])}
    if preview:                                       # a small copy for Telegram (bots can send up to 50 MB)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", "/tmp/out.mp4", "-vf", "scale=-2:960",
                        "-c:v", "libx264", "-crf", "30", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k",
                        "-movflags", "+faststart", "/tmp/preview.mp4"], check=True, timeout=600)
        result["preview"] = Path("/tmp/preview.mp4").read_bytes()
    if thumbnail:
        Path("/tmp/thumb.json").write_text(json.dumps({**thumbnail, "theme": theme}), encoding="utf-8")
        subprocess.run(["npx", "remotion", "still", "src/index.ts", "Thumbnail", "/tmp/thumb.png",
                        "--props=/tmp/thumb.json", "--log=error"], cwd="/root/render", check=True, timeout=600)
        result["thumbnail"] = Path("/tmp/thumb.png").read_bytes()
    if save_as:
        # Saved to the Volume rather than returned: a long render shouldn't
        # depend on the caller's connection staying up for 20 minutes.
        target = Path("/data/renders") / save_as
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path("/tmp/out.mp4").read_bytes())
        voice_only = target.with_suffix(".voice.wav")
        voice_only.write_bytes(Path("/tmp/voice_only.wav").read_bytes())
        if reel:                                      # what /fix needs to re-render any part frame-exact (video/redo.py)
            target.with_suffix(".inputs.json").write_text(json.dumps(
                {"script": script, "timeline": tl, "theme": theme, "words": words or {}, "aspect": aspect,
                 "objects": objects or {}, "scenes": scenes or {}}), encoding="utf-8")
        volume.commit()
        result["path"] = f"renders/{save_as}"
        result["voice_path"] = f"renders/{Path(save_as).with_suffix('.voice.wav').as_posix()}"
    else:
        result["mp4"] = Path("/tmp/out.mp4").read_bytes()
    return result


def _fetch_render(result: dict, target: str) -> None:
    """A finished test render from the Volume to this PC: the video, and next to it its narration alone."""
    for key, path in (("path", target), ("voice_path", os.path.splitext(target)[0] + ".voice.wav")):
        if result.get(key):
            with open(path, "wb") as fh:
                for chunk in volume.read_file(result[key]):
                    fh.write(chunk)


FILM_APP = _n("omnitek-film")          # film_cloud.py, deployed next to this app
FILM_TEST_APP = _n("omnitek-film-test")   # the same, deployed from the worktree for tests (OMNITEK_FILM_APP), so a test never
                                      # changes the engine the daily Shorts use


def _make_film(key: str, script: dict, film_app: str = FILM_APP) -> dict:
    """The daily Short as a 3D film (owner, 2026-12-18: "this replaces the old 2D run ... everything exactly as our
    final video"), the same steps the published satellites Short went through, all on Modal:
      1. the narrator (Gemini's Mad Scientist, one take, paced) + its timing and captions (a light base render)
      2. Gemini's film plan: director + ready-made models (Sketchfab) + the modeller for the rest, OMNI included
      3. the Blender render (film_cloud.job, one L4)
      4. the compose: captions, voice, scene-made sound effects, the end
      5. the poster thumbnail: the film's hero and OMNI as cut-outs on the brand burst (never a video frame)
    The models' credits go into the script, so the YouTube description names them. A failure raises: the runner
    retries in an hour and tells the owner."""
    import json
    import time
    from pathlib import Path

    from episodes import runner
    from script import reel_writer
    from services import store
    from video import themes
    from video.three_d import plan as film

    reel = reel_writer.as_reel_script(script)
    # a written film (your own 3D script, or Gemini's from script/film_writer.py since 2026-12-18) is built as written;
    # only your own words skip Gemini's pronunciation fixes
    manual = bool(script.get("film_world")) and any(b.get("film") for b in script.get("beats", []))
    spoken = narrate(reel, voice="gemini", captions=True, fix_words=not script.get("custom"))
    base = render_episode.remote(reel, spoken["wavs"], spoken["durations"], themes.roll(),
                                 save_as=f"episodes/{key}/voice-base.mp4", scale=0.5, aspect="portrait",
                                 words=spoken.get("words"))
    volume.reload()
    ep = runner.episode(key)
    ep["render_base"] = base["path"]
    runner._save(ep)
    volume.commit()
    t0 = time.time()
    planned = _film_manual.remote(key, script) if manual else _film_plan.remote(key)
    plan, credits = planned["plan"], planned.get("credits") or []
    print(f"{key}: film plan in {time.time() - t0:.0f}s; notes: {'; '.join(planned.get('notes') or [])[:600]}")
    name = f"film-{key}"
    job = modal.Function.from_name(film_app, "job")
    report = job.remote(json.dumps(plan), name)
    if not report.get("ok"):
        raise RuntimeError(f"the 3D render failed: {json.dumps(report)[:600]}")
    if report.get("failed_beats"):
        print(f"{key}: {len(report['failed_beats'])} beat(s) failed in the build")
    out = f"episodes/{key}/video.mp4"
    _film_compose_saved.remote(key, f"renders/test/{name}.mp4", out)
    thumb, note = None, ""
    try:                                              # a missing thumbnail never holds the video back
        poster = film.poster({**plan, "mood": plan.get("mood")}, pose=(script.get("thumb") or {}).get("omni")
                             if isinstance(script.get("thumb"), dict) else None)
        if poster:
            for o in poster["objects"]:               # downloaded models are found again on the Volume
                o.update({k: v for k, v in next((x for x in plan["objects"] if x["id"] == o["id"]), {}).items()
                          if k in ("asset", "size")})
            modal.Function.from_name(film_app, "cutout_job").remote(json.dumps(poster), f"poster-{key}")
            volume.reload()
            box = json.loads((Path("/data/renders/test") / f"poster-{key}-subject.box.json").read_text() or "[]")
            tp = script.get("thumb")
            pick = dict(tp) if isinstance(tp, dict) else {"text": str(tp)} if tp else {}   # plain words, or a design
            props = {"text": pick.get("text") or script.get("title", "OMNITEK"), "highlight": pick.get("highlight", ""),
                     **film.poster_layout(box, look=poster.get("look"))}
            thumb_path = _film_thumb_job.remote(f"renders/test/poster-{key}-subject.png",
                                                f"renders/test/poster-{key}-mascot.png", props,
                                                f"episodes/{key}/poster.jpg")
            volume.reload()
            thumb = (Path("/data") / thumb_path).read_bytes()
    except Exception as exc:
        note = f"thumbnail failed ({type(exc).__name__}: {exc})"[:300]
        print(note)
    if credits:                                       # CC-BY: the description names each downloaded model
        store.write(f"episodes/{key}/script.json", {**script, "credits": credits})
    preview = _film_preview.remote(out)
    notes = [f"3D film: render ${report.get('cost_usd', 0):.3f}"] + ([note] if note else [])
    return {"path": out, "seconds": base["timeline"]["seconds"], "preview": preview, "voice": spoken.get("model"),
            "thumb": thumb, "note": "; ".join(notes)[:900], "music": None}


@app.function(image=render_image, cpu=4.0, timeout=900, volumes={"/data": volume})
def _film_preview(path: str) -> bytes:
    """A small copy of the finished film for Telegram (the bot sends up to 50 MB)."""
    import subprocess
    volume.reload()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", f"/data/{path}", "-vf", "scale=540:-2", "-c:v", "libx264",
                    "-crf", "28", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                    "/tmp/preview.mp4"], check=True, timeout=800)
    return open("/tmp/preview.mp4", "rb").read()


def _make_video(key: str, script: dict) -> dict:
    """An approved script -> narration (the settings' voice) -> full-resolution video on the Volume, plus a small
    preview for Telegram. Runs inside produce(); the voice and render happen in their own containers."""
    from services import settings, store
    from video import themes

    short = script.get("format") == "short"
    if short and settings.get("video_style") == "3d":   # the 3D film replaces the 2D reel (owner, 2026-12-18)
        return _make_film(key, script)
    if short:
        from script import reel_writer
        reel = reel_writer.as_reel_script(script)
    else:
        reel = script                                 # long videos: Phase 5 wires their media and thumbnail here
    spoken = narrate(reel, voice=settings.get("voice"), tone=settings.get("tone"), speed=settings.get("voice_speed"),
                     lock=settings.get("voice_lock"), captions=short)
    drawn, places, object_notes = _objects_for(reel) if short else ({}, {}, [])
    # No quiet icon fallbacks (owner, 2026-12-10: "using too much icons instead of making the objects ... same box
    # icon for duck and other things"): when the drawings failed because Gemini was busy, wait and try again in an
    # hour (the runner's retry) instead of shipping boxes. Only the last attempt may fall back, so a day isn't lost.
    # Never icons (owner, 2026-12-10: "Don't use icons ... Icons ugly"): any thing without a drawing stops the
    # video; it's retried in an hour (the runner) and the owner is told. A missing PLACE only waits while Gemini is
    # busy; on the last attempt a standard set (not an icon) may stand in.
    if short:
        from episodes import runner as _runner
        no_thing = [n for n in object_notes if "no usable drawing" in n and "used an icon" in n]
        busy_place = [n for n in object_notes if "no usable drawing" in n and "standard set" in n
                      and any(w in n for w in ("not reviewed", "no drawing came back", "GeminiBusy", "busy"))]
        last_try = (_runner.episode(key) or {}).get("attempts", 0) >= _runner.MAX_ATTEMPTS - 1
        if no_thing or (busy_place and not last_try):
            raise RuntimeError(f"couldn't draw {len(no_thing)} thing(s) and {len(busy_place)} place(s) (Gemini busy or "
                               "failing); no icons, so trying again in an hour. /redo to try now")
    track = None
    if short and settings.get("music") == "on":       # background music for the Short's mood (voice/music.py)
        from voice import music
        played = store.read("music/recent.json", default=[]) or []
        track = music.pick(store.read("music/library.json", default=[]) or [], script.get("music"), played)
        if track:
            store.write("music/recent.json", (played + [track["slug"]])[-12:])
    recent = store.read("themes/recent.json", default=[]) or []
    theme = themes.roll(recent)
    store.write("themes/recent.json", (recent + [{"name": theme["name"], "motif": theme["motif"]}])[-6:])
    out = render_episode.remote(reel, spoken["wavs"], spoken["durations"], theme, save_as=f"episodes/{key}/video.mp4",
                                aspect="portrait" if short else "landscape", words=spoken.get("words"), preview=True,
                                objects=drawn, scenes=places,
                                music={"slug": track["slug"], "volume": settings.get("music_volume") / 100} if track else None)
    checked = ""
    if short and settings.get("visual_check") == "on":   # look at it like a viewer; fix what's visibly wrong
        try:
            out, checked = _visual_check(key, script, out, drawn)
        except Exception as exc:
            checked = f"visual check skipped ({type(exc).__name__})"
        print(checked)
    thumb, note = None, ""
    if short:                                         # a missing thumbnail never holds the video back
        from script import thumbs
        from video import stage
        try:
            lead = stage.lead_character([{"say": b["say"], "do": b["do"]} for b in script["beats"]], seed=reel["title"])
            pick = dict(script.get("thumb") or thumbs.fallback(script["title"]))
            if drawn:                                # the thumbnail shows this video's own drawing, not an icon
                hero = next((objects_icon for objects_icon in _story_objects(reel) if objects_icon.split("|")[0][4:] in drawn), None)
                if hero:
                    pick["icon"] = hero
            thumb = render_thumb.remote({**pick, "lead": lead, "objects": drawn})
        except Exception as exc:
            note = f"thumbnail failed ({type(exc).__name__}: {exc}); YouTube will pick a frame"[:300]
    if object_notes or checked:
        note = "; ".join(([checked] if checked else []) + object_notes + ([note] if note else []))[:900]
    from voice import music as music_lib
    return {"path": out["path"], "seconds": out["timeline"]["seconds"], "preview": out.get("preview"),
            "voice": spoken.get("model"), "thumb": thumb, "note": note,
            "music": {"slug": track["slug"], "title": track["title"], "mood": track["mood"], "isrc": track.get("isrc", ""),
                      "credit": music_lib.credit(track)} if track else None}


def _camera_of(b: dict) -> dict:
    from video import stage
    return stage.camera_of(b)


def _story_objects(script: dict) -> list:
    """The drawn things a story puts on stage ("obj:<name>|<icon>"), in the order they first appear."""
    from video import stage
    states, _ = stage.compile_beats([{"say": s["narration"], "do": s.get("do", [])} for s in script["scenes"]], "portrait",
                                    seed=script.get("title", ""))
    out = []
    for st in states:
        for a in st["actors"].values():
            if a["icon"].startswith("obj:") and a["icon"] not in out:
                out.append(a["icon"])
    return out


def _objects_for(script: dict) -> tuple[dict, dict, list]:
    """Every object and place the story names, from the library or drawn now, checked by eye (video/objects.py):
    (objects, scenes, notes)."""
    from services import llm
    from video import objects

    notes: list = []
    beats = [{"do": s.get("do", [])} for s in script["scenes"]]
    out = {}
    for kind, concepts in (("object", objects.needed(beats)), ("scene", objects.needed_scenes(beats))):
        if not concepts:
            out[kind] = {}
            continue

        def sheet(items, wide=kind == "scene"):
            return render_thumb.remote({"objects": dict(items), "names": [n for n, _ in items], "wide": wide}, "ObjectSheet")
        out[kind] = objects.ensure(concepts, llm.tiered("draw"), llm.see_json, sheet,
                                   None, None, notes, kind=kind)   # drawn fresh for this video, not kept
        print(f"{kind}s: {len(out[kind])}/{len(concepts)} ready")
    volume.commit()
    if notes:
        print("  " + "; ".join(notes))
    return out["object"], out["scene"], notes


def _upload(key: str, script: dict, ep: dict) -> dict:
    """An approved video from the Volume to the OmniteK channel (Shorts metadata, privacy from the settings)."""
    from pathlib import Path

    from services import settings, youtube
    meta = youtube.short_metadata(script, music=ep.get("music"))
    video = (Path("/data") / ep["video"]).read_bytes()
    return youtube.upload(video, meta["title"], meta["description"], meta["tags"], privacy=settings.get("upload_privacy"))


def _set_thumb(video_id: str, path: str) -> None:
    """A published Short's custom thumbnail, from the Volume (runner.set_thumbnails calls this once YouTube has
    processed the Short: set earlier, it may silently not stick, as WaveCraft found)."""
    from pathlib import Path

    from services import youtube
    youtube.set_thumbnail(video_id, (Path("/data") / path).read_bytes())


def _wait(call):
    """Wait for a spawned call, riding out connection blips on this PC."""
    import time

    blips = 0
    while True:
        try:
            return call.get(timeout=60)
        except TimeoutError:
            continue
        except Exception as exc:
            # Only network trouble is retried. An error raised BY the remote function
            # (e.g. a missing module) comes back as itself and must stop the wait:
            # retrying it looped forever on 2026-12-01.
            kind = type(exc)
            network = (isinstance(exc, (ConnectionError, OSError)) or "Connection" in kind.__name__
                       or "Stream" in kind.__name__ or kind.__module__.split(".")[0] in ("grpclib", "aiohttp", "h2"))
            blips += 1
            if not network or blips > 30:
                raise
            print(f"  (still working; reconnecting after: {kind.__name__})")
            time.sleep(20)


@app.local_entrypoint()
def video_test(script_json: str = "data/test_scripts/what-is-speculative-decoding.json", scenes: int = 0,
               voice: str = "ryan", tone: str = "sarcastic", media: bool = True, full: bool = False):
    """
    Voice + media + render a saved test script into data/test_videos/ (scenes=N: only the first N).
    Renders at half resolution unless --full: tests check content, not pixels, and a
    half-size render costs about a quarter of the cloud time (the credit is a hard budget).
    """
    import copy
    import json
    import time

    from media import gather as media_gather
    from media import stock
    from video import themes

    with open(os.path.join(_HERE, script_json), encoding="utf-8") as fh:
        script = json.load(fh)["script"]
    if scenes:
        script["scenes"] = script["scenes"][:scenes]
    started = time.time()
    spoken = narrate(script, voice, tone)
    print(f"Voice: {len(spoken['wavs'])} scenes, {sum(spoken['durations'].values()):.0f}s of narration "
          f"({time.time() - started:.0f}s). Model files: {spoken['model']}")

    assets, thumb = {}, None
    if media:
        script = copy.deepcopy(script)
        painter, browser = Painter(), Browser()
        t0 = time.time()
        assets, notes, credits = media_gather.gather(
            script, paint=lambda ps: painter.paint.remote(ps), shoot=lambda us: browser.shoot.remote(us),
            fetch_media=lambda jobs: Intake().batch.remote(jobs), search=stock.search)
        from video import thumbnail
        topic_title = json.load(open(os.path.join(_HERE, script_json), encoding="utf-8"))["sheet"]["topic"]
        thumb_png = painter.paint.remote([media_gather._prompt(thumbnail.background_prompt(script))], 1280, 720)[0]
        assets["thumb_bg.png"] = thumb_png
        thumb = thumbnail.props(topic_title, "thumb_bg.png")
        print(f"Media: {len(assets)} files in {time.time() - t0:.0f}s; " + ("; ".join(notes)[:500] or "no problems"))

    theme = themes.roll()
    file_name = os.path.basename(script_json).replace(".json", f"-{theme['name']}.mp4")
    out = _wait(render_episode.spawn(script, spoken["wavs"], spoken["durations"], theme,
                                     save_as=f"test/{file_name}", assets=assets, thumbnail=thumb,
                                     scale=1.0 if full else 0.5))
    folder = os.path.join(_HERE, "data", "test_videos")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, file_name)
    with open(name, "wb") as fh:
        for chunk in volume.read_file(out["path"]):
            fh.write(chunk)
    if out.get("thumbnail"):
        with open(name.replace(".mp4", "-thumb.png"), "wb") as fh:
            fh.write(out["thumbnail"])
    print(f"Rendered {out['timeline']['seconds']:.0f}s video ({out['bytes'] / 1e6:.1f} MB, theme {theme['name']}/"
          f"{theme['font']}) in {time.time() - started:.0f}s total -> {name}")
    if out["chapters"]:
        print("Chapters:\n" + out["chapters"])


@app.local_entrypoint()
def reel_demo(voice: str = "british", tone: str = "deadpan", speed: int = 100, lock: str = "acted", full: bool = False):
    """The hand-written stage demo (video/demo_reel.py): voice + continuous render, half resolution unless --full."""
    import time

    from video import demo_reel, themes

    script = {"title": "Speculative decoding", "reel": True,
              "scenes": [{"id": f"B{i + 1}", "narration": b["say"], "note": b.get("note", ""), "do": b["do"], **_camera_of(b),
                          "beat": b.get("chapter", "")} for i, b in enumerate(demo_reel.BEATS)]}
    started = time.time()
    spoken = narrate(script, voice, tone, speed, lock)
    print(f"Voice: {spoken.get('model')}, {sum(spoken['durations'].values()):.0f}s of narration ({time.time() - started:.0f}s)")
    if spoken.get("match"):
        m = sorted(spoken["match"].values())
        print(f"Voice match to the locked voice (1 = identical): lowest {m[0]:.2f}, typical {m[len(m) // 2]:.2f}; "
              f"pitch fixed on {len(spoken.get('pitch_fixes') or {})} line(s) {spoken.get('pitch_fixes') or ''}")
    from voice import qwen
    rates = [qwen.syllables(s["narration"]) / max(0.1, spoken["durations"][s["id"]]) for s in script["scenes"]]
    print("Pace (syllables/s per line): " + " ".join(f"{r:.1f}" for r in rates)
          + f"  | slowest {min(rates):.1f}, typical {sorted(rates)[len(rates) // 2]:.1f}, fastest {max(rates):.1f}")
    theme = themes.roll()
    file_name = f"reel-demo-{theme['name']}-{time.strftime('%m%d-%H%M')}.mp4"   # unique: never overwrite one you liked
    out = _wait(render_episode.spawn(script, spoken["wavs"], spoken["durations"], theme,
                                     save_as=f"test/{file_name}", scale=1.0 if full else 0.5))
    folder = os.path.join(_HERE, "data", "test_videos")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, file_name)
    _fetch_render(out, name)
    print(f"Rendered {out['timeline']['seconds']:.0f}s reel in {time.time() - started:.0f}s -> {name} (+ .voice.wav)")
    if out.get("notes"):
        print("Stage notes: " + "; ".join(out["notes"]))


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def _resend_script(key: str) -> str:
    """After a hand fix to episodes/<key>/script.json: rebuild script.txt from it and send the script message and
    the full file to the owner on Telegram, as /script does."""
    import bot
    from episodes import runner
    from script import reel_writer
    from services import store
    volume.reload()
    ep = runner.episode(key)
    script = store.read(f"episodes/{key}/script.json")
    if not ep or not script:
        return f"no episode/script for {key}"
    readable = reel_writer.as_readable(script) if script.get("format") == "short" else None
    if readable:
        store.path(f"episodes/{key}/script.txt").write_text(readable, encoding="utf-8")
        volume.commit()
    bot.send_script(ep, script, readable)
    volume.commit()
    return f"sent {key}: last line: {script['beats'][-1]['say'] if script.get('beats') else '?'}"


@app.local_entrypoint()
def resend_script(key: str):
    """modal run modal_app.py::resend_script --key 2026-12-10"""
    print(_resend_script.remote(key))


@app.function(image=render_image, cpu=2.0, timeout=600, block_network=True)
def _probe_video(data: bytes) -> dict:
    """A video the owner sends (sealed: no network, no secrets): stream lengths, the last 12 s of audio as WAV and
    frames from the end, for checking an ending that feels cut off."""
    import json
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        src = f"{d}/in.mp4"
        open(src, "wb").write(data)
        info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration",
                                          "-of", "json", src], capture_output=True, text=True, timeout=60).stdout or "{}")
        total = float(info.get("format", {}).get("duration") or 0)
        start = max(0.0, total - 12)
        subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start}", "-i", src, "-ac", "1", "-ar", "16000", f"{d}/end.wav"],
                       timeout=120)
        frames = {}
        for back in (4.0, 2.0, 1.0, 0.3):
            t = max(0.0, total - back)
            subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", src, "-frames:v", "1", "-vf", "scale=360:-2",
                            f"{d}/f.png", "-y"], timeout=60)
            try:
                frames[f"{back}"] = open(f"{d}/f.png", "rb").read()
            except OSError:
                pass
        wav = open(f"{d}/end.wav", "rb").read() if os.path.exists(f"{d}/end.wav") else b""
    return {"info": info, "total": total, "end_start": start, "end_wav": wav, "frames": frames}


@app.local_entrypoint()
def probe_video(path: str):
    """What happens at the end of a video: stream lengths, the words in its last 12 s, frames near the end
    (saved beside the scratch folder as probe-*.png)."""
    import tempfile
    out = _probe_video.remote(open(path, "rb").read())
    print("streams:", out["info"])
    if out["end_wav"]:
        words = Narrator().hear.remote(out["end_wav"], 0.0, 12.0)
        print("last 12 s said:", " ".join(f"{w}@{s + out['end_start']:.1f}" for w, s, _ in words))
    folder = tempfile.gettempdir()
    for back, png in out["frames"].items():
        name = os.path.join(folder, f"probe-end-minus-{back}s.png")
        open(name, "wb").write(png)
        print("frame:", name)


@app.function(image=render_image, cpu=2.0, timeout=600)
def _render_typecheck() -> str:
    """TypeScript check of the renderer (render/src) where its packages live, before a change reaches a real render."""
    import subprocess
    out = subprocess.run("cd /root/render && npx tsc --noEmit -p tsconfig.json", shell=True, capture_output=True, text=True,
                         timeout=500)
    return f"exit {out.returncode}\n{out.stdout[-6000:]}{out.stderr[-2000:]}"


@app.local_entrypoint()
def render_typecheck():
    """modal run modal_app.py::render_typecheck: TypeScript errors in render/src (none = 'exit 0')."""
    print(_render_typecheck.remote())


@app.function(image=qwen_tts_image, cpu=1.0, timeout=600)
def _pitch_shift(wav: bytes, semitones: list) -> dict:
    """The same take with only its pitch moved (tempo kept), once per value (voice/qwen.py faster). No secrets."""
    from voice import qwen
    return {str(s): qwen.faster(wav, 1.0, float(s)) for s in semitones}


@app.local_entrypoint()
def pitch_variants(wav: str, shifts: str = "-1,-2,-3"):
    """Pitch-only variants of a local WAV (owner, 2026-12-09: "change just the pitch ... a little bit softer,
    everything else as it is") -> <wav>-pitch<N>.wav beside it."""
    with open(wav, "rb") as fh:
        data = fh.read()
    values = [float(s) for s in shifts.split(",") if s.strip()]
    for s, out in _pitch_shift.remote(data, values).items():
        name = wav.removesuffix(".wav") + f"-pitch{float(s):+g}.wav"
        with open(name, "wb") as fh:
            fh.write(out)
        print(f"-> {name}")


gemini_tts_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("google-genai>=2.25.0")                  # Google's own SDK: the TTS voices API is new (v1beta)
    .add_local_dir(os.path.join(_HERE, "voice"), "/root/voice", ignore=["__pycache__", "refs"])
)


@app.function(image=gemini_tts_image, volumes={"/data": volume}, timeout=1800,
              secrets=[modal.Secret.from_name(_n("ytauto"), required_keys=["GEMINI_API_KEY"]),
                       modal.Secret.from_name(f"{APP_NAME}-gemini-2")])
def _gemini_voice_lab(lines: list, folder: str, voices: list | None = None, designs: bool = True, most: int = 4,
                      search: str = "", modes: str = "dry", fallback_design: str = "", takes: int = 1) -> dict:
    """Free Gemini TTS voice test (voice/gemini_tts.py): the British male library voices listed, the `most` likeliest
    (or the given voice ids, or the voices whose name/description matches `search`) reading the whole script in ONE
    request each with a style per sentence (one clip per mode in `modes`: dry, feel), plus voices designed from
    cast-3's description (saved to the project, so they're fixed). When `search` finds nothing, a voice is designed
    from `fallback_design` instead (AI Studio's Voice Design presets aren't library voices). Every clip goes to the
    volume under /data/<folder>/ as soon as it's made, with report.txt. Gemini keys only, never printed."""
    import base64
    import time

    from google import genai

    from voice import gemini_tts as gt
    _gemini_only()
    keys = [k for k in (os.environ.get("GEMINI_API_KEY", "").strip(), os.environ.get("GEMINI_API_KEY_2", "").strip()) if k]
    clients = [genai.Client(api_key=k, http_options={"api_version": "v1beta"}) for k in keys]
    os.makedirs(f"/data/{folder}", exist_ok=True)
    report, saved = [], []

    def note(msg: str):
        report.append(msg)
        print(msg, flush=True)

    def err(exc) -> str:
        text = str(exc)
        for k in keys:
            text = text.replace(k, "***")
        return text[:400]

    def busy(exc) -> bool:
        t = str(exc).lower()
        return "429" in t or "resource_exhausted" in t or "quota" in t or "rate" in t

    def save(name: str, data: bytes):
        with open(f"/data/{folder}/{name}.wav", "wb") as fh:
            fh.write(data)
        saved.append(name)
        with open(f"/data/{folder}/report.txt", "w", encoding="utf-8") as fh:
            fh.write("\n".join(report) + "\n")
        volume.commit()

    def any_key(job):
        """job(client) on our key, then the second key when the first is out of free quota; one wait and retry."""
        last = None
        for round_ in range(2):
            for c in clients:
                try:
                    return job(c)
                except Exception as exc:
                    last = exc
                    if not busy(exc):
                        raise
            if round_ == 0:
                time.sleep(40)
        raise last

    def speak(client, voice_id: str, mode: str = "dry") -> bytes:
        cfg = {"speech_config": [{"voice": voice_id}]}
        try:
            out = client.interactions.create(model=gt.MODEL, input=[{"type": "user_input", "content": gt.items(lines, mode)}],
                                             response_format={"type": "audio"}, generation_config=cfg)
        except Exception as exc:
            if busy(exc):
                raise
            note(f"  (a style per sentence was refused: {err(exc)}; trying one style for the whole script)")
            whole = [{"type": "text", "text": " ".join(l["text"] for l in lines),
                      "annotations": [{"type": "speech_metadata", "style": gt.WHOLE_STYLE}]}]
            out = client.interactions.create(model=gt.MODEL, input=[{"type": "user_input", "content": whole}],
                                             response_format={"type": "audio"}, generation_config=cfg)
        return base64.b64decode(out.output_audio.data)

    def plain(x) -> str:
        if isinstance(x, (list, tuple)):
            return ", ".join(plain(i) for i in x)
        return "" if x is None else str(getattr(x, "value", x))

    def library(**filters) -> list[dict]:
        out = []
        try:
            resp = clients[0].voices.list(page_size=1000, **filters)
            for v in resp.voices or []:
                out.append({k: plain(getattr(v, k, None)) for k in ("id", "display_name", "language_code", "accent", "gender",
                                                                    "pitch", "persona", "contexts", "description")})
        except Exception as exc:
            note(f"Listing the voice library ({filters}) failed: {err(exc)}")
        return out

    def designed(c, name: str, desc: str, gender: str | None = "male", language: str | None = "en-GB"):
        """A voice designed from a description and saved to the project: (id, preview WAV)."""
        voice = {"model": gt.MODEL, "type": "prompted", "display_name": f"OmniteK {name}", "prompted": {"input": desc}}
        voice.update({k: v for k, v in (("gender", gender), ("language_code", language)) if v})
        made = c.voices.create(store=True, voice=voice)
        sample = getattr(made, "sample_audio", None)
        return made.id, (base64.b64decode(sample.data) if sample and sample.data else b"")

    mode_list = [m for m in modes.split(",") if m in gt.MODES] or ["dry"]
    chosen = []
    if voices:
        chosen = [{"id": i, "display_name": i} for i in voices]
    elif search:
        found = library(search=search)
        note(f"Library voices matching '{search}': {len(found)}")
        for v in found:
            note(f"  {v['display_name']} [{v['id']}] {v['language_code']} {v['accent']} {v['gender']} | {v['description']}")
        chosen = found[:most]
        if not chosen and fallback_design:
            note(f"Not a library voice (AI Studio's Voice Design presets aren't), so designing one from: {fallback_design}")
            try:
                voice_id, preview = any_key(lambda c: designed(c, gt.slug(search), fallback_design, None, None))
            except Exception as exc:
                if busy(exc):
                    raise
                note(f"  (needed a gender and language: {err(exc)})")
                voice_id, preview = any_key(lambda c: designed(c, gt.slug(search), fallback_design))
            note(f"  saved as {voice_id}")
            if preview:
                save(f"D0-{gt.slug(search)}-preview", preview)
            chosen = [{"id": voice_id, "display_name": search, "description": f"designed: {fallback_design}"}]
    else:
        listed = library(language_code=["en-GB"], gender=["male"])
        note(f"British male voices in Gemini's library: {len(listed)}")
        for v in sorted(listed, key=lambda v: -gt.score(v)):
            note(f"  {v['display_name']} [{v['id']}] {v['accent']} {v['pitch']} | {v['persona']} | {v['description']}")
        chosen = gt.pick(listed, most)
    note(f"Reading the script with: {', '.join(v['display_name'] for v in chosen) or 'none'} (styles: {', '.join(mode_list)})")
    for n, v in enumerate(chosen, 1):
        for mode, take in [(m, t) for m in mode_list for t in range(1, max(1, takes) + 1)]:
            tag = (f"L{n}-{gt.slug(v['display_name'])}" + (f"-{mode}" if len(mode_list) > 1 or mode == "none" else "")
                   + (f"-take{take}" if takes > 1 else ""))
            try:
                data = any_key(lambda c: speak(c, v["id"], mode))
                note(f"{tag} [{v['id']}]: {v.get('description', '')}")
                save(tag, data)
            except Exception as exc:
                note(f"{tag} failed: {err(exc)}")
    if designs:
        for n, (name, desc) in enumerate(gt.DESIGNS, 1):
            def design(c, name=name, desc=desc):
                voice_id, preview = designed(c, name, desc)
                return voice_id, preview, speak(c, voice_id)
            try:
                voice_id, preview, data = any_key(design)
                note(f"D{n} designed '{name}' saved as {voice_id}: {desc}")
                if preview:
                    save(f"D{n}-{name}-preview", preview)
                save(f"D{n}-{name}", data)
            except Exception as exc:
                note(f"D{n} designing '{name}' failed: {err(exc)}")
    with open(f"/data/{folder}/report.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(report) + "\n")
    volume.commit()
    return {"names": saved, "report": report}


@app.function(image=gemini_tts_image, timeout=900,
              secrets=[modal.Secret.from_name(_n("ytauto"), required_keys=["GEMINI_API_KEY"]),
                       modal.Secret.from_name(f"{APP_NAME}-gemini-2")])
def _gemini_speak(lines: list, voice_id: str = "", mode: str = "") -> bytes:
    """The whole script read by the channel's Gemini narrator in ONE request (voice/gemini_tts.py NARRATOR_VOICE,
    no direction): WAV bytes. The saved voice lives in key 1's project; a busy key waits once and tries again."""
    import base64
    import time

    from google import genai

    from voice import gemini_tts as gt
    _gemini_only()
    # A hung request sat until the 900 s function limit twice (2026-12-09), even with the client's own timeout set:
    # the library's quiet retries are switched off and every call runs against a hard deadline of our own.
    import threading

    key = os.environ["GEMINI_API_KEY"].strip()
    client = genai.Client(api_key=key, http_options={"api_version": "v1beta", "timeout": 170_000,
                                                     "retry_options": {"attempts": 1}})

    def one_call() -> bytes:
        box: dict = {}

        def run():
            try:
                out = client.interactions.create(
                    model=gt.MODEL, input=[{"type": "user_input", "content": gt.items(lines, mode or gt.NARRATOR_MODE)}],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": voice_id or gt.NARRATOR_VOICE}]})
                box["data"] = base64.b64decode(out.output_audio.data)
            except Exception as exc:                     # noqa: BLE001 - reported below without the key
                box["error"] = exc
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(180)
        if worker.is_alive():
            raise TimeoutError("no answer from Gemini in 3 minutes")
        if "error" in box:
            raise box["error"]
        return box["data"]

    last = None
    for attempt in range(3):
        try:
            data = one_call()
            if len(data) > 48000:                       # at least a second of audio
                return data
            last = RuntimeError("Gemini returned almost no audio")
        except Exception as exc:
            last = RuntimeError(f"{type(exc).__name__}: {str(exc).replace(key, '***')[:300]}")
        print(f"Gemini voice attempt {attempt + 1} failed: {last}", flush=True)
        if attempt < 2:
            time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Gemini voice failed 3 times: {last}")


@app.local_entrypoint()
def narrator_test(script_json: str = "data/test_scripts/voice-on-device-ai.json"):
    """The daily narration path for a saved script (Gemini take -> cut into lines, captions timed), voice only:
    -> data/test_voices/narrator-<time>/ (each line + the lines joined)."""
    import io
    import json
    import time
    import wave

    with open(os.path.join(_HERE, script_json), encoding="utf-8") as fh:
        lines = json.load(fh)["lines"]
    script = {"title": "narrator test", "scenes": [{"id": l["id"], "narration": l["text"], "note": l.get("note", ""),
                                                    "joke": l.get("joke", False)} for l in lines]}
    out = narrate(script, voice="gemini", captions=True)
    folder = os.path.join(_HERE, "data", "test_voices", f"narrator-{time.strftime('%m%d-%H%M')}")
    os.makedirs(folder, exist_ok=True)
    frames, rate, width = [], 24000, 2
    for l in lines:
        data = out["wavs"][l["id"]]
        with open(os.path.join(folder, f"{l['id']}.wav"), "wb") as fh:
            fh.write(data)
        with wave.open(io.BytesIO(data)) as w:
            rate, width = w.getframerate(), w.getsampwidth()
            frames += [w.readframes(w.getnframes()), b"\0" * int(rate * 0.25) * width]
    with wave.open(os.path.join(folder, "all-lines.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"".join(frames))
    print(f"{out['model']}\n" + "\n".join(f"{l['id']}: {out['durations'][l['id']]:.2f}s | "
                                           f"{' '.join(w[0] for w in (out.get('words') or {}).get(l['id'], []))}" for l in lines)
          + f"\n-> {folder}")


@app.local_entrypoint()
def gemini_voices(script_json: str = "data/test_scripts/voice-on-device-ai.json", voices: str = "", designs: bool = True,
                  most: int = 4, search: str = "", modes: str = "dry", fallback_design: str = "", takes: int = 1):
    """FREE Gemini TTS voice test (no GPU, no render): the script read whole by the likeliest British male library
    voices (--voices id1,id2 to choose, or --search "The Mad Scientist" with --fallback-design "<its description>"
    for an AI Studio Voice Design preset) and by voices designed from cast-3's description (--no-designs to skip)
    -> data/test_voices/gemini-<time>/ (+ report.txt). --modes dry,feel: also a take with the feelings only, so a
    character voice keeps its own personality; "none" = no direction at all (the voice as its preview). --takes N:
    N readings each. Clips are saved on the volume first."""
    import json
    import time

    from voice import pronounce
    with open(os.path.join(_HERE, script_json), encoding="utf-8") as fh:
        lines = json.load(fh)["lines"]
    for line in pronounce.fix_lines(lines, None):
        if "speak" in line:
            line["text"] = line.pop("speak")
    folder = f"test_voices/gemini-{time.strftime('%m%d-%H%M')}"
    print(f"Saving to the volume: {folder}", flush=True)
    out = _wait(_gemini_voice_lab.spawn(lines, folder, [v for v in voices.split(",") if v.strip()] or None, designs, most,
                                        search, modes, fallback_design, takes))
    local = os.path.join(_HERE, "data", *folder.split("/"))
    os.makedirs(local, exist_ok=True)
    for name in out["names"]:
        with open(os.path.join(local, f"{name}.wav"), "wb") as fh:
            for chunk in volume.read_file(f"{folder}/{name}.wav"):
                fh.write(chunk)
    with open(os.path.join(local, "report.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out["report"]) + "\n")
    print("\n".join(out["report"][-12:]) + f"\n-> {local}")


@app.function(image=app_image, volumes={"/data": volume}, timeout=2400)
def _voice_lab_run(lines: list, folder: str, current: bool = False) -> dict:
    """Narrator.voice_lab (+ the daily run's way with current) in the cloud, every clip saved to the volume under
    /data/<folder>/ before anything comes back, so a dropped connection on the PC loses nothing. No secrets."""
    import io
    import wave

    lab = Narrator().voice_lab.spawn(lines)
    now = Narrator().speak.spawn(lines, "british", "deadpan", 1.0, "acted", False) if current else None
    results = lab.get()
    if now is not None:
        spoken = now.get()
        frames, rate, width = [], 24000, 2
        for line in lines:                                # the lines as the video had them, 0.3 s apart
            with wave.open(io.BytesIO(spoken["wavs"][line["id"]])) as w:
                rate, width = w.getframerate(), w.getsampwidth()
                frames += [w.readframes(w.getnframes()), b"\0" * int(rate * 0.3) * width]
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(width)
            w.setframerate(rate)
            w.writeframes(b"".join(frames[:-1]))
        acted = spoken.get("match") or {}
        results["N-now-daily-run"] = {"wav": buf.getvalue(), "seconds": round(sum(spoken["durations"].values()), 1),
                                      "match": min(acted.values()) if acted else None, "heard": None,
                                      "how": f"{spoken.get('model')}; acted lines' match {acted}"}
    os.makedirs(f"/data/{folder}", exist_ok=True)
    report = []
    for name, r in sorted(results.items()):
        with open(f"/data/{folder}/{name}.wav", "wb") as fh:
            fh.write(r["wav"])
        report.append(f"{name}: {r['seconds']:.1f}s, match {r['match']}, heard {r['heard']} | {r['how']}")
    with open(f"/data/{folder}/report.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(report) + "\n")
    volume.commit()
    return {"names": sorted(results), "report": report}


@app.local_entrypoint()
def voice_lab(script_json: str = "data/test_scripts/voice-on-device-ai.json", current: bool = False):
    """Voice only, no Gemini, no render: one script read several ways in the locked voice (Narrator.voice_lab), plus
    (--current) how the daily run voices it now -> data/test_voices/lab-<time>/. Every way reads the whole script in
    ONE take, so the voice can't switch mid-way (owner, 2026-12-09: "remove whatever is needed to make the entire
    script voice stay consistent ... just for this test"). Clips are saved on the volume first (test_voices/lab-<time>/:
    `modal volume get omnitek-data test_voices/lab-<time>` if the PC's connection drops)."""
    import json
    import time

    from voice import pronounce
    with open(os.path.join(_HERE, script_json), encoding="utf-8") as fh:
        lines = json.load(fh)["lines"]
    for line in pronounce.fix_lines(lines, None):        # grammar rules only: no Gemini
        if "speak" in line:
            line["text"] = line.pop("speak")
    started, folder = time.time(), f"test_voices/lab-{time.strftime('%m%d-%H%M')}"
    print(f"Saving to the volume: {folder}", flush=True)
    out = _wait(_voice_lab_run.spawn(lines, folder, current))
    local = os.path.join(_HERE, "data", *folder.split("/"))
    os.makedirs(local, exist_ok=True)
    for name in out["names"]:
        with open(os.path.join(local, f"{name}.wav"), "wb") as fh:
            for chunk in volume.read_file(f"{folder}/{name}.wav"):
                fh.write(chunk)
    print("\n".join(out["report"]) + f"\n-> {local}\nDone in {time.time() - started:.0f}s")


@app.local_entrypoint()
def voice_test(style: str = "normal"):
    """Qwen3-TTS bake-off: the demo's opening lines in four voices -> data/test_voices/ (--style sarcastic)."""
    out = Narrator().bakeoff.remote(style)
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    for name, data in out["wavs"].items():
        with open(os.path.join(folder, f"{style}-{name}.wav"), "wb") as fh:
            fh.write(data)
    print(f"Saved {len(out['wavs'])} files to {folder}; seconds per model: {out['timing']}")


@app.local_entrypoint()
def voice_ref(voice: str = "ryan", takes: int = 3, pick: int = 0, style: str = "smug", choose: bool = False):
    """Lock a voice to one reference clip (voice/refs/<voice>.wav), so every line sounds like the same person.
    Makes `takes` readings of the --style line (voice/qwen.py REF_STYLES) -> data/test_voices/ref-<voice>[-style]-N.wav
    and locks the most typical one; --choose only makes them (you pick by ear), --pick N locks take N (no cloud call)."""
    import io
    import shutil
    import wave

    from voice import qwen
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    qwen.REF_DIR.mkdir(exist_ok=True)
    tag = f"{voice}" if style == "smug" else f"{voice}-{style}"
    if not pick:
        clips = Narrator().references.remote(voice, takes, style)
        seconds = []
        for i, data in enumerate(clips, 1):
            with open(os.path.join(folder, f"ref-{tag}-{i}.wav"), "wb") as fh:
                fh.write(data)
            with wave.open(io.BytesIO(data)) as w:
                seconds.append(w.getnframes() / w.getframerate())
        print(f"Takes saved to {folder} as ref-{tag}-N.wav (seconds: {', '.join(f'{s:.1f}' for s in seconds)})")
        if choose:
            print(f"Listen and lock one with: modal run modal_app.py::voice_ref --style {style} --pick N")
            return
        pick = qwen.pick_take(seconds) + 1
    shutil.copyfile(os.path.join(folder, f"ref-{tag}-{pick}.wav"), qwen.REF_DIR / f"{voice}.wav")
    (qwen.REF_DIR / f"{voice}.txt").write_text(qwen.REF_STYLES.get(style, qwen.REF_LINE)[0], encoding="utf-8")
    print(f"Locked '{voice}' to take {pick} -> {qwen.REF_DIR / (voice + '.wav')}")


@app.local_entrypoint()
def voice_moods(voice: str = "british", takes: int = 4):
    """Make the voice's mood library (voice/qwen.py MOODS): candidates -> data/test_voices/mood-<voice>-<mood>-N.wav,
    and for each mood the take that sounds most like the locked voice is kept in voice/refs/<voice>-moods/
    (only if it passes MOOD_MIN_MATCH)."""
    from voice import qwen
    cands = Narrator().mood_candidates.remote(voice, takes)
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    keep = qwen.mood_dir(voice)
    keep.mkdir(parents=True, exist_ok=True)
    for mood, takes_ in cands.items():
        for n, (data, score) in enumerate(takes_, 1):
            with open(os.path.join(folder, f"mood-{voice}-{mood}-{n}.wav"), "wb") as fh:
                fh.write(data)
        best = max(range(len(takes_)), key=lambda i: takes_[i][1])
        data, score = takes_[best]
        scores = ", ".join(f"{s:.3f}" for _, s in takes_)
        if score >= qwen.MOOD_MIN_MATCH:
            (keep / f"{mood}.wav").write_bytes(data)
            (keep / f"{mood}.txt").write_text(qwen.MOODS[mood][0], encoding="utf-8")
            print(f"{mood}: kept take {best + 1} (match {score:.3f}; all takes {scores})")
        else:
            print(f"{mood}: none close enough to the locked voice (best {score:.3f} < {qwen.MOOD_MIN_MATCH}; {scores})")


@app.local_entrypoint()
def voice_mood_test(voice: str = "british", text: str = "If a guess is wrong, it gets dumped in the bin. Throw that crap out."):
    """Diagnosis: the same line calm and in every mood (fingerprint swapped / not) -> data/test_voices/moodtest-*.wav."""
    out = Narrator().mood_test.remote(voice, text)
    folder = os.path.join(_HERE, "data", "test_voices")
    for name, (data, spread) in out.items():
        with open(os.path.join(folder, f"moodtest-{name}.wav"), "wb") as fh:
            fh.write(data)
        print(f"{name:24} pitch spread {spread:.2f} semitones")


@app.local_entrypoint()
def voice_cast(cast: str = "first", picked: str = ""):
    """Casting round: the same line in several new voices -> data/test_voices/<cast>-N-<name>.wav (pick by ear).
    --cast british = variations around the picked British voice; --picked <wav> adds that voice cloned on another line."""
    from voice import qwen
    clone_of = None
    if picked:
        with open(os.path.join(_HERE, picked), "rb") as fh:
            clone_of = fh.read()
    clips = Narrator().casting.remote(cast, clone_of)
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    descriptions = dict(qwen.CAST_SETS[cast])
    prefix = "cast" if cast == "first" else f"cast-{cast}"
    for n, (name, data) in enumerate(clips.items(), 1):
        with open(os.path.join(folder, f"{prefix}-{n}-{name}.wav"), "wb") as fh:
            fh.write(data)
        print(f"{n}. {name}: {descriptions.get(name, 'the picked voice, locked (cloned) reading a joke line' if name == 'picked-locked' else 'the built-in Aiden voice, calm direction')}")


@app.local_entrypoint()
def accent_test(lines: int = 7):
    """Indian English accent test: the demo's opening lines in three accent strengths -> data/test_voices/accent-*.wav."""
    from video import demo_reel
    picked = [[b["say"], b.get("note", "")] for b in demo_reel.BEATS[:lines]]
    out = Narrator().accents.remote(picked)
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    for name, data in out.items():
        with open(os.path.join(folder, f"accent-{name}.wav"), "wb") as fh:
            fh.write(data)
    print(f"Saved {len(out)} accent samples to {folder}")


@app.local_entrypoint()
def peek(url: str, chars: int = 1500):
    """Read any public URL as text through the intake (for checking APIs and pages)."""
    res = Intake().batch.remote([{"url": url, "kind": "text"}])[0]
    print(res["text"][:chars] if res["ok"] else f"refused: {res['reason']}")


@app.local_entrypoint()
def shot_test(url: str = "https://arxiv.org/abs/2211.17192"):
    """Screenshot one page through the no-secrets browser; saved to data/test_videos/shot.png."""
    res = Browser().shoot.remote([url])[0]
    if not res["ok"]:
        print(f"refused/failed: {res['reason']}")
        return
    folder = os.path.join(_HERE, "data", "test_videos")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "shot.png"), "wb") as fh:
        fh.write(res["data"])
    print(f"Screenshot: {len(res['data']) / 1e3:.0f} KB -> data/test_videos/shot.png")



@app.local_entrypoint()
def thumb_test():
    """Sample Short thumbnails (render/src/ShortThumb.tsx) -> data/test_videos/thumb-*.jpg, to check the template."""
    from script import thumbs

    samples = [thumbs.clean({"text": "Encryption is doomed?", "highlight": "encryption", "icon": "lock",
                             "mood": "worried"}, "encryption"),
               thumbs.clean({"text": "Amazon's free AI", "highlight": "AI", "icon": "brain", "mood": "shocked"}, "ai"),
               thumbs.clean({"text": "GPUs cost HOW much?", "highlight": "GPUs", "icon": "cpu", "mood": "angry"}, "gpu")]
    folder = os.path.join(_HERE, "data", "test_videos")
    os.makedirs(folder, exist_ok=True)
    from video import cast
    samples[0]["lead"] = {"role": "human", "icon": "user", "costume": cast.look_for("human", {"outfit": "hoodie", "face": "mask",
                                                                                          "hat": "none"}, "t", "hacker")}
    samples[1]["lead"] = {"role": "animal", "icon": "brain", "costume": cast.look_for("animal", {"species": "fox"}, "t", "fox")}
    samples[2]["lead"] = None                       # no characters in the story: the icon comes alive
    drawn = {"test-satellite": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect x="70" y="70" width="60" '
                               'height="60" rx="8" fill="#ffbe3d" stroke="#1b2a4a" stroke-width="5"/><rect x="10" y="85" width="55" '
                               'height="30" fill="#4a8cff" stroke="#1b2a4a" stroke-width="4"/><rect x="135" y="85" width="55" '
                               'height="30" fill="#4a8cff" stroke="#1b2a4a" stroke-width="4"/><circle cx="100" cy="100" r="12" '
                               'fill="#1b2a4a"/></svg>'}
    for lead in (None, samples[0]["lead"]):         # the video's own drawing on the thumbnail, alive or beside the lead
        samples.append({**thumbs.clean({"text": "Satellites that breathe air", "highlight": "air", "icon": "satellite",
                                        "mood": "shocked"}, "air"), "icon": "obj:test-satellite|satellite",
                        "objects": drawn, "lead": lead})
    for i, data in enumerate(render_thumb.map(samples), 1):
        path = os.path.join(folder, f"thumb-{i}.jpg")
        with open(path, "wb") as fh:
            fh.write(data)
        print(f"{path} ({len(data):,} bytes)")


@app.function(image=app_image, secrets=secrets, timeout=120)
def _gemini_check(models: list) -> list:
    """Which Gemini calls the key allows right now: plain text, and Google Search grounding (status + message only)."""
    import requests

    key = os.environ.get("GEMINI_API_KEY", "")
    out = []
    for model in models:
        for grounded in (False, True):
            body = {"contents": [{"parts": [{"text": "Say OK."}]}]}
            if grounded:
                continue
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, json=body, timeout=60)
            except requests.RequestException as exc:
                out.append(f"{model}: {type(exc).__name__}")
                continue
            msg = ""
            if not r.ok:
                err = r.json().get("error", {}) if r.text else {}
                facts = []
                for d in err.get("details", []):
                    for v in d.get("violations", []):
                        facts.append(f"metric={v.get('quotaMetric')} id={v.get('quotaId')} limit={v.get('quotaValue')}")
                    if d.get("retryDelay"):
                        facts.append(f"retry in {d['retryDelay']}")
                msg = "; ".join(facts) or err.get("message", "")[:300]
            out.append(f"{model} grounded={grounded}: {r.status_code} {msg}")
    return out


@app.local_entrypoint()
def gemini_check(models: str = "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.1-flash-lite,gemini-3.8-flash-lite,gemini-3.6-flash-lite"):
    for line in _gemini_check.remote(models.split(",")):
        print(line)


@app.function(image=app_image, secrets=secrets, timeout=900)
def _research_check(title: str) -> dict:
    """The research step alone for one topic title (real searches, through the intake): what it would read."""
    from research import gather
    from services import llm

    sources, notes = gather.gather({"title": title, "sources": []}, _fetch_texts, chat_json=llm.tiered("light"))
    return {"sources": [(s["origin"], s["url"], len(s["text"])) for s in sources], "notes": notes}


@app.local_entrypoint()
def research_check(title: str):
    out = _research_check.remote(title)
    for origin, url, chars in out["sources"]:
        print(f"  [{origin}] {url} ({chars:,} chars)")
    print("Notes:\n  " + "\n  ".join(out["notes"]))


@app.local_entrypoint()
def cast_test(seed: str = "gallery", sheets: int = 2, cover: bool = False):
    """Sheets of random cast members (video/cast.py looks, render/src/reel/Cast.tsx drawings) ->
    data/test_videos/cast-*.jpg, to check the drawings."""
    import random

    from video import cast

    moods = ["calm", "happy", "worried", "shocked", "angry", "smug", "excited", "confused", "tired", "strained", "proud"]
    poses = ["talk", "point", "wave", "think", "celebrate", "shrug", "facepalm", "flex"]
    icons = ["lock", "cpu", "server", "coins", "smartphone", "database", "cloud", "key", "shield", "battery"]
    rng = random.Random(seed)
    jobs = []
    for sheet in range(sheets):
        members = []
        for i, role in enumerate(["human"] * 5 + ["robot"] * 3 + ["animal"] * 3 + ["creature"]):
            look = cast.random_look(role, f"{seed}-{sheet}", str(i))
            members.append({"role": role, "costume": look, "icon": rng.choice(icons), "mood": rng.choice(moods),
                            "pose": rng.choice(poses), "prop": rng.choice([None, None, "coffee", "pen", "megaphone"]),
                            "caption": " ".join(str(v) for k, v in look.items() if isinstance(v, str) and v != "none")})
        jobs.append({"members": members, "cols": 6, "cell": 420})
    if cover:                                       # every part of every role at least once
        L = cast.LOOKS
        people = [{"role": "human", "costume": {"outfit": o, "hat": L["human"]["hat"][i % 11], "face": L["human"]["face"][i % 8],
                                                "hair": L["human"]["hair"][i % 10], "build": L["human"]["build"][i % 4],
                                                "skin": i % 6, "hair_color": i % 8, "pants": i % 6, "dark": i % 4}}
                  for i, o in enumerate(L["human"]["outfit"])]
        bots = [{"role": "robot", "costume": {"head": h, "body": L["robot"]["body"][i % 4], "legs": L["robot"]["legs"][i % 4],
                                              "antenna": L["robot"]["antenna"][i % 5]}} for i, h in enumerate(L["robot"]["head"])]
        beasts = [{"role": "animal", "costume": {"species": sp, "coat": i % 4}} for i, sp in enumerate(L["animal"]["species"])]
        things = [{"role": "creature", "costume": {"limbs": lm, "eyes": L["creature"]["eyes"][i % 2]}, "icon": icons[i]}
                  for i, lm in enumerate(L["creature"]["limbs"])]
        everyone = people + bots + beasts + things
        for i, m in enumerate(everyone):
            m.update(mood=moods[i % len(moods)], pose=poses[i % len(poses)],
                     caption=" ".join(str(v) for v in m["costume"].values() if isinstance(v, str) and v != "none"))
        jobs = [{"members": everyone[i:i + 12], "cols": 6, "cell": 420} for i in range(0, len(everyone), 12)]
    folder = os.path.join(_HERE, "data", "test_videos")
    os.makedirs(folder, exist_ok=True)
    for i, data in enumerate(render_thumb.starmap([(j, "CastGallery") for j in jobs]), 1):
        path = os.path.join(folder, f"cast-{i}.jpg")
        with open(path, "wb") as fh:
            fh.write(data)
        print(path)


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def _thumb_now(key: str) -> list:
    """Set a published Short's custom thumbnail now, without waiting for the half-hourly check."""
    from episodes import runner
    from services import telegram

    volume.reload()
    runner.retry_thumbnail(key)
    lines = runner.set_thumbnails(_set_thumb)
    volume.commit()
    if lines:
        telegram.tell_owner("\n".join(lines))
    return lines


@app.local_entrypoint()
def thumb_now(key: str):
    print(_thumb_now.remote(key) or "nothing to set (see the episode's thumb_state)")


@app.function(image=app_image, secrets=secrets, timeout=120)
def _video_status(video_id: str) -> dict:
    """What YouTube says about one of our videos (status and processing only)."""
    import requests

    from services import youtube
    token = youtube.access_token()
    r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                     params={"part": "status,processingDetails,snippet", "id": video_id},
                     headers={"Authorization": f"Bearer {token}"})
    items = r.json().get("items", [])
    if not items:
        return {"http": r.status_code, "found": False}
    v = items[0]
    return {"found": True, "status": v.get("status"), "processing": v.get("processingDetails"),
            "channel": v["snippet"].get("channelTitle"), "title": v["snippet"].get("title")}


@app.local_entrypoint()
def video_status(video_id: str):
    import json
    print(json.dumps(_video_status.remote(video_id), indent=1))


@app.function(image=app_image, secrets=secrets, timeout=120)
def _my_uploads() -> dict:
    """The logged-in channel and its latest uploads (titles, ids, privacy)."""
    import requests

    from services import youtube
    h = {"Authorization": f"Bearer {youtube.access_token()}"}
    ch = requests.get("https://www.googleapis.com/youtube/v3/channels", headers=h, timeout=30,
                      params={"part": "snippet,contentDetails,status", "mine": "true"}).json().get("items", [])
    if not ch:
        return {"channel": None}
    uploads = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", headers=h, timeout=30,
                         params={"part": "snippet,status", "playlistId": uploads, "maxResults": 10}).json().get("items", [])
    return {"channel": ch[0]["snippet"]["title"], "long_uploads": ch[0].get("status", {}).get("longUploadsStatus"),
            "uploads": [(i["snippet"]["resourceId"]["videoId"], i["snippet"]["title"], i.get("status", {}).get("privacyStatus"))
                        for i in items]}


@app.local_entrypoint()
def my_uploads():
    import json
    print(json.dumps(_my_uploads.remote(), indent=1))


@app.local_entrypoint()
def pronounce_test(lock: str = "clone"):
    """The narrator reading sentences with every risky word, through voice/pronounce.py ->
    data/test_voices/pronounce-NN.wav (with the sentence it was given), to hear that each one is said as meant."""
    sentences = ["You have to read the fine print.", "Nobody has read it, ever.", "Who will lead the team?",
                 "The pipes were made of lead.", "This is where you live.", "It's a live stream.",
                 "Wind the cable around it.", "A single tear rolled down.", "Close the app right now.",
                 "It was a close call.", "Wait a minute.", "Every minute detail matters.", "Does it work?",
                 "Resume the download.", "The chart has two axes.", "Polish the code.", "It wound the cable tight.",
                 "The wound will heal."]
    script = {"title": "pronounce test", "scenes": [{"id": f"P{i:02d}", "narration": t, "note": "calm"}
                                                    for i, t in enumerate(sentences, 1)]}
    from voice import pronounce
    shown = {l["id"]: l.get("speak", l["text"]) for l in pronounce.fix_lines(
        [{"id": s["id"], "text": s["narration"]} for s in script["scenes"]], None)}
    out = _wait(_pronounce_voice.spawn(script, lock))   # rides out connection drops on this PC
    folder = os.path.join(_HERE, "data", "test_voices")
    os.makedirs(folder, exist_ok=True)
    for line_id, wav in out["wavs"].items():
        with open(os.path.join(folder, f"pronounce-{line_id[1:]}.wav"), "wb") as fh:
            fh.write(wav)
    for line_id, said in sorted(out["said"].items()):
        print(f"{line_id}: {said}")


@app.function(image=app_image, secrets=secrets, timeout=1800)
def _pronounce_voice(script: dict, lock: str) -> dict:
    """narrate() in the cloud (so the meanings come from Gemini, as in a real run), plus what was sent to the voice."""
    from services import llm
    from voice import pronounce

    lines = pronounce.fix_lines([{"id": s["id"], "text": s["narration"]} for s in script["scenes"]], llm.tiered("light"))
    out = narrate(script, voice="british", tone="deadpan", lock=lock)
    return {"wavs": out["wavs"], "said": {l["id"]: l.get("speak", l["text"]) for l in lines}}


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=1800)
def _objects_test(concepts: list) -> dict:
    """objects.ensure for real (Gemini draws, the sheet is rendered, Gemini checks), then a sheet of the results."""
    from services import llm
    from video import objects

    volume.reload()
    notes: list = []

    def sheet(items):
        return render_thumb.remote({"objects": dict(items), "names": [n for n, _ in items]}, "ObjectSheet")
    drawn = objects.ensure(concepts, llm.tiered("draw"), llm.see_json, sheet, objects.store_load, objects.store_save, notes)
    volume.commit()
    final = sheet([(k, v) for k, v in drawn.items()]) if drawn else b""
    meta = {k: objects.store.read(f"{objects.LIB}/{k}.json") if hasattr(objects, "store") else None for k in drawn}
    return {"ready": list(drawn), "notes": notes, "sheet": final}


@app.local_entrypoint()
def objects_test(concepts: str = "stolen data bag,quantum computer,browser window,old padlock,hacker laptop"):
    """Draw (or reuse) objects -> data/test_videos/objects.jpg, to judge the on-the-fly drawings."""
    out = _wait(_objects_test.spawn([c.strip() for c in concepts.split(",") if c.strip()]))
    print("ready:", out["ready"])
    print("notes:", out["notes"])
    if out["sheet"]:
        path = os.path.join(_HERE, "data", "test_videos", "objects.jpg")
        with open(path, "wb") as fh:
            fh.write(out["sheet"])
        print(path)



@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def _remember_published() -> list:
    """Put every published episode's lines into the freshness memory (script/freshness.py), e.g. ones published
    before the memory existed."""
    from episodes import runner
    from script import freshness
    from services import store

    volume.reload()
    done = []
    for ep in runner.all_episodes():
        script = store.read(f"episodes/{ep['date']}/script.json")
        if ep.get("status") == "published" and script and script.get("beats"):
            freshness.record(script, ep["date"])
            done.append(f"{ep['date']}: {script.get('title')} ({sum(1 for b in script['beats'] if b.get('joke'))} jokes)")
    volume.commit()
    return done


@app.local_entrypoint()
def remember_published():
    print("\n".join(_remember_published.remote()) or "nothing published yet")


@app.function(image=app_image, secrets=secrets, timeout=300)
def _draw_debug(concept: str, model: str) -> dict:
    """One raw drawing request, to see why a reply comes back empty (finish reason, token counts)."""
    import requests

    from services import llm
    from video import objects
    captured = {}

    def grab(prompt, **kw):
        captured["prompt"] = prompt
        return {"svg": ""}
    objects.draw(concept, grab)
    body = {"contents": [{"parts": [{"text": captured["prompt"]}]}],
            "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json",
                                 "responseSchema": objects._SCHEMA}}
    r = requests.post(llm._GEMINI_URL.format(model=model), headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                      json=body, timeout=240)
    j = r.json() if r.text else {}
    cand = (j.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) or [])
    return {"http": r.status_code, "finish": cand.get("finishReason"), "usage": j.get("usageMetadata"),
            "chars": len(text), "prompt_chars": len(captured["prompt"]), "error": (j.get("error") or {}).get("message", "")[:200]}


@app.local_entrypoint()
def draw_debug(concept: str = "memory stick", model: str = "gemini-3.5-flash"):
    print(_draw_debug.remote(concept, model))



@app.function(image=app_image, secrets=secrets, timeout=300)
def _draw_debug2(concept: str, model: str) -> str:
    """The drawing request through the same code path the pipeline uses (llm._gemini_request), error text kept."""
    from services import llm
    from video import objects
    captured = {}
    objects.draw(concept, lambda prompt, **kw: captured.update(prompt=prompt) or {"svg": ""})
    try:
        out = llm._gemini_request(model, captured["prompt"], 0.6, objects._SCHEMA)
        return f"ok {len(out)} chars"
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc)[:400]}"


@app.local_entrypoint()
def draw_debug2(concept: str = "memory stick", model: str = "gemini-3.5-flash"):
    print(_draw_debug2.remote(concept, model))


@app.function(image=app_image, secrets=secrets, timeout=300)
def _second_key_check(models: list) -> list:
    """The second Gemini key against each model: status only, the key itself is never shown."""
    import requests

    from services import llm
    out = [f"second key present: {bool(os.environ.get('GEMINI_API_KEY_2'))}"]
    for m in models:
        try:
            r = requests.post(llm._GEMINI_URL.format(model=m), headers={"x-goog-api-key": llm._key(m + llm.SECOND)},
                              json={"contents": [{"parts": [{"text": "Say OK."}]}]}, timeout=60)
            tier = "free tier" if "free_tier" in r.text else ""
            out.append(f"{m}: {r.status_code} {tier} {(r.json().get('error') or {}).get('status', '') if not r.ok else ''}")
        except Exception as exc:
            out.append(f"{m}: {type(exc).__name__}")
    return out


@app.local_entrypoint()
def second_key_check(models: str = "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.1-flash-lite"):
    for line in _second_key_check.remote(models.split(",")):
        print(line)



@app.function(image=app_image, volumes={"/data": volume}, timeout=1800)
def _motion_demo(scale: float = 0.5, beats: list | None = None, given: dict | None = None,
                 given_scenes: dict | None = None, series: str = "") -> dict:
    """video/demo_motion.py (or a saved Short's beats) rendered as a Short: silent, fixed timings, objects and places
    from the library (the rest show their fallbacks). No Gemini."""
    import io
    import wave

    from video import demo_motion, objects

    volume.reload()
    scenes = [{"id": f"M{i + 1}", "narration": b["say"], "note": "", "do": b["do"], **_camera_of(b)}
              for i, b in enumerate(beats or demo_motion.BEATS)]
    script = {"title": "motion demo", "reel": True, "scenes": scenes, "series": series}
    rate = 24000
    wavs, durations = {}, {}
    for s in scenes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(b"\x00\x00" * int(rate * demo_motion.SECONDS))
        wavs[s["id"]], durations[s["id"]] = buf.getvalue(), demo_motion.SECONDS
    drawn = {objects.slug(c): objects.store_load(objects.slug(c)) for c in objects.needed(scenes)}
    drawn = {k: v for k, v in drawn.items() if v}
    for name, svg in (given or {}).items():               # hand-made test drawings, cleaned like Gemini's
        drawn[objects.slug(name)] = objects.sanitize(svg, objects.slug(name))
    places = {objects.slug(c): objects.store_load(objects.slug(c), "scene") for c in objects.needed_scenes(scenes)}
    places = {k: v for k, v in places.items() if v}
    for name, svg in (given_scenes or {}).items():        # test places ("example:<name>" = one of SCENE_EXAMPLES)
        svg = objects.SCENE_EXAMPLES[svg[8:]] if svg.startswith("example:") else svg
        places[objects.slug(name)] = objects.sanitize(svg, objects.slug(name), "scene")
    # captions too (no narration to time them from): each sentence's words spread evenly over its seconds
    words = {s["id"]: [[w, round(i * (demo_motion.SECONDS - 0.4) / max(1, len(s["narration"].split())), 2),
                        round((i + 0.9) * (demo_motion.SECONDS - 0.4) / max(1, len(s["narration"].split())), 2)]
                       for i, w in enumerate(s["narration"].split())] for s in scenes}
    out = render_episode.remote(script, wavs, durations, {}, save_as="test/motion-demo.mp4", scale=scale,
                                aspect="portrait", objects=drawn, scenes=places, words=words)
    sheet = None
    if given:                                             # and the review sheet, with the parts-moved insets
        names = [objects.slug(n) for n in given]
        sheet = render_thumb.remote({"objects": {n: drawn[n] for n in names}, "names": names}, "ObjectSheet")
    if given_scenes:
        names = [objects.slug(n) for n in given_scenes]
        sheet = render_thumb.remote({"objects": {n: places[n] for n in names}, "names": names, "wide": True}, "ObjectSheet")             if not given else sheet
    return {"path": out["path"], "drawn": sorted(drawn), "notes": out.get("notes", []), "sheet": sheet}


@app.local_entrypoint()
def motion_demo(scale: float = 0.5, saved_short: str = ""):
    """Silent render of video/demo_motion.py, or of a saved Short ({"short": {"beats"}}, optionally with
    "objects": {name: svg} hand-made drawings to test moving parts without Gemini)."""
    import json
    saved = json.load(open(os.path.join(_HERE, saved_short), encoding="utf-8")) if saved_short else {}
    beats = saved["short"]["beats"] if saved else None
    out = _wait(_motion_demo.spawn(scale, beats, saved.get("objects"), saved.get("scenes"), (saved.get("short") or {}).get("series", "")))
    print("drawn objects used:", out["drawn"])
    print("notes:", out["notes"])
    target = os.path.join(_HERE, "data", "test_videos", "motion-demo.mp4")
    _fetch_render({"path": out["path"]}, target)
    print(target)
    if out.get("sheet"):
        sheet = os.path.join(_HERE, "data", "test_videos", "parts-sheet.jpg")
        with open(sheet, "wb") as fh:
            fh.write(out["sheet"])
        print(sheet)


@app.function(image=render_image, cpu=16.0, memory=24576, timeout=3600, volumes={"/data": volume})
def _fix_render(key: str, first: int, last: int, overrides: dict | None = None, theme: dict | None = None,
                region: list | None = None, video: str | None = None) -> dict:
    """Sentences first..last of episode `key`'s video re-rendered with today's renderer and stitched back in, the
    rest of the video and the voice untouched (video/redo.py). Exact for videos whose render inputs were saved;
    rebuilt from the script and the voice track for older ones. No secrets, no Gemini. `video`: patch this render
    (the visual check, before the episode records it) and leave the episode record alone.
    -> {"path" (the fixed video on the Volume), "preview", "mode", "notes", "frames"}"""
    import json
    import re
    import subprocess
    import time
    from pathlib import Path

    from video import props, redo, themes
    from voice import timeline

    volume.reload()
    ep_file = Path(f"/data/episodes/{key}.json")
    ep = json.loads(ep_file.read_text(encoding="utf-8")) if ep_file.is_file() else {}
    if video:                                                 # a render the episode doesn't record yet
        base = re.sub(r"\.checked[\d-]+(?=\.mp4$)", "", video)
        current = Path("/data") / video
    else:
        if not ep.get("video"):
            raise RuntimeError(f"episode {key} has no video yet")
        base = ep.get("render_base") or ep["video"]           # the first render: its voice track and inputs
        current = Path("/data") / (ep["fixes"][-1]["path"] if ep.get("fixes") else ep["video"])   # earlier fixes included
    inputs_path = (Path("/data") / base).with_suffix(".inputs.json")
    overrides = overrides or {}
    notes: list = []

    def probe(path) -> str:
        return subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "silencedetect=noise=-40dB:d=0.12",
                               "-vn", "-f", "null", "-"], capture_output=True, text=True, timeout=300).stderr

    def seconds_of(log: str) -> float:
        h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", log).groups()
        return int(h) * 3600 + int(m) * 60 + float(s)

    if inputs_path.is_file():
        mode = "exact"
        saved = json.loads(inputs_path.read_text(encoding="utf-8"))
        reel, tl, look, words, aspect = saved["script"], saved["timeline"], saved["theme"], saved["words"], saved["aspect"]
        drawn = {**saved["objects"], **overrides.get("objects", {})}
        places = {**saved["scenes"], **overrides.get("scenes", {})}
        if overrides:                                          # later fixes keep the new drawings
            inputs_path.write_text(json.dumps({**saved, "objects": drawn, "scenes": places}), encoding="utf-8")
    else:
        mode = "rebuilt"
        short = json.loads(Path(f"/data/episodes/{key}/script.json").read_text(encoding="utf-8"))
        reel = {"title": short["title"], "reel": True,      # as script/reel_writer.as_reel_script shapes it
                "scenes": [{"id": f"B{n + 1}", "narration": b["say"], "note": b.get("note", ""), "do": b["do"], **_camera_of(b),
                            "beat": "", "joke": bool(b.get("joke"))} for n, b in enumerate(short["beats"])]}
        aspect = "portrait"
        flavour = (theme or {}).get("name") or "violet"
        look = {**themes.BRAND, **next((f for f in themes.FLAVOURS if f["name"] == flavour), themes.FLAVOURS[0]),
                "motif": (theme or {}).get("motif") or "dots"}
        notes.append(f"colours: {look['name']} {look['motif']} (older videos don't record theirs)")
        drawn, places = dict(overrides.get("objects", {})), dict(overrides.get("scenes", {}))
        tl, words = _rebuild_timing(reel, (Path("/data") / base).with_suffix(".voice.wav"), first, last, probe, seconds_of)
    scenes = reel["scenes"]
    if not 1 <= first <= last <= len(scenes):
        raise ValueError(f"the video has sentences 1 to {len(scenes)}")
    built = props.build_reel(reel, tl, look, audio_name=None, aspect=aspect, words=words, objects=drawn, scenes=places)
    used = " ".join(json.dumps(b["state"]) for b in built["beats"][first - 1:last])
    for name in sorted(set(re.findall(r"obj:([a-z0-9-]+)\|", used))):
        if name not in drawn:
            notes.append(f"no drawing of '{name}' was kept: it shows its icon (pass one in --drawings)")
    for name in sorted(set(re.findall(r"scene:([a-z0-9-]+)\|", used))):
        if name not in places:
            notes.append(f"no drawing of the place '{name}' was kept: it shows a standard set")
    total = min(tl["total_frames"], round(seconds_of(probe(current)) * tl["fps"]))
    p = redo.plan(tl["scenes"], first, last, total)
    if region:                                                 # only this box is replaced (feathered edges)
        p["region"] = [int(v) for v in region]

    public = Path("/root/render/public")
    public.mkdir(exist_ok=True)
    for name in ("full", "mark"):
        (public / f"brand_{name}.png").write_bytes(Path(f"/root/brand/logo_{name}.png").read_bytes())
    Path("/tmp/props.json").write_text(json.dumps(built), encoding="utf-8")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "Reel", "/tmp/part.mp4", "--props=/tmp/props.json",
                    f"--frames={p['start']}-{p['end'] - 1}", "--concurrency=16", "--crf=16", "--log=error", "--muted"],
                   cwd="/root/render", check=True, timeout=3000)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(current), "-i", "/tmp/part.mp4", "-filter_complex",
                    redo.splice_filter(p, tl["fps"], aspect), "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-crf", "17",
                    "-preset", "slow", "-c:a", "copy", "-movflags", "+faststart", "/tmp/fixed.mp4"], check=True, timeout=1200)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", "/tmp/fixed.mp4", "-vf", "scale=-2:960", "-c:v", "libx264",
                    "-crf", "30", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                    "/tmp/fixed_preview.mp4"], check=True, timeout=600)

    fixes = ep.get("fixes", [])
    if video:                                                 # the visual check's own patch: the record is left alone
        target = Path("/data") / Path(base).parent / f"{Path(base).stem}.checked{first}-{last}.mp4"
        target.write_bytes(Path("/tmp/fixed.mp4").read_bytes())
        volume.commit()
        return {"path": target.relative_to("/data").as_posix(), "preview": Path("/tmp/fixed_preview.mp4").read_bytes(),
                "mode": mode, "notes": notes, "frames": [p["start"], p["end"]], "published": False, "title": reel["title"]}
    target = Path("/data") / Path(base).parent / f"{Path(base).stem}.fix{len(fixes) + 1}.mp4"
    target.write_bytes(Path("/tmp/fixed.mp4").read_bytes())
    path = target.relative_to("/data").as_posix()
    ep = json.loads(ep_file.read_text(encoding="utf-8"))      # fresh: the bot or the tick may have touched it
    ep["render_base"] = base
    ep["fixes"] = fixes + [{"sentences": [first, last], "at": time.time(), "path": path, "mode": mode}]
    if ep.get("status") not in ("published", "uploading"):    # not on YouTube yet: this is the one to publish
        ep["video"] = path
        Path(f"/data/episodes/{key}").mkdir(parents=True, exist_ok=True)
        Path(f"/data/episodes/{key}/preview.mp4").write_bytes(Path("/tmp/fixed_preview.mp4").read_bytes())
    ep_file.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    volume.commit()
    return {"path": path, "preview": Path("/tmp/fixed_preview.mp4").read_bytes(), "mode": mode, "notes": notes,
            "frames": [p["start"], p["end"]], "published": ep.get("status") in ("published", "uploading"),
            "title": reel["title"]}


def _rebuild_timing(reel: dict, wav_path, first: int, last: int, probe, seconds_of) -> tuple[dict, dict]:
    """For a video rendered before its inputs were saved: the timeline and caption timings, from the voice track.
    Sentence starts = the pauses nearest where the recogniser hears each sentence begin; the captions of the
    sentences being redone (and the next, seen in the hand-off) are timed on each sentence's own audio, the way
    the narrator timed them when the video was made."""
    from video import redo
    from voice import qwen, timeline

    scenes = reel["scenes"]
    wav = wav_path.read_bytes()
    log = probe(wav_path)
    seconds = seconds_of(log)
    narrator = Narrator()
    heard = redo.merge_heard([(c, narrator.hear.remote(wav, c[0], c[1])) for c in redo.chunks(seconds)])
    timed = qwen.word_times(heard, " ".join(s["narration"] for s in scenes))
    coarse, k = [], 0
    for s in scenes:
        coarse.append(timed[k][1] if k < len(timed) else coarse[-1] + 1.0)
        k += len(s["narration"].split())
    starts = redo.line_starts(redo.silences(log), coarse, first_at=timeline.REEL_LEAD_IN)
    gap = timeline.REEL_GAP
    durations = {s["id"]: starts[i + 1] - gap - starts[i] for i, s in enumerate(scenes[:-1])}
    durations[scenes[-1]["id"]] = max(0.5, (timed[-1][2] if timed else seconds) - starts[-1] + 0.1)
    tl = timeline.build(reel, durations, lead_in=starts[0], gap=gap, outro=timeline.OLD_SHORT_OUTRO, tail=timeline.REEL_TAIL)
    words = {}
    for i in range(first - 1, min(len(scenes), last + 1)):
        end = starts[i + 1] - gap / 2 if i + 1 < len(scenes) else seconds
        line = narrator.heard.remote(wav, starts[i], end, [scenes[i]["narration"]])[0]
        words[scenes[i]["id"]] = [[w, round(max(s, starts[i]) - starts[i], 3), round(max(e, s + 0.05, starts[i] + 0.05) - starts[i], 3)]
                                  for w, s, e in line]
    return tl, words


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=3600)
def fix_part(key: str, first: int, last: int, chat_id: int | None = None) -> None:
    """/fix: re-render those sentences, then send the fixed video back on Telegram (the render runs without secrets)."""
    from pathlib import Path

    import bot
    from episodes import runner
    from services import telegram

    chat = chat_id or telegram.owner_id()
    try:
        out = _fix_render.remote(key, first, last)
    except Exception as exc:
        telegram.send(chat, f"⚠️ Fixing sentences {first}-{last} failed: {type(exc).__name__}: {exc}"[:600])
        return
    what = f"sentence {first}" if first == last else f"sentences {first}-{last}"
    text = (f"🔧 {out['title']}: {what} re-rendered ({out['mode']}) and stitched back in; the rest, voice included, "
            "is unchanged.") + "".join(f"\n• {n}" for n in out["notes"])
    volume.reload()
    if out["published"]:
        text += ("\nIt's already on YouTube, which can't swap a video's file: upload this one as a new Short and "
                 "delete or unlist the old one if you want it there.")
        telegram.send_video(chat, f"omnitek-{key}-fixed-preview.mp4", out["preview"], caption=text[:1000])
        full = Path("/data") / out["path"]
        telegram.send_document(chat, f"omnitek-{key}-fixed.mp4", full.read_bytes(), caption="Full quality, for YouTube")
    else:
        telegram.send(chat, text + "\nThis is now the video that gets published.")
        bot.send_video_review(runner.episode(key), out["preview"], chat=chat)


@app.local_entrypoint()
def fix(episode: str, sentences: str, drawings: str = "", theme: str = "", motif: str = "", region: str = ""):
    """Re-render some sentences of a finished video and stitch them back in (video/redo.py), e.g.
    modal run modal_app.py::fix --episode 2026-12-07-2 --sentences 8 [--drawings data/test_scripts/x.json]
    -> data/test_videos/fix/<episode>-fixed.mp4. --drawings: {"objects": {name: svg}, "scenes": {...}} to use instead
    of (or where nothing kept) the video's own; --theme/--motif: the colours of videos older than saved inputs;
    --region x,y,w,h: replace only that box of the frame (for an older video whose other drawings weren't kept)."""
    import json

    from video import objects, redo
    first, last = redo.parse_sentences(sentences, 999)
    overrides = {}
    if drawings:
        given = json.load(open(os.path.join(_HERE, drawings), encoding="utf-8"))
        overrides = {"objects": {objects.slug(n): objects.sanitize(svg, objects.slug(n)) for n, svg in given.get("objects", {}).items()},
                     "scenes": {objects.slug(n): objects.sanitize(svg, objects.slug(n), "scene")
                                for n, svg in given.get("scenes", {}).items()}}
    box = [int(v) for v in region.split(",")] if region else None
    out = _wait(_fix_render.spawn(episode, first, last, overrides, {"name": theme, "motif": motif} if theme else None, box))
    target = os.path.join(_HERE, "data", "test_videos", "fix", f"{episode}-fixed.mp4")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _fetch_render({"path": out["path"]}, target)
    print(f"{out['mode']}: frames {out['frames']}, saved on the Volume as {out['path']}")
    for n in out["notes"]:
        print("  " + n)
    print(target)


@app.function(image=render_image, volumes={"/data": volume}, timeout=3600, cpu=8.0, memory=16384)   # no secrets
def _weekly_build(videos: list, out: str) -> dict:
    """The week's Shorts in one widescreen video: each vertical Short centred on a blurred, darkened copy of itself,
    one after another, their own sound kept. -> {"path", "seconds" per Short, "preview" (small copy for Telegram)}."""
    import re
    import subprocess
    from pathlib import Path

    volume.reload()
    srcs = [Path("/data") / v for v in videos]
    seconds = []
    for src in srcs:
        info = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(src)], capture_output=True, text=True).stderr
        h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info).groups()
        seconds.append(int(h) * 3600 + int(m) * 60 + float(s))
    parts, joined = [], ""
    for i in range(len(srcs)):
        parts.append(f"[{i}:v]fps=30,split=2[b{i}][f{i}];"
                     f"[b{i}]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=24:2,"
                     f"eq=brightness=-0.18:saturation=0.8[bb{i}];[f{i}]scale=-2:1080,setsar=1[ff{i}];"
                     f"[bb{i}][ff{i}]overlay=(W-w)/2:0,setsar=1,format=yuv420p[v{i}];"
                     f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        joined += f"[v{i}][a{i}]"
    graph = ";".join(parts) + f";{joined}concat=n={len(srcs)}:v=1:a=1[v][a]"
    target = Path("/data") / out
    target.parent.mkdir(parents=True, exist_ok=True)
    args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for src in srcs:
        args += ["-i", str(src)]
    subprocess.run(args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "medium",
                           "-crf", "20", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)],
                   check=True, timeout=3000)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(target), "-vf", "scale=-2:540", "-c:v", "libx264",
                    "-crf", "30", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "/tmp/weekly_preview.mp4"],
                   check=True, timeout=1200)
    volume.commit()
    return {"path": out, "seconds": seconds, "preview": Path("/tmp/weekly_preview.mp4").read_bytes()}


@app.function(image=render_image, volumes={"/data": volume}, timeout=300)          # no secrets
def _qa_sheet(video: str, times: list) -> bytes:
    """The visual check's contact sheet (video/qa.py): one frame at each time from a rendered video, in a grid with
    white borders, as one JPEG."""
    import subprocess
    from pathlib import Path

    from video import qa
    volume.reload()
    src = Path("/data") / video
    for k, t in enumerate(times):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{float(t):.2f}", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=360:640", f"/tmp/qa{k:02d}.png"], check=True, timeout=60)
    rows = -(-len(times) // qa.COLS)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", "1", "-i", "/tmp/qa%02d.png", "-vf",
                    f"tile={qa.COLS}x{rows}:padding=10:margin=10:color=white", "-frames:v", "1", "-q:v", "3", "/tmp/qa.jpg"],
                   check=True, timeout=60)
    return Path("/tmp/qa.jpg").read_bytes()


def _visual_check(key: str, script: dict, out: dict, drawn: dict) -> tuple[dict, str]:
    """Look at the finished Short and fix what's visibly wrong (video/qa.py): one vision call; when something
    noticeable is flagged, one restaging call and a re-render of just those sentences. Returns the (maybe patched)
    render result and a note for the review message. Never stops the video."""
    from services import llm, settings
    from video import qa
    tl = out["timeline"]
    beats = script["beats"]
    picks = qa.cells(tl["scenes"], tl["fps"])
    sheet = _qa_sheet.remote(out["path"], [t for _, t in picks])
    found = qa.check(sheet, [(n, beats[n - 1]["say"]) for n, _ in picks], llm.see_json)
    if not found:
        return out, "visual check: nothing wrong seen"
    seen = "; ".join(f"sentence {f['n']}: {f['problem']}" for f in found)
    worth = {f["n"]: f["problem"] for f in found if f["severity"] >= qa.FIX_AT}
    if not worth or settings.get("visual_fix") != "on":
        return out, f"visual check saw: {seen}"
    try:
        return _visual_fix(key, script, out, drawn, worth, seen)
    except Exception as exc:                           # the video goes ahead as it was, with what was seen
        return out, f"visual check saw: {seen}. Couldn't fix it by itself ({type(exc).__name__}: {str(exc)[:120]}); /redo tries again"


def _visual_fix(key: str, script: dict, out: dict, drawn: dict, worth: dict, seen: str) -> tuple[dict, str]:
    """The fixing half of _visual_check: restage the sentences in `worth` and re-render just those."""
    import json
    from pathlib import Path

    from script import director
    from services import llm, store
    from video import qa
    beats = script["beats"]
    new_beats, changed, note = director.restage(beats, script.get("title", ""), llm.tiered("write"), worth, set(drawn))
    if not changed:
        return out, f"visual check saw: {seen} ({note})"
    # The render's container wrote this file: without a reload this one doesn't see it (FileNotFoundError on a first
    # render), or sees the previous render's on a redo (owner, 2026-12-13: "visual checks skipped").
    volume.commit()
    volume.reload()
    inputs_path = Path("/data") / Path(out["path"]).with_suffix(".inputs.json")
    saved = json.loads(inputs_path.read_text(encoding="utf-8"))
    for n in changed:
        saved["script"]["scenes"][n - 1]["do"] = new_beats[n - 1]["do"]
    inputs_path.write_text(json.dumps(saved), encoding="utf-8")
    volume.commit()
    runs = qa.fix_ranges(beats, new_beats, changed, "portrait", script.get("title", ""))
    current, preview = out["path"], out.get("preview")
    for first, last in runs:
        fixed = _fix_render.remote(key, first, last, video=current)
        current, preview = fixed["path"], fixed["preview"]
    script["beats"] = new_beats
    store.write(f"episodes/{key}/script.json", script)            # later fixes start from what's in the video now
    done = ", ".join(f"{a}" if a == b else f"{a}-{b}" for a, b in runs)
    return {**out, "path": current, "preview": preview}, f"visual check saw: {seen}. Restaged and re-rendered sentence(s) {done}."


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=600)
def _visual_check_test(key: str, original: bool = False) -> dict:
    """The visual check's look-and-report half on an existing video (one vision call); nothing is changed.
    original: the first render, before any /fix (older videos without saved inputs: times estimated from the words)."""
    import json
    from pathlib import Path

    from services import analytics, llm
    from video import qa
    volume.reload()
    ep = json.loads(Path(f"/data/episodes/{key}.json").read_text(encoding="utf-8"))
    base = ep.get("render_base") or ep["video"]
    beats = json.loads(Path(f"/data/episodes/{key}/script.json").read_text(encoding="utf-8"))["beats"]
    inputs = (Path("/data") / base).with_suffix(".inputs.json")
    if inputs.is_file():
        tl = json.loads(inputs.read_text(encoding="utf-8"))["timeline"]
        picks = qa.cells(tl["scenes"], tl["fps"])
    else:                                              # spread by word count over the video's length
        starts = [t for t, _ in analytics.sentence_times(ep, float(ep.get("video_seconds") or 55))] + [float(ep.get("video_seconds") or 55)]
        scenes = [{"start_frame": round(starts[i] * 30), "frames": round((starts[i + 1] - starts[i]) * 30)} for i in range(len(beats))]
        picks = qa.cells(scenes, 30)
    video = base if original else (ep["fixes"][-1]["path"] if ep.get("fixes") else ep["video"])
    sheet = _qa_sheet.remote(video, [t for _, t in picks])
    return {"sheet": sheet, "found": qa.check(sheet, [(n, beats[n - 1]["say"]) for n, _ in picks], llm.see_json),
            "sentences": [(n, beats[n - 1]["say"]) for n, _ in picks]}


@app.local_entrypoint()
def visual_check_test(episode: str, original: bool = False):
    import json
    out = _visual_check_test.remote(episode, original)
    target = os.path.join(_HERE, "data", "test_videos", f"qa-{episode}.jpg")
    with open(target, "wb") as fh:
        fh.write(out["sheet"])
    for n, say in out["sentences"]:
        print(f"  {n}. {say}")
    print("found:", json.dumps(out["found"], indent=1) if out["found"] else "nothing")
    print(target)


MUSIC_HOST = "https://incompetech.com/"
MUSIC_MAX_BYTES = 25_000_000                    # the longest track we take (6 min) is ~10 MB as an MP3
MUSIC_KEEP_SECONDS = 100                        # kept per track: ~1.2 MB, under Modal's 2 MB inline return limit


@app.function(image=render_image, timeout=300)          # downloads only: no secrets, no Volume
def _music_download(url: str) -> bytes:
    """One file from Incompetech, over HTTPS, refused if it (or a redirect) leaves incompetech.com, if it's bigger
    than MUSIC_MAX_BYTES or if it isn't what it should be. Nothing here decodes it."""
    import urllib.request
    if not url.startswith(MUSIC_HOST):
        raise ValueError(f"not an incompetech.com address: {url[:80]}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; omnitek-music-library)"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        if not resp.geturl().startswith(MUSIC_HOST):
            raise ValueError(f"redirected away from incompetech.com: {resp.geturl()[:80]}")
        raw = resp.read(MUSIC_MAX_BYTES + 1)
    if len(raw) > MUSIC_MAX_BYTES:
        raise ValueError(f"over {MUSIC_MAX_BYTES:,} bytes: refused")
    return raw


@app.function(image=render_image, timeout=300, block_network=True)   # no network, no secrets, no Volume
def _music_clean(raw: bytes) -> bytes:
    """An MP3 decoded and re-encoded to plain AAC audio (mono, 48 kHz), every tag and any other stream dropped.
    Runs sealed off: if a hostile file tried anything while being decoded, there's nothing here to reach."""
    import subprocess
    from pathlib import Path
    if not (raw[:3] == b"ID3" or (len(raw) > 1 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0)):
        raise ValueError("not an MP3")
    src, out = Path("/tmp/in.mp3"), Path("/tmp/out.m4a")
    src.write_bytes(raw)
    # Only the first MUSIC_KEEP_SECONDS: a Short is under a minute (the mix loops it if ever needed), and it keeps the
    # result small enough to come back from a container that has no network at all.
    done = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file", "-f", "mp3",
                           "-i", str(src), "-t", str(MUSIC_KEEP_SECONDS), "-vn", "-sn", "-dn", "-map", "0:a:0",
                           "-map_metadata", "-1", "-map_chapters", "-1", "-ac", "1", "-ar", "48000", "-c:a", "aac",
                           "-b:a", "96k", str(out)],
                          capture_output=True, text=True, timeout=240)
    if done.returncode != 0 or not out.is_file() or out.stat().st_size < 50_000:
        raise ValueError((done.stderr or "re-encode came out empty")[-200:])
    return out.read_bytes()


@app.function(image=render_image, volumes={"/data": volume}, timeout=1800)       # no secrets; no downloading here
def _music_setup(force: bool = False) -> dict:
    """The music library (voice/music.py): Incompetech's catalogue read, PER_MOOD tracks per mood chosen; each MP3
    fetched by _music_download, cleaned by _music_clean (sealed off), and only the clean audio kept, with checksums
    of both, in music/<slug>.m4a and music/library.json. Nothing is downloaded to the PC."""
    import hashlib
    import json
    import urllib.parse
    from pathlib import Path

    from voice import music
    volume.reload()
    catalog = json.loads(_music_download.remote(music.CATALOG_URL))      # plain JSON: parsed, never run
    if not isinstance(catalog, list):
        raise ValueError("the catalogue isn't a list of pieces")
    folder = Path("/data/music")
    folder.mkdir(parents=True, exist_ok=True)
    old = {t["slug"]: t for t in json.loads((folder / "library.json").read_text())} if (folder / "library.json").is_file() else {}
    library, notes = [], []
    for t in music.select(catalog):
        target = folder / f"{t['slug']}.m4a"
        url = music.MP3_URL + urllib.parse.quote(t["filename"])
        if target.is_file() and not force and old.get(t["slug"], {}).get("clean_sha256"):
            library.append(old[t["slug"]])
            continue
        try:
            raw = _music_download.remote(url)
            clean = _music_clean.remote(raw)
            target.write_bytes(clean)
            library.append({**t, "source": url, "download_sha256": hashlib.sha256(raw).hexdigest(),
                            "clean_sha256": hashlib.sha256(clean).hexdigest()})
        except Exception as exc:
            target.unlink(missing_ok=True)
            notes.append(f"{t['title']}: {type(exc).__name__}: {str(exc)[:120]}")
    (folder / "library.json").write_text(json.dumps(library, indent=1), encoding="utf-8")
    volume.commit()
    return {"library": [(t["mood"], t["title"], t["seconds"]) for t in library], "notes": notes}


@app.local_entrypoint()
def music_setup(force: bool = False):
    """Build (or top up) the background music library in the cloud; nothing is downloaded to this PC."""
    out = _music_setup.remote(force)
    for mood, title, secs in out["library"]:
        print(f"  {mood:8s} {title}  ({secs // 60}:{secs % 60:02d})")
    for n in out["notes"]:
        print("  ! " + n)


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=300)
def _analytics_check() -> dict:
    """Can we read the channel's numbers? One channel-wide query and the live counts of a few Shorts (no storing)."""
    import time
    from datetime import datetime

    from services import analytics, youtube
    volume.reload()
    token = youtube.access_token()
    end = datetime.fromtimestamp(time.time(), analytics.IST).date()
    out = {}
    try:
        ids = [e["youtube_id"] for e in analytics.published(time.time())][:3]
        out["data_api"] = analytics.live_counts(ids, token) if ids else "no published Shorts"
    except Exception as exc:
        out["data_api"] = f"{type(exc).__name__}: {exc}"
    try:
        out["analytics_api"] = analytics._get(analytics.REPORTS, token, {
            "ids": "channel==MINE", "startDate": "2026-11-01", "endDate": end.isoformat(),
            "metrics": "views,averageViewPercentage"}).get("rows")
    except Exception as exc:
        out["analytics_api"] = f"{type(exc).__name__}: {exc}"
    return out


@app.local_entrypoint()
def analytics_check():
    print(_analytics_check.remote())


@app.function(image=app_image, secrets=secrets, timeout=600)
def _direct_test(short: dict) -> dict:
    """The director pass alone on a saved Short (one Gemini call)."""
    from script import director
    from services import llm
    beats, note = director.direct(short["beats"], short["title"], llm.tiered("write"))
    return {**short, "beats": beats, "directed": note}


@app.local_entrypoint()
def direct_test(saved_short: str):
    """Restage a saved Short with the director -> <same name>-directed.json, and print each picture and staging."""
    import json
    path = os.path.join(_HERE, saved_short)
    saved = json.load(open(path, encoding="utf-8"))
    out = _direct_test.remote(saved["short"])
    print(out["directed"])
    for i, b in enumerate(out["beats"], 1):
        print(f"{i}. {b['say']}\n   picture: {b.get('picture', '')}\n   do: {json.dumps(b['do'], ensure_ascii=False)}")
    with open(path.replace(".json", "-directed.json"), "w", encoding="utf-8") as fh:
        json.dump({**saved, "short": out}, fh, ensure_ascii=False, indent=1)


# --- 3D film (experiment): Gemini plans the film as data, Blender builds it, Reel lays captions/sound over it -----
def _episode_inputs(key: str) -> tuple[dict, dict]:
    import json
    from pathlib import Path
    ep = json.loads(Path(f"/data/episodes/{key}.json").read_text(encoding="utf-8"))
    base = ep.get("render_base") or ep["video"]
    return ep, json.loads((Path("/data") / base).with_suffix(".inputs.json").read_text(encoding="utf-8"))


def _film_find_assets(objects: list, llm, sentences=()) -> dict:
    """object id -> downloaded model info, for every object a free library has a good match for."""
    from concurrent.futures import ThreadPoolExecutor

    from video.three_d import assets as lib

    def see(prompt, images):
        return llm.see_json(prompt, images, budget=90)

    from video.three_d import plan as film
    lead = film.identities(objects)                 # one search per real thing; every appearance reuses the model
    groups = {}
    for o in objects:
        groups.setdefault(lead.get(o["id"], o["id"]), []).append(o)

    def one(item):
        leader, members = item
        if not all(lib.usable(m, sentences) for m in members):   # one appearance is opened up part by part:
            return leader, None                                   # the whole thing is modelled with named parts
        o = next((m for m in members if m["id"] == leader), members[0])
        try:
            return leader, lib.find(o, see, sentences)
        except Exception as exc:
            print(f"  asset search for {o.get('id')} failed: {exc}")
            return leader, None
    with ThreadPoolExecutor(6) as pool:
        by_lead = {k: v for k, v in pool.map(one, groups.items()) if v}
    got = {m["id"]: by_lead[k] for k, ms in groups.items() if k in by_lead for m in ms}
    volume.commit()
    print("  ready-made models:", {k: f"{v['source']}: {v['title']}" for k, v in got.items()} or "none")
    return got


# The model libraries' keys (Sketchfab token, Poly Pizza key) go to the two steps that search and download models,
# nowhere else (owner, 2026-12-17).
film_secrets = borrowed + [modal.Secret.from_name(_n("film-assets"))]


@app.function(image=app_image, secrets=film_secrets, volumes={"/data": volume}, timeout=1800)
def _film_assets(plan_json: str) -> dict:
    """Ready-made models for an existing plan (e.g. a hand-written one): each found model replaces that object's
    parts, sized to the object's current size."""
    import json

    from services import llm
    from video.three_d import plan as film
    plan = json.loads(plan_json)
    objs = []
    for o in plan.get("objects", []):
        if o.get("dressing") or o.get("asset") or str(o.get("id", "")).startswith("set_"):
            continue
        if not o.get("size") and o.get("parts"):
            o["size"] = [round(v, 3) for v in film._extents(o["parts"])]
        objs.append(o)
    found = _film_find_assets(objs, llm, plan.get("sentences") or [])
    for o in plan.get("objects", []):
        if o.get("id") in found:
            o["asset"] = found[o["id"]]
    from video.three_d import assets as lib
    return {"plan": plan, "credits": lib.credits(list(found.values()))}


@app.local_entrypoint()
def film_assets(plan: str, out: str):
    import json
    r = _film_assets.remote(open(plan, encoding="utf-8").read())
    open(out, "w", encoding="utf-8").write(json.dumps(r["plan"]))
    print("credits:", *r["credits"], sep="\n  ")


@app.function(image=app_image, secrets=film_secrets, volumes={"/data": volume}, timeout=2400)
def _film_plan(key: str, model: str = "") -> dict:
    """The film plan for a made episode, from its saved script and voice timing (no new voice)."""
    from services import llm
    from video.three_d import plan as film

    ep, saved = _episode_inputs(key)
    scenes, tl = saved["script"]["scenes"], saved["timeline"]
    seconds = [s["frames"] / tl["fps"] for s in tl["scenes"]]
    from concurrent.futures import ThreadPoolExecutor

    ask = film.brief(saved["script"]["title"], [s["narration"] for s in scenes], seconds)
    def ask_model(prompt, temperature=0.8, budget=600, **_):
        """A named model (e.g. the open Gemma 4) asked directly: its thinking parts skipped, busy replies waited out."""
        import os
        import time as _t

        import requests
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        end = _t.monotonic() + budget
        while True:
            r = requests.post(url, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=300, json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}})
            if r.status_code in (429, 500, 503) and _t.monotonic() < end:
                _t.sleep(15)
                continue
            r.raise_for_status()
            parts = r.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            return llm.extract_json(text[text.find("{"):] if "{" in text else text)

    chat = ask_model if model else (lambda prompt, **kw: llm.chat_json(prompt, tier="write", **kw))
    pick = {}
    director = chat(ask, temperature=0.8, budget=600)
    why = film.thin(director, len(scenes))
    if why:                                                    # one redo with the reason
        print("  director's plan too thin:", why)
        again = chat(ask + f"\n\nYOUR LAST PLAN WAS REJECTED AS TOO THIN: {why}. Make it richer.",
                     temperature=0.8, budget=600)
        if len(film.thin(again, len(scenes))) < len(why):
            director = again
    places = [p for p in director.get("places") or [] if isinstance(p, dict) and p.get("id")]

    objects = [o for o in director.get("objects") or [] if isinstance(o, dict) and o.get("id")]
    by_id = {p["id"]: p for p in places}

    def build_one(o):          # one object, modelled on its own; once more if it comes back too plain
        place, few = by_id.get(o.get("place"), places[0] if places else {}), 0
        for _ in range(2):
            try:
                reply = chat(film.object_brief(place, o, few), temperature=0.7, budget=400)
                parts = reply.get("parts") or []
            except Exception as exc:
                print(f"  modeller failed for {o['id']}: {exc}")
                return o["id"], []
            missing = film.missing_components({"components": reply.get("components"), "parts": parts})
            loose = film.floating_parts(parts)
            if len(parts) >= film.min_parts(o) * 0.7 and not missing and not loose:
                return o["id"], parts
            few = missing or loose or len(parts)     # redo, saying exactly what was left out or left floating
        return o["id"], parts

    def dress(place):
        if place.get("kind") == "space":           # orbit has its own stars and planet: no racks, pipes or floors
            return place["id"], []
        try:
            return place["id"], chat(film.dressing_brief(place), temperature=0.7, budget=400).get("dressing") or []
        except Exception as exc:
            print(f"  set dresser failed for {place['id']}: {exc}")
            return place["id"], []

    found = _film_find_assets(objects, llm, director.get("sentences") or [])   # ready-made models first
    lead = film.identities(objects)                 # the same thing again is never modelled twice
    with ThreadPoolExecutor(8) as pool:
        parts = dict(pool.map(build_one, [o for o in objects if o["id"] not in found and lead.get(o["id"]) == o["id"]]))
        dressing = dict(pool.map(dress, places))
    for o in objects:
        if o["id"] in found:
            o["asset"] = found[o["id"]]
    print("  parts per object:", {k: len(v) for k, v in parts.items()})
    raw = film.merge(director, parts, dressing)
    checked, notes = film.check(raw, len(scenes))
    from video.three_d import assets as lib
    result = {"plan": film.with_timing(checked, tl), "notes": notes, "raw": raw,
              "credits": lib.credits(list(found.values()))}
    import json
    from pathlib import Path
    out = Path(f"/data/renders/test/film-plan-{key}.json")      # kept, so a dropped connection loses nothing
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result), encoding="utf-8")
    volume.commit()
    return result


@app.function(image=app_image, secrets=film_secrets, volumes={"/data": volume}, timeout=1200)
def _film_manual(key: str, script: dict) -> dict:
    """The film plan from a written film: YOUR script (script/custom.py: "film:" lines + the "Film:" world) or the
    one Gemini wrote the same way (script/film_writer.py), with the voice's timing; no director or modeller.
    Ready-made models are looked for only for objects given "search" words."""
    import json
    from pathlib import Path

    from services import llm
    from video.three_d import assets as lib
    from video.three_d import plan as film
    ep, saved = _episode_inputs(key)
    tl = saved["timeline"]
    n = len(tl["scenes"])
    world = script["film_world"]
    shots, prev = [], {}
    for b in script["beats"]:
        shot = dict(b.get("film") or {})
        if shot and b.get("note"):                    # the line's mood drives how hard things move (plan.vary)
            shot["feel"] = b["note"]
        if not shot and prev:                         # "Subscribe for more!" (or a line without one): hold the shot
            shot = {"place": prev.get("place"), "idea": "the goodbye", "beats": [],
                    "camera": {"shot": "medium", "on": list((prev.get("camera") or {}).get("on") or [])[:2]}}
        shots.append(shot)
        prev = shot or prev
    raw = {"title": script.get("title", ""), "places": world.get("places") or [], "objects": world.get("objects") or [],
           "cast": world.get("cast") or [], "extras": world.get("extras") or [], "sentences": shots[:n],
           "mood": world.get("mood")}                   # the film's colour grade (look.py)
    found = {}
    if any(o.get("search") for o in raw["objects"]):
        found = _film_find_assets([o for o in raw["objects"] if o.get("search")], llm,
                                   film.flat_shots(raw["sentences"]))
        for o in raw["objects"]:
            if o["id"] in found:
                o["asset"] = found[o["id"]]
    checked, notes = film.check(raw, n)
    result = {"plan": film.with_timing(checked, tl), "notes": notes, "raw": raw,
              "credits": lib.credits(list(found.values()))}
    out = Path(f"/data/renders/test/film-plan-{key}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result), encoding="utf-8")
    volume.commit()
    return result


@app.local_entrypoint()
def film_plan(episode: str, out: str, model: str = ""):
    import json
    r = _film_plan.remote(episode, model)
    open(out, "w", encoding="utf-8").write(json.dumps(r["plan"], indent=1))
    open(out.replace(".json", ".raw.json"), "w", encoding="utf-8").write(json.dumps(r["raw"], indent=1))
    p = r["plan"]
    print(f"{len(p['places'])} places, {len(p['objects'])} objects, {len(p['cast'])} cast, "
          f"{sum(len(s['beats']) for s in p['sentences'])} beats")
    for s in p["sentences"]:
        print(f"  {s['n']:>2} [{s['place']}] {s['camera']['shot']}/{s['camera']['move']}: {s['idea']}")
    for n in r["notes"]:
        print("  note:", n)


@app.function(image=app_image, volumes={"/data": volume}, timeout=4000)
def _film_compose_saved(key: str, film: str, out: str) -> str:
    """Compose ON MODAL from files on the Volume (the film and its .cues.json beside it) into /data/<out>, so a
    dropped connection on the PC stops nothing. Start with: modal run --detach modal_app.py::film_compose_bg ..."""
    import json
    from pathlib import Path
    volume.reload()                                   # the film was written by the film app a moment ago
    cues = json.loads((Path("/data") / film).with_suffix(".cues.json").read_text())
    data = _film_compose.remote(key, film, cues)
    target = Path("/data") / out
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    volume.commit()
    return out


@app.local_entrypoint()
def film_compose_bg(episode: str, film: str, out: str):
    """Hands the compose to Modal and returns (use --detach). film and out are Volume paths, e.g.
    renders/test/film-x.mp4 -> renders/test/film-x-final.mp4."""
    call = _film_compose_saved.spawn(episode, film, out)
    print(f"started compose: {call.object_id} -> {out} on the Volume")


@app.function(image=render_image, cpu=16.0, memory=24576, timeout=3600, volumes={"/data": volume})
def _film_compose(key: str, film: str, cues) -> bytes:
    """The 3D film under the episode's captions, voice, sound cues and music. Nothing is published."""
    import json
    import subprocess
    from pathlib import Path

    from video import props
    from voice import sfx

    volume.reload()
    ep, saved = _episode_inputs(key)
    tl = saved["timeline"]
    built = props.build_reel(saved["script"], tl, saved["theme"], aspect=saved["aspect"], words=saved["words"],
                             objects=saved["objects"], scenes=saved["scenes"])
    public = Path("/root/render/public")
    public.mkdir(exist_ok=True)
    for name in ("full", "mark"):
        (public / f"brand_{name}.png").write_bytes(Path(f"/root/brand/logo_{name}.png").read_bytes())
    (public / "film.mp4").write_bytes((Path("/data") / film).read_bytes())
    base = Path("/data") / (ep.get("render_base") or ep["video"])
    sounds, labels = (cues.get("sounds", []), cues.get("labels", [])) if isinstance(cues, dict) else (cues, [])
    # every effect its own take, in the video's sound style, quiet on each sentence's first word (owner, 2026-12-17)
    topic = " ".join(str(saved["script"].get(k, "")) for k in ("title", "topic", "description"))
    Path("/tmp/fx.wav").write_bytes(sfx.track([(float(t), s) for t, s in sounds], tl["seconds"],
                                              style=sfx.style_for(topic), quiet=sfx.first_words(tl)))
    music = Path("/data/music") / f"{(ep.get('music') or {}).get('slug', '')}.m4a"
    ins = ["-i", str(base.with_suffix(".voice.wav")), "-i", "/tmp/fx.wav"]
    # the music drops right out for the film's big slow moments (a freeze, a slow-mo hit), then comes back
    drops = [d for d in (cues.get("music_drops", []) if isinstance(cues, dict) else []) if len(d) == 2][:8]
    duck = ("volume='if(" + "+".join(f"between(t,{float(a):.2f},{float(z):.2f})" for a, z in drops) +
            ",0.08,1)':eval=frame,") if drops else ""
    # effects ~15% quieter than before and dipping under the voice while it speaks (like the music), so they
    # never cover a word
    fx = "[1]volume=0.47[fx0];[fx0][k1]sidechaincompress=threshold=0.03:ratio=3:attack=10:release=250[fx];"
    if music.is_file():
        ins += ["-stream_loop", "-1", "-i", str(music)]
        graph = ("[0]asplit=3[v][k1][k2];" + fx +
                 "[2]" + duck + "volume=0.22[m];[m][k2]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350[md];"
                 "[v][fx][md]amix=inputs=3:normalize=0[a]")
    else:
        graph = "[0]asplit=2[v][k1];" + fx + "[v][fx]amix=inputs=2:normalize=0[a]"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *ins, "-filter_complex", graph, "-map", "[a]",
                    "-t", str(tl["seconds"]), "-ar", "48000", str(public / "voice.wav")], check=True, timeout=600)
    built["film"] = "film.mp4"
    built["film_labels"] = labels
    # the first frame carries the hook in big words (owner, 2026-12-22: the first second decides a Short; the film's
    # first frames had only small captions): the thumbnail's words, e.g. "SATELLITES EAT AIR"
    thumb = saved["script"].get("thumb")
    built["hook_text"] = " ".join(str((thumb.get("text") if isinstance(thumb, dict) else thumb) or "").split()).upper()[:28]
    Path("/tmp/props.json").write_text(json.dumps(built), encoding="utf-8")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "Reel", "/tmp/out.mp4", "--props=/tmp/props.json",
                    "--concurrency=16", "--crf=17", "--log=error"], cwd="/root/render", check=True, timeout=3000)
    out = Path(f"/data/renders/test/film-{key}.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(Path("/tmp/out.mp4").read_bytes())
    volume.commit()
    return Path("/tmp/out.mp4").read_bytes()


@app.local_entrypoint()
def film_compose(episode: str, film: str, cues: str, out: str):
    """film: the Blender render, already put on the Volume (modal volume put ...); cues: its local .cues.json."""
    import json
    open(out, "wb").write(_film_compose.remote(episode, film, json.load(open(cues, encoding="utf-8"))))
    print("saved", out)


@app.local_entrypoint()
def film_plan_bg(episode: str, model: str = ""):
    """Start the film plan and return at once; it saves renders/test/film-plan-<episode>.json on the Volume."""
    call = _film_plan.spawn(episode, model)
    print("started", call.object_id)


@app.function(image=app_image, volumes={"/data": volume}, timeout=300)
def _film_episode_record(key: str, video: str, title: str) -> None:
    """A test episode record pointing at a voiced render, so the film planner and compose can use it."""
    import json
    from pathlib import Path
    p = Path(f"/data/episodes/{key}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"date": key, "status": "test", "title": title, "video": video}))
    volume.commit()


@app.function(image=app_image, volumes={"/data": volume}, timeout=3600)
def _film_episode_job(short: dict, key: str) -> str:
    """film_episode wholly ON MODAL (owner, 2026-12-17: cloud work runs detached, so a dropped connection on the PC
    stops nothing): voice (Mad Scientist, one request), timing, a test episode record <key>. No secrets here: the
    voice and the renderer have their own."""
    import time
    from script import reel_writer
    from video import themes
    script = reel_writer.as_reel_script(short)
    spoken = narrate(script, voice="gemini", captions=True)
    name = f"{key}-{time.strftime('%m%d-%H%M')}.mp4"
    res = render_episode.remote(script, spoken["wavs"], spoken["durations"], themes.roll(), save_as=f"test/{name}",
                                scale=0.5, aspect="portrait", words=spoken.get("words"))
    _film_episode_record.remote(key, res["path"], short["title"])
    msg = f"episode {key}: {res['timeline']['seconds']:.1f}s voiced -> {res['path']}"
    print(msg)
    return msg


@app.function(image=render_image, cpu=2.0, memory=4096, timeout=600, volumes={"/data": volume})
def _film_thumb_job(subject: str, mascot: str, thumb: dict, out: str) -> str:
    """A 3D film's poster thumbnail (render/src/FilmThumb.tsx) from its two cut-outs on the Volume -> /data/<out>."""
    import json
    import subprocess
    from pathlib import Path

    volume.reload()
    public = Path("/root/render/public")
    public.mkdir(exist_ok=True)
    (public / "brand_mark.png").write_bytes(Path("/root/brand/logo_mark.png").read_bytes())
    (public / "thumb_subject.png").write_bytes((Path("/data") / subject).read_bytes())
    (public / "thumb_mascot.png").write_bytes((Path("/data") / mascot).read_bytes())
    Path("/tmp/thumb.json").write_text(json.dumps(thumb), encoding="utf-8")
    subprocess.run(["npx", "remotion", "still", "src/index.ts", "FilmThumb", "/tmp/thumb.jpg", "--props=/tmp/thumb.json",
                    "--image-format=jpeg", "--jpeg-quality=90", "--log=error"], cwd="/root/render", check=True, timeout=500)
    data = Path("/tmp/thumb.jpg").read_bytes()
    if len(data) > 2_000_000:
        raise RuntimeError(f"thumbnail is {len(data):,} bytes, over YouTube's 2 MB")
    dst = Path("/data") / out
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    volume.commit()
    return out


@app.local_entrypoint()
def film_thumb_bg(subject: str, mascot: str, props: str, out: str):
    """Hands the poster thumbnail to Modal (use --detach). props: a local JSON file of FilmThumb's props."""
    import json
    call = _film_thumb_job.spawn(subject, mascot, json.load(open(props, encoding="utf-8")), out)
    print(f"started thumbnail: {call.object_id} -> {out} on the Volume")


@app.function(image=app_image, volumes={"/data": volume}, timeout=3600)
def _film_publish_job(key: str, short: dict, video: str, thumb: str) -> str:
    """A finished 3D film through the NORMAL upload flow, wholly on Modal: an episode record ready to upload, its
    script and cover, then produce() (YouTube upload, the owner told on Telegram, Facebook + Instagram with our
    cover), staying up until the sharing is done. No secrets here: produce and the sharing have their own."""
    import json
    import time
    from pathlib import Path

    volume.reload()
    record = Path(f"/data/episodes/{key}.json")
    if record.exists():             # never upload twice: Modal restarts a pre-empted job with the same input, and the
        old = json.loads(record.read_text(encoding="utf-8"))     # restart uploaded the Short a second time (2026-12-25)
        if old.get("youtube_url") or old.get("status") in ("published", "uploading"):
            print(f"{key}: already {old.get('status')} {old.get('youtube_url', '')}: not uploading again")
            return f"{key}: {old.get('status')} {old.get('youtube_url', '')}"
    folder = Path(f"/data/episodes/{key}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "script.json").write_text(json.dumps(short, ensure_ascii=False), encoding="utf-8")
    (folder / "thumb.jpg").write_bytes((Path("/data") / thumb).read_bytes())
    title = short.get("title") or key
    ep = {"date": key, "title": title, "topic": {"title": title}, "status": "uploading", "started_at": time.time(),
          "video": video, "thumb": f"episodes/{key}/thumb.jpg", "music": None, "film": True}
    Path(f"/data/episodes/{key}.json").write_text(json.dumps(ep, ensure_ascii=False), encoding="utf-8")
    volume.commit()
    status = produce.remote(key)
    print(f"{key}: {status}")
    # Facebook + Instagram: produce() shares at once when the Short is public, else the regular tick (which has the
    # secrets) does within ~30 min of it going public. This job has no secrets: polling from here only ever failed
    # ("YouTube isn't connected") and kept a container up for 40 minutes (2026-12-25).
    volume.reload()
    ep = json.loads(record.read_text(encoding="utf-8"))
    return f"{key}: {ep.get('status')} {ep.get('youtube_url', '')}"


@app.local_entrypoint()
def film_publish_bg(saved_short: str, key: str, video: str, thumb: str, credits: str = ""):
    """Hands a finished film's upload to Modal (use --detach). credits: a local JSON list of credit lines."""
    import json
    with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
        short = json.load(fh)["short"]
    if credits:
        short["credits"] = json.load(open(credits, encoding="utf-8"))
    call = _film_publish_job.spawn(key, short, video, thumb)
    print(f"started publishing {key}: {call.object_id}")


@app.function(image=app_image, volumes={"/data": volume}, timeout=5400)
def _film_daily_test(key: str, short: dict, film_app: str = FILM_APP) -> dict:
    """The daily 3D step (_make_film) on a test episode, end to end, WITHOUT the review message or any upload."""
    import json
    from pathlib import Path
    folder = Path(f"/data/episodes/{key}")
    folder.mkdir(parents=True, exist_ok=True)
    script = {**short, "format": "short"}
    (folder / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    Path(f"/data/episodes/{key}.json").write_text(json.dumps({"date": key, "status": "test", "title": short["title"],
                                                              "topic": {"title": short["title"]}}), encoding="utf-8")
    volume.commit()
    out = _make_film(key, script, film_app)
    (folder / "preview.mp4").write_bytes(out.get("preview") or b"")
    if out.get("thumb"):
        (folder / "thumb.jpg").write_bytes(out["thumb"])
    volume.commit()
    info = {k: v for k, v in out.items() if k not in ("preview", "thumb")}
    (folder / "test-result.json").write_text(json.dumps(info), encoding="utf-8")
    volume.commit()
    return info


@app.local_entrypoint()
def film_daily_test_bg(saved_short: str, key: str, film_app: str = FILM_TEST_APP):
    """Runs the daily 3D step on a test episode (use --detach); results in /data/episodes/<key>/."""
    import json
    with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
        short = json.load(fh)["short"]
    print(f"started daily-3d test {key} on {film_app}: {_film_daily_test.spawn(key, short, film_app).object_id}")


@app.local_entrypoint()
def film_episode_bg(saved_short: str, key: str):
    """Hands film_episode to Modal and returns (use --detach)."""
    import json
    with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
        short = json.load(fh)["short"]
    call = _film_episode_job.spawn(short, key)
    print(f"started voicing {key}: {call.object_id}")


@app.local_entrypoint()
def film_episode(saved_short: str, key: str):
    """A saved Short -> the live voice (Mad Scientist, one request) + timing + a test episode record <key>.
    Nothing is uploaded. Then: modal run modal_app.py::film_plan --episode <key>."""
    import json
    import time
    from script import reel_writer
    from video import themes
    with open(os.path.join(_HERE, saved_short), encoding="utf-8") as fh:
        short = json.load(fh)["short"]
    script = reel_writer.as_reel_script(short)
    spoken = narrate(script, voice="gemini", captions=True)
    name = f"{key}-{time.strftime('%m%d-%H%M')}.mp4"
    res = _wait(render_episode.spawn(script, spoken["wavs"], spoken["durations"], themes.roll(), save_as=f"test/{name}",
                                     scale=0.5, aspect="portrait", words=spoken.get("words")))
    _film_episode_record.remote(key, res["path"], short["title"])
    print(f"episode {key}: {res['timeline']['seconds']:.1f}s voiced -> {res['path']}")


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=3600)
def _film_script_job(key: str) -> str:
    """A TEST of the film writer (script/film_writer.py, 2026-12-18): a 3D script for episode <key>'s topic from its
    saved fact sheet -> renders/test/film-script-<key>.json/.txt on the Volume. Nothing is voiced or rendered, the
    episode is left alone, and the series rotation the writer bumps is put back."""
    import json
    from pathlib import Path

    from episodes import runner
    from script import film_writer, reel_writer
    from services import store
    volume.reload()
    ep, sheet = runner.episode(key), store.read(f"episodes/{key}/factsheet.json")
    recent = store.read("series/recent.json", default=[]) or []
    try:
        script = reel_writer.write_short(ep["topic"], sheet, film=True)
        script.update(format="short", structure="short")
        script["issues"] = list(script.get("issues") or []) + film_writer.add_film(script)
    finally:
        store.write("series/recent.json", recent)
    out = Path(f"/data/renders/test/film-script-{key}")
    out.with_suffix(".json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".txt").write_text(reel_writer.as_readable(script), encoding="utf-8")
    volume.commit()
    msg = f"{key}: {len(script['beats'])} lines, {len(script['film_world']['objects'])} objects -> {out}.txt"
    print(msg, *script["issues"], sep="\n  ")
    return msg


@app.local_entrypoint()
def film_script_test(episode: str):
    """Start the film writer test detached (modal run --detach modal_app.py::film_script_test --episode <key>)."""
    call = _film_script_job.spawn(episode)
    print("started", call.object_id)


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=3600)
def _film_fix_job(key: str, src: str = "", out: str = "fixed") -> str:
    """A TEST (2026-12-18): the saved test script renders/test/film-script-<key>.json keeps its words; GEMINI repairs
    its film against every check (script/film_writer.repair) -> renders/test/film-script-<key>-fixed.json/.txt."""
    import json
    from pathlib import Path

    from script import film_writer, reel_writer
    volume.reload()
    src = Path(f"/data/renders/test/film-script-{key}{'-' + src if src else ''}.json")
    script = json.loads(src.read_text(encoding="utf-8"))
    spoken = [b for b in script["beats"] if not reel_writer._is_cta(b)]
    shots, world, notes = film_writer.repair([b["film"] for b in spoken], script["film_world"],
                                             [b["say"] for b in spoken])
    for b, shot in zip(spoken, shots):
        b["film"] = shot
    script["film_world"] = world
    script["issues"] = [i for i in script.get("issues") or [] if not i.startswith("film")] + notes[:12]
    out = Path(f"/data/renders/test/film-script-{key}-{out}")
    out.with_suffix(".json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".txt").write_text(reel_writer.as_readable(script), encoding="utf-8")
    volume.commit()
    msg = f"{key}: film repaired by Gemini -> {out}.txt; left: {notes}"
    print(msg)
    return msg


@app.local_entrypoint()
def film_fix_test(episode: str, src: str = "", out: str = "fixed"):
    """modal run --detach modal_app.py::film_fix_test --episode <key> [--src fixed --out fixed2]"""
    print("started", _film_fix_job.spawn(episode, src, out).object_id)


@app.function(image=app_image, secrets=secrets, volumes={"/data": volume}, timeout=7200)
def _film_topic_test(title: str, key: str, film_app: str = FILM_TEST_APP) -> dict:
    """A TEST of the whole daily 3D flow from a bare topic (2026-12-18: "make gemini make the script for it" to compare
    with the owner's own film of the topic): research + fact sheet, Gemini's lines, Gemini's film (with its repair
    rounds), then the render as test episode <key> (_film_daily_test: no review message, no upload). Only the title
    is given, nothing of an earlier script. Results: renders/test/film-script-<key>.json/.txt, episodes/<key>/."""
    import json
    import time
    from pathlib import Path

    from research import factsheet, gather
    from script import film_writer, reel_writer
    from services import llm, settings, store
    volume.reload()
    topic = {"title": title}
    recent = store.read("series/recent.json", default=[]) or []
    try:
        sources, notes = gather.gather(topic, _fetch_texts, grounding=settings.get("search_grounding") == "on",
                                       chat_json=llm.tiered("light"), now=time.time())
        sheet = factsheet.build(topic, sources)
        script = reel_writer.write_short(topic, sheet, film=True)
        script.update(format="short", structure="short")
        script["issues"] = list(script.get("issues") or []) + film_writer.add_film(script)
    finally:
        store.write("series/recent.json", recent)       # a test never moves the real series rotation
    out = Path(f"/data/renders/test/film-script-{key}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_name(out.name + "-factsheet.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".txt").write_text(reel_writer.as_readable(script), encoding="utf-8")
    volume.commit()
    print(f"{key}: script written ({len(script['beats'])} lines); rendering", *script["issues"], sep="\n  ")
    return _film_daily_test.remote(key, script, film_app)


@app.local_entrypoint()
def film_topic_test(title: str, key: str, film_app: str = FILM_TEST_APP):
    """modal run --detach modal_app.py::film_topic_test --title "..." --key test-xyz [--film-app omnitek-film]"""
    print("started", _film_topic_test.spawn(title, key, film_app).object_id)
