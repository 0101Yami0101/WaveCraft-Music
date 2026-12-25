"""
An episode from picked topic to finished video:

    topic_picked -> researching -> scripting -> script_ready -> approved / auto_approved (deadline)
                                       ^-- rewrite_requested --'                |
                                                                            rendering -> video_ready
    video_ready -> video_approved / video_auto_approved (deadline) -> uploading -> published
         '-- redo_video (new voice + render) --> rendering
    your own script file: script_sent (use_script) -> scripting (script/custom.py) -> script_ready, then as above
    any step can end in "failed" (retried from the stage that failed, up to MAX_ATTEMPTS, an hour apart),
    or "skipped" by you.

The setting "format" decides what a publishing day makes: "short" (default: a vertical Short written as reel
beats by script/reel_writer.py) or "long" (the widescreen explainer, script/writer.py).

tick() (every 30 min) finds work that's due and claims it before starting
it, so two runs never work on the same episode; a run that died mid-way is
picked up again after STUCK_MINUTES. The heavy work happens in produce(),
which modal_app runs in its own container.

Files per episode: episodes/<day>.json (state), episodes/<day>/factsheet.json,
episodes/<day>/script.json and script.txt (the readable version you approve), and the video in
renders/episodes/<day>/ (made by the cloud layer, which passes make_video in).
"""
import time

from services import settings, store

MAX_ATTEMPTS = 3
RETRY_AFTER = 3600
THUMB_WAIT = 30 * 60            # a Short's thumbnail is set once YouTube has had this long to process it
THUMB_TRIES = 6                 # then it's given up (the Short keeps the frame YouTube picked)
STUCK_MINUTES = 90
WORKING = ("researching", "scripting", "rendering", "uploading")
NEEDS_VIDEO = ("approved", "auto_approved", "redo_video")
NEEDS_UPLOAD = ("video_approved", "video_auto_approved")


def _ep(key: str) -> str:
    return f"episodes/{key}.json"


def episode(key: str) -> dict | None:
    return store.read(_ep(key))


def _save(ep: dict) -> None:
    store.write(_ep(ep["date"]), ep)


def all_episodes() -> list[dict]:
    """Every real episode. Test records (status "test", saved by the cloud test tools) are left out,
    so no command, tick, share or report ever picks one up as "the latest"."""
    return [e for e in (store.read(f"episodes/{p.name}") for p in store.listing("episodes"))
            if e and e.get("status") != "test"]


def due(now: float) -> list[str]:
    """Episodes that need production work now."""
    keys = []
    for ep in all_episodes():
        status = ep.get("status")
        if status in ("topic_picked", "rewrite_requested", "script_sent") or status in NEEDS_VIDEO or status in NEEDS_UPLOAD:
            keys.append(ep["date"])
        elif status in WORKING and now - ep.get("started_at", 0) > STUCK_MINUTES * 60:
            keys.append(ep["date"])                       # a run died mid-way
        elif status == "failed" and ep.get("attempts", 0) < MAX_ATTEMPTS and now - ep.get("failed_at", 0) > RETRY_AFTER:
            keys.append(ep["date"])
    return keys


def claim(key: str, now: float) -> bool:
    """Mark the episode as being worked on. False if someone else already is."""
    ep = episode(key)
    if not ep or (ep["status"] in WORKING and now - ep.get("started_at", 0) <= STUCK_MINUTES * 60):
        return False
    ep["resume_from"] = ep["status"]
    video_stage = ep["status"] in NEEDS_VIDEO or (ep["status"] == "failed" and ep.get("failed_stage") == "rendering")
    upload_stage = ep["status"] in NEEDS_UPLOAD or (ep["status"] == "failed" and ep.get("failed_stage") == "uploading")
    if upload_stage:
        ep["status"] = "uploading"
    elif video_stage:
        ep["status"] = "rendering"
    else:
        ready = ep.get("custom_pending") or store.read(f"episodes/{key}/factsheet.json")
        ep["status"] = "scripting" if ready else "researching"
    ep["started_at"] = now
    _save(ep)
    return True


def recent_structures(limit: int = 4) -> list[str]:
    done = [e for e in all_episodes() if e.get("structure")]
    done.sort(key=lambda e: e.get("script_at", 0))
    return [e["structure"] for e in done[-limit:]]


def produce(key: str, fetch, now: float | None = None, notify=None, chat_json=None, grounding: bool = True) -> dict:
    """Research (if not done yet) and write the script, or prepare the one you sent; then ask for approval."""
    now = time.time() if now is None else now
    ep = episode(key)
    own = bool(ep.get("custom_pending"))
    try:
        sheet = None if own else _research(key, ep, fetch, now, chat_json, grounding)
        ep.update(status="scripting", started_at=time.time() if now is None else now)
        _save(ep)
        fmt = "short" if own else settings.get("format")
        if own:
            script, readable = _own_script(key, ep, chat_json)
        elif fmt == "short":
            from script import reel_writer
            three_d = settings.get("video_style") == "3d"
            script = reel_writer.write_short(ep["topic"], sheet, tone=settings.get("tone"),
                                             note=ep.get("rewrite_note", ""), chat_json=chat_json, film=three_d)
            script.update(format="short", structure="short")
            if three_d:                               # the film, written like the hand-written 3D scripts
                from script import film_writer
                script["issues"] = list(script.get("issues") or []) + film_writer.add_film(script)
            readable = reel_writer.as_readable(script)
        else:
            from script import writer
            script = writer.write(ep["topic"], sheet, minutes=settings.get("video_minutes"), tone=settings.get("tone"),
                                  recent_structures=recent_structures(), note=ep.get("rewrite_note", ""),
                                  chat_json=chat_json)
            script["format"] = "long"
            readable = writer.as_readable(script)
        store.write(f"episodes/{key}/script.json", script)
        store.path(f"episodes/{key}/script.txt").write_text(readable, encoding="utf-8")

        hours = settings.get("script_approve_hours")
        ep.update(status="script_ready", structure=script["structure"], title=script["title"], script_at=now, format=fmt,
                  deadline=now + hours * 3600, error="", rewrite_note="", custom_script=own, custom_pending=False,
                  attempts=0 if own else ep.get("attempts", 0))
        _save(ep)
        if hours == 0:
            approve(key, by="auto", now=now)
        if notify:
            notify(episode(key), script, readable)
    except Exception as exc:
        _failed(key, ep, exc, now)
        if notify:
            notify(episode(key), None, None)
    return episode(key)


def _research(key: str, ep: dict, fetch, now: float, chat_json, grounding: bool) -> dict:
    """The episode's fact sheet, made once."""
    from research import factsheet, gather
    from services import llm
    sheet = store.read(f"episodes/{key}/factsheet.json")
    if sheet:
        return sheet
    ep.update(status="researching", started_at=now)
    _save(ep)
    sources, notes = gather.gather(ep["topic"], fetch, grounding=grounding, chat_json=chat_json or llm.tiered("light"),
                                   now=now)
    sheet = factsheet.build(ep["topic"], sources, chat_json=chat_json)
    sheet["notes"] = notes
    store.write(f"episodes/{key}/factsheet.json", sheet)
    return sheet


def _own_script(key: str, ep: dict, chat_json) -> tuple[dict, str]:
    """The script file you sent (use_script kept it), with its title and the rest made, and staged."""
    from script import custom, reel_writer
    recent = store.read("series/recent.json", default=[]) or []
    old = store.read(f"episodes/{key}/script.json") or {}
    script = custom.build(store.path(f"episodes/{key}/custom.txt").read_text(encoding="utf-8"),
                          old.get("title") or ep["topic"]["title"], old, recent, chat_json)
    script.update(format="short", structure="short")
    if script["series"] != old.get("series"):
        store.write("series/recent.json", (recent + [script["series"]])[-12:])
    if ep["topic"].get("own_script"):                 # it started with your file: its topic is what the script is about
        ep["topic"]["title"] = script["title"]
    return script, reel_writer.as_readable(script)


SWAPPABLE = ("topic_picked", "script_sent", "script_ready", "approved", "auto_approved", "rewrite_requested", "failed",
             "video_ready")


def use_script(key: str, text: str) -> bool:
    """Your own script for episode <key> (checked by the bot already); production picks it up like any due step.
    False when the episode can't take one right now. A finished video of the old script is dropped."""
    ep = episode(key)
    if not ep or ep.get("status") not in SWAPPABLE:
        return False
    folder = store.path(f"episodes/{key}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "custom.txt").write_text(text, encoding="utf-8")
    for old in ("video", "video_seconds", "video_note", "video_deadline"):
        ep.pop(old, None)
    ep.update(status="script_sent", custom_pending=True, attempts=0, error="", rewrite_note="")
    _save(ep)
    return True


def _failed(key: str, ep: dict, exc: Exception, now: float) -> None:
    ep = episode(key) or ep
    ep.update(failed_stage=ep.get("status"), status="failed", error=f"{type(exc).__name__}: {exc}"[:400], failed_at=now,
              attempts=ep.get("attempts", 0) + 1)
    _save(ep)


def produce_video(key: str, make_video, now: float | None = None, notify=None) -> dict:
    """Voice and render the approved script (make_video(key, script) -> {"path", "seconds", "preview"?}),
    then ask for the final OK on Telegram (notify(ep, preview bytes or None))."""
    now = time.time() if now is None else now
    ep = episode(key)
    try:
        script = store.read(f"episodes/{key}/script.json")
        if not script:
            raise RuntimeError("no approved script to make a video from")
        ep.update(status="rendering", started_at=now)
        _save(ep)
        video = make_video(key, script)
        if video.get("preview"):                      # a small copy for Telegram (/video sends it again)
            store.path(f"episodes/{key}/preview.mp4").write_bytes(video["preview"])
        thumb = ""
        if video.get("thumb"):                        # the custom thumbnail, set on YouTube after the upload
            thumb = f"episodes/{key}/thumb.jpg"
            store.path(thumb).write_bytes(video["thumb"])
        hours = settings.get("video_approve_hours")
        ep = episode(key)
        ep.update(status="video_ready", video=video.get("path"), video_seconds=video.get("seconds"), video_at=now,
                  music=video.get("music"),
                  video_deadline=now + hours * 3600, error="", attempts=0, thumb=thumb, video_note=video.get("note", ""))
        _save(ep)
        if hours == 0:
            approve_video(key, by="auto", now=now)
        if notify:
            notify(episode(key), video.get("preview"))
    except Exception as exc:
        _failed(key, ep, exc, now)
        if notify:
            notify(episode(key), None)
    return episode(key)


def approve_video(key: str, by: str = "you", now: float | None = None) -> str:
    ep = episode(key)
    if not ep or ep["status"] != "video_ready":
        return "There's no video waiting for approval."
    ep.update(status="video_approved" if by == "you" else "video_auto_approved", video_approved_at=now or time.time())
    _save(ep)
    return f"✅ Video approved: {ep.get('title', ep['topic']['title'])}. Uploading it now."


def publish(key: str, upload, now: float | None = None, notify=None, set_thumb=None) -> dict:
    """Upload the approved video (upload(key, script, ep) -> {"id", "url"}), then tell the owner (notify(ep)).
    The custom thumbnail is set straight away (set_thumb(video_id, path), best effort) and set again by
    set_thumbnails once YouTube has processed the Short, in case the early one didn't stick."""
    now = time.time() if now is None else now
    ep = episode(key)
    try:
        script = store.read(f"episodes/{key}/script.json")
        if not script or not ep.get("video"):
            raise RuntimeError("no approved video to upload")
        ep.update(status="uploading", started_at=now)
        _save(ep)
        done = upload(key, script, ep)
        ep = episode(key)
        ep.update(status="published", youtube_id=done["id"], youtube_url=done["url"], published_at=now, error="",
                  attempts=0, thumb_state="waiting" if ep.get("thumb") else "", thumb_tries=0,
                  share=settings.get("social") == "on")      # Facebook + Instagram Reels (services/social.py)
        try:                                         # its lines and jokes join the memory later scripts must not repeat
            from script import freshness
            freshness.record(script, key)
        except Exception as exc:
            print(f"couldn't remember the lines of {key}: {exc}")
        if ep.get("thumb") and set_thumb:
            try:
                set_thumb(done["id"], ep["thumb"])
                ep["thumb_early"] = "set"
            except Exception as exc:                 # the later pass (set_thumbnails) tries again and reports
                ep["thumb_early"] = f"{type(exc).__name__}: {exc}"[:300]
        _save(ep)
    except Exception as exc:
        _failed(key, ep, exc, now)
    if notify:
        notify(episode(key))
    return episode(key)


def retry_now(key: str | None = None) -> str:
    """/retry: a failed episode is picked up on the next tick instead of an hour later, from the step that failed
    (owner, 2026-12-12: "it runs automatically after one hour, but I wanna run it now")."""
    eps = [episode(key)] if key else sorted((e for e in all_episodes() if e.get("status") == "failed"),
                                            key=lambda e: e.get("failed_at") or 0, reverse=True)
    ep = eps[0] if eps and eps[0] else None
    if not ep or ep.get("status") != "failed":
        return "Nothing has failed: there's nothing to retry."
    ep.update(failed_at=0, attempts=min(ep.get("attempts", 0), MAX_ATTEMPTS - 1))
    _save(ep)
    return (f"🔁 Retrying {ep['date']} ({ep.get('title') or ep['topic']['title']}) now, from where it failed "
            f"({str(ep.get('failed_stage', '')).replace('_', ' ')}).")


def redo_video(key: str) -> str:
    ep = episode(key)
    if not ep or ep["status"] not in ("video_ready", "video_approved", "video_auto_approved", "failed"):
        return "There's no video to redo."
    ep.update(status="redo_video")
    _save(ep)
    return "Making a new voice-over and video from the same script. It comes shortly."


def approve(key: str, by: str = "you", now: float | None = None) -> str:
    ep = episode(key)
    if not ep or ep["status"] != "script_ready":
        return "There's no script waiting for approval."
    ep.update(status="approved" if by == "you" else "auto_approved", approved_at=now or time.time())
    _save(ep)
    return f"✅ Approved: {ep.get('title', ep['topic']['title'])}"


def rewrite(key: str, note: str = "") -> str:
    ep = episode(key)
    if not ep or ep["status"] not in ("script_ready", "approved", "auto_approved", "failed"):
        return "There's no script to rewrite."
    if ep.get("custom_pending"):                       # your own script failed on the way: that's a retry
        ep.update(status="script_sent")
        _save(ep)
        return "Trying your script again now."
    ep.update(status="rewrite_requested", rewrite_note=" ".join(note.split())[:500])
    _save(ep)
    return "Rewriting" + (f" with your note: {ep['rewrite_note']}" if ep["rewrite_note"] else "") + (
        ". Gemini writes its own version in place of yours; send your file as a reply to go back to it."
        if ep.get("custom_script") else ". A new version comes shortly.")


def skip(key: str) -> str:
    ep = episode(key)
    if not ep or ep["status"] in ("skipped",):
        return "Nothing to skip."
    ep["status"] = "skipped"
    _save(ep)
    return "Skipped this episode."


def tick(now: float | None = None) -> list[str]:
    """Auto-approve scripts and videos whose approval window has passed."""
    now = time.time() if now is None else now
    done = []
    for ep in all_episodes():
        if ep.get("status") == "script_ready" and now >= ep.get("deadline", now + 1):
            done.append(f"{ep['date']}: {approve(ep['date'], by='auto', now=now)} (approved automatically)")
        elif ep.get("status") == "video_ready" and now >= ep.get("video_deadline", now + 1):
            done.append(f"{ep['date']}: {approve_video(ep['date'], by='auto', now=now)} (approved automatically)")
    return done


def set_thumbnails(set_thumb, now: float | None = None) -> list[str]:
    """Published Shorts whose custom thumbnail is still to go on (set_thumb(video_id, path)), once YouTube has had
    THUMB_WAIT to process them. Never touches the video itself: a thumbnail that won't set just leaves the frame
    YouTube picked. Returns a line for the owner per final outcome (set, refused, given up)."""
    from services.youtube import Refused

    now = time.time() if now is None else now
    lines = []
    for ep in all_episodes():
        if ep.get("status") != "published" or ep.get("thumb_state") != "waiting":
            continue
        if now < ep.get("thumb_after", ep.get("published_at", now) + THUMB_WAIT):
            continue
        title = ep.get("title") or ep["topic"]["title"]
        try:
            set_thumb(ep["youtube_id"], ep["thumb"])
            ep["thumb_state"] = "set"
            lines.append(f"🖼 Thumbnail set: {title}")
        except Refused as exc:
            ep["thumb_state"] = "refused"
            ep["thumb_error"] = str(exc)[:300]
            lines.append(f"⚠️ YouTube refused the custom thumbnail for {title}. Custom thumbnails need a verified "
                         f"channel: verify it at youtube.com/verify (a phone number), then send /thumb to try again.")
        except Exception as exc:
            ep["thumb_tries"] = ep.get("thumb_tries", 0) + 1
            ep["thumb_error"] = f"{type(exc).__name__}: {exc}"[:300]
            if ep["thumb_tries"] >= THUMB_TRIES:
                ep["thumb_state"] = "gave_up"
                lines.append(f"⚠️ Gave up on the thumbnail for {title} ({ep['thumb_error']}). /thumb tries again.")
        _save(ep)
    return lines


def retry_thumbnail(key: str | None = None) -> str:
    """/thumb: try the latest published Short's thumbnail again (e.g. after verifying the channel)."""
    done = [e for e in all_episodes() if e.get("status") == "published" and e.get("thumb")]
    ep = next((e for e in done if e["date"] == key), None) if key else (max(done, key=lambda e: e["date"]) if done else None)
    if not ep:
        return "No published Short with a thumbnail yet."
    if ep.get("thumb_state") == "set":
        return "Its thumbnail is already set."
    ep.update(thumb_state="waiting", thumb_tries=0, thumb_after=0)
    _save(ep)
    return "Trying its thumbnail again within 30 minutes."


RESTART_FILES = ("factsheet.json", "script.json", "script.txt", "preview.mp4", "thumb.jpg")


def restart(key: str, now: float | None = None) -> str:
    """/restart: make the episode again from the start (fresh research, script and video, same topic), e.g. after
    deleting its video from YouTube. Not while a stage is running (it would be overwritten mid-way)."""
    ep = episode(key)
    if not ep:
        return "There's no episode to restart."
    if ep.get("status") in WORKING:
        return f"It's {ep['status']} right now; send /restart again once that's done."
    for name in RESTART_FILES:
        store.path(f"episodes/{key}/{name}").unlink(missing_ok=True)
    own = bool(ep.get("custom_script") or ep.get("custom_pending")) and store.path(f"episodes/{key}/custom.txt").is_file()
    _save({"date": key, "status": "script_sent" if own else "topic_picked", "custom_pending": own, "topic": ep["topic"], "picked_by": ep.get("picked_by", "you"),
           "picked_at": now or time.time(), "restarted": ep.get("restarted", 0) + 1})
    note = " (it was on YouTube: delete it there if you haven't)" if ep.get("status") == "published" else ""
    if own:
        return f"🔁 Starting over from the script you sent: {ep['topic']['title']}{note}"
    return (f"🔁 Starting over: {ep['topic']['title']}{note}\nResearch and script take about 10 minutes; the script "
            "comes here for your OK.")


def latest_open() -> dict | None:
    """The newest episode that isn't finished or skipped, for /script and /approve."""
    live = [e for e in all_episodes() if e.get("status") not in ("skipped",)]
    return max(live, key=lambda e: e["date"]) if live else None
