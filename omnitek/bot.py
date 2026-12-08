"""
OmniteK's Telegram bot: what each command and button does.

handle_update() takes one Telegram update; `hooks` carries what only the
cloud layer can do (start a discovery run now). Only the owner gets an
answer; everyone else is ignored without a reply.
"""
import time
from datetime import datetime, timedelta

from services import settings, store, telegram
from topics import picker

HELP = """OmniteK bot

/topics: today's topic suggestions (with buttons)
/pick <n>: choose suggestion n for today
/skip: no video today
/topic <idea>: queue your own topic; it's suggested first next publishing day
/queue: your queued topics, numbered
/top <n>: move topic n to the front of the queue
/unqueue <n>: remove topic n from the queue
/clearqueue: remove every queued topic
/run [n]: make a Short from queued topic n right now (default: the top one), no topic search. Today's Short
  already made? It's an extra one (up to max_shorts_per_day).
/set shorts_per_day <n>: how many Shorts the daily flow makes on its own (default 1)
/set max_shorts_per_day <n>: the most Shorts one day may make, extra /run ones included (default 4)
/discover: look for topics right now (even on a non-publishing day)
/script: the latest script again (summary + full text file)
/approve: approve the waiting script (or, once it's made, the waiting video)
/rewrite <note>: rewrite the script, e.g. /rewrite simpler, more examples
/video: the latest finished video again
/redo: a new voice-over and video from the same script
/restart: make the latest episode again from the start (fresh research, script and video, same topic)
/thumb: set the latest Short's custom thumbnail on YouTube again
/fix <n> or /fix <n-m> [episode]: re-render just those sentences of the latest video with today's fixes and stitch
  them back in (everything else, the voice included, stays as it is). /fix alone lists the numbered sentences.
/stats: how the Shorts are doing (views, how much people watch, where they leave); a report also comes every Monday
/status: what's happening, and what's next
/settings: every setting and its default; /set <name> <value> or /set <name> reset

Topics are suggested on publishing days; if you don't pick, #1 is taken automatically.
Then: research, script (your OK), voice + video (your OK), upload. Anything you don't answer is approved
automatically after a while (/settings: script_approve_hours, video_approve_hours)."""


def handle_update(update: dict, hooks: dict | None = None, now: float | None = None) -> None:
    hooks = hooks or {}
    now = time.time() if now is None else now

    if "callback_query" in update:
        cq = update["callback_query"]
        if not telegram.claim_owner(cq.get("from", {}).get("id")):
            return
        telegram.answer(cq["id"], _on_button(cq, now))
        return

    msg = update.get("message") or {}
    sender = msg.get("from", {}).get("id")
    text = (msg.get("text") or "").strip()
    if not sender or not text or not telegram.claim_owner(sender):
        return
    chat = msg["chat"]["id"]
    cmd, _, rest = text.partition(" ")
    cmd = cmd.lstrip("/").split("@")[0].lower()
    rest = rest.strip()

    if cmd in ("start", "help"):
        telegram.send(chat, HELP)
    elif cmd == "topics":
        key = picker.day_key(now)
        rec = picker.record(key)
        more = picker.record(f"{key}-more")             # ideas found after today's Short was already chosen
        if not rec or "suggestions" not in rec:
            telegram.send(chat, "No topics today yet. Send /discover to look now.")
        else:
            text, buttons = picker.suggestion_message(rec)
            if rec["status"] != "suggested" and not more:
                text += "\n\nWant more ideas? /discover looks now; anything you pick then is queued for another day."
            sent = telegram.send(chat, text, buttons)
            if sent.get("message_id") and rec["status"] == "suggested":
                rec["message"] = {"chat_id": chat, "message_id": sent["message_id"]}
                store.write(f"topics/days/{rec['date']}.json", rec)
        if more and more.get("suggestions"):
            telegram.send(chat, *picker.suggestion_message(more))
    elif cmd == "pick":
        if not rest.isdigit():
            telegram.send(chat, "Usage: /pick <number> (see /topics).")
        else:
            telegram.send(chat, picker.pick(picker.day_key(now), int(rest) - 1, now=now))
    elif cmd == "skip":
        telegram.send(chat, picker.skip(picker.day_key(now)))
    elif cmd == "topic":
        if not rest:
            telegram.send(chat, "Usage: /topic <idea>, e.g. /topic how do diffusion models work")
        else:
            place = picker.request_topic(rest, now)
            telegram.send(chat, f"Queued (#{place} in line). /run makes it today, now; otherwise it's suggested "
                                "first on the next publishing day.")
    elif cmd == "queue":
        titles = picker.queued()
        telegram.send(chat, "Queued topics:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)) +
                      "\n\n/run makes #1 now, /run <n> another. /top <n> moves one to the front, /unqueue <n> removes "
                      "one, /clearqueue removes all." if titles else "Nothing queued. /topic <idea> adds one.")
    elif cmd in ("unqueue", "top"):
        if not rest.isdigit():
            telegram.send(chat, f"Usage: /{cmd} <number> (see /queue).")
        else:
            telegram.send(chat, (picker.unqueue if cmd == "unqueue" else picker.to_top)(int(rest)))
    elif cmd == "clearqueue":
        telegram.send(chat, picker.clear_queue())
    elif cmd == "run":
        if rest and not rest.isdigit():
            telegram.send(chat, "Usage: /run, or /run <number> (see /queue).")
        else:
            telegram.send(chat, picker.run_queued(int(rest) if rest else 1, now))
    elif cmd == "discover":
        if "discover" in hooks:
            hooks["discover"]()
            telegram.send(chat, "Looking for topics now; suggestions arrive in a few minutes.")
        else:
            telegram.send(chat, "Discovery can't be started from here.")
    elif cmd == "restart":
        from episodes import runner
        ep = runner.latest_open()
        telegram.send(chat, runner.restart(ep["date"], now) if ep else "No episode yet.")
    elif cmd == "thumb":
        from episodes import runner
        telegram.send(chat, runner.retry_thumbnail())
    elif cmd == "fix":
        telegram.send(chat, fix(rest, hooks.get("fix"), chat))
    elif cmd == "stats":
        if hooks.get("stats"):
            hooks["stats"](chat)
            telegram.send(chat, "📊 Fetching the latest numbers from YouTube…")
        else:
            from services import analytics
            telegram.send(chat, analytics.report(analytics.stored(now), "OmniteK: the latest Shorts", now, days=7))
    elif cmd in ("script", "approve", "rewrite", "video", "redo"):
        from episodes import runner
        ep = runner.latest_open()
        if not ep:
            telegram.send(chat, "No episode yet.")
        elif cmd == "approve" and ep["status"] == "video_ready":
            telegram.send(chat, runner.approve_video(ep["date"], now=now))
        elif cmd == "approve":
            telegram.send(chat, runner.approve(ep["date"], now=now))
        elif cmd == "redo":
            telegram.send(chat, runner.redo_video(ep["date"]))
        elif cmd == "video":
            if not ep.get("video"):
                telegram.send(chat, f"Episode {ep['date']}: {ep['status'].replace('_', ' ')}. No video yet.")
            else:
                saved = store.path(f"episodes/{ep['date']}/preview.mp4")
                send_video_review(ep, saved.read_bytes() if saved.is_file() else None, chat=chat)
        elif cmd == "rewrite":
            telegram.send(chat, runner.rewrite(ep["date"], rest))
        else:
            script = store.read(f"episodes/{ep['date']}/script.json")
            if not script:
                telegram.send(chat, f"Episode {ep['date']}: {ep['status'].replace('_', ' ')}. No script yet.")
            else:
                send_script(ep, script, store.path(f"episodes/{ep['date']}/script.txt").read_text(encoding="utf-8"),
                            chat=chat)
    elif cmd == "status":
        telegram.send(chat, status_text(now))
    elif cmd == "settings":
        telegram.send(chat, "⚙️ Settings (/set <name> <value>, or /set <name> reset):\n\n"
                            + "\n".join(settings.describe()))
    elif cmd == "set":
        parts = rest.split()
        telegram.send(chat, apply_setting(parts[0].lower(), parts[1]) if len(parts) == 2
                      else "Usage: /set <name> <value>, or /set <name> reset. See /settings.")
    else:
        telegram.send(chat, "Unknown command. /help lists them.")


def script_message(ep: dict, script: dict | None) -> tuple[str, dict | None]:
    """The approval message for an episode (or its failure)."""
    if script is None:
        return (f"⚠️ Episode {ep['date']} ({ep['topic']['title']}) failed: {ep.get('error', 'unknown error')}\n"
                f"Attempt {ep.get('attempts', 1)}; it's retried automatically in an hour. /rewrite to retry now."), None
    if script.get("format") == "short":
        beats = script["beats"]
        lines = [f"📝 Short script ready: {script['title']}",
                 f"{len(beats)} beats · {script['words']} words · ~{script['est_seconds']} s · "
                 f"{sum(1 for b in beats if b.get('joke'))} jokes · {len(script['sources'])} sources",
                 "", "Opens with:"] + [f"  {b['say']}" for b in beats[:2]]
        if script.get("thumb"):
            lines += ["", f"🖼 Thumbnail: {script['thumb']['text']}"]
    else:
        lines = [f"📝 Script ready: {script['title']}",
                 f"{script['structure'].replace('_', ' ')} · {script['words']} words · ~{script['est_minutes']} min · "
                 f"{len(script['scenes'])} scenes · {len(script['sources'])} sources",
                 "", f"Hook: {script['hook']}", "", "Chapters:"]
        lines += [f"  {i}. {c}" for i, c in enumerate(script["chapters"], 1)]
    if script["issues"]:
        lines += ["", "⚠️ Check:"] + [f"  {i}" for i in script["issues"][:8]]
    if ep["status"] == "script_ready":
        lines.append(f"\nApprove, or it's approved automatically at {picker.clock(ep['deadline'])}. "
                     "The full script is in the file. /rewrite <note> to ask for changes.")
        buttons = telegram.keyboard([[("✅ Approve", f"sc|{ep['date']}|ok"), ("✏️ Rewrite", f"sc|{ep['date']}|re"),
                                      ("⏭ Skip", f"sc|{ep['date']}|x")]])
        return "\n".join(lines), buttons
    lines.append(f"\nStatus: {ep['status'].replace('_', ' ')}.")
    return "\n".join(lines), None


def send_script(ep: dict, script: dict | None, readable: str | None, chat: int | None = None) -> None:
    """Message + the full script as a file (used when a script is ready, and by /script)."""
    chat = chat or telegram.owner_id()
    if not chat:
        return
    text, buttons = script_message(ep, script)
    msg = telegram.send(chat, text, buttons)
    if readable:
        telegram.send_document(chat, f"omnitek-{ep['date']}-script.txt", readable.encode("utf-8"),
                               caption=script["title"] if script else "")
    if msg.get("message_id") and ep.get("status") == "script_ready":
        ep["message"] = {"chat_id": chat, "message_id": msg["message_id"]}
        store.write(f"episodes/{ep['date']}.json", ep)


def video_message(ep: dict) -> tuple[str, dict | None]:
    """The final-OK message for a finished video (or its failure)."""
    title = ep.get("title") or ep["topic"]["title"]
    if ep["status"] == "failed":
        return (f"⚠️ Video for {ep['date']} ({title}) failed: {ep.get('error', 'unknown error')}\n"
                f"Attempt {ep.get('attempts', 1)}; it's retried automatically in an hour. /redo to retry now."), None
    seconds = f" · {ep['video_seconds']:.0f} s" if ep.get("video_seconds") else ""
    if ep["status"] == "video_ready":
        text = (f"🎬 Video ready: {title}{seconds}\nPublish it, or it's approved automatically at "
                f"{picker.clock(ep['video_deadline'])}. ↻ makes a new voice-over and video from the same script.")
        if ep.get("video_note"):
            text += f"\n⚠️ {ep['video_note']}"
        buttons = telegram.keyboard([[("✅ Publish", f"vd|{ep['date']}|ok"), ("↻ Redo", f"vd|{ep['date']}|re"),
                                      ("⏭ Skip", f"vd|{ep['date']}|x")]])
        return text, buttons
    return f"🎬 {title}{seconds}\nStatus: {ep['status'].replace('_', ' ')}.", None


def fix(rest: str, start, chat: int) -> str:
    """/fix [sentences] [episode]: re-render part of a finished video (video/redo.py). `start(key, first, last,
    chat)` runs it in the cloud; the fixed video comes back here when it's done."""
    import re

    from episodes import runner
    from video import redo
    key = re.search(r"\d{4}-\d{2}-\d{2}(?:-\d+)?", rest)
    if key:
        ep = runner.episode(key.group(0))
        rest = rest.replace(key.group(0), "")
    else:
        made = [e for e in runner.all_episodes() if e.get("video")]
        ep = max(made, key=lambda e: e["date"]) if made else None
    if not ep or not ep.get("video"):
        return "No finished video to fix yet."
    script = store.read(f"episodes/{ep['date']}/script.json") or {}
    beats = script.get("beats") or []
    if not rest.strip():
        lines = [f"{i}. {b['say']}" for i, b in enumerate(beats, 1)]
        return (f"🔧 {script.get('title', ep['date'])} ({ep['date']}). Send /fix <n> or /fix <n-m> to re-render "
                "those sentences:\n\n" + "\n".join(lines))[:4000]
    try:
        first, last = redo.parse_sentences(rest, len(beats))
    except ValueError as exc:
        return f"/fix: {exc}"
    if not start:
        return "Fixing isn't available here."
    start(ep["date"], first, last, chat)
    what = f"sentence {first}" if first == last else f"sentences {first}-{last}"
    return (f"🔧 Re-rendering {what} of {script.get('title', ep['date'])} with today's fixes; the rest stays as it "
            "is. The fixed video comes here in about 5-10 minutes.")


def send_video_review(ep: dict, preview: bytes | None, chat: int | None = None) -> None:
    """The finished video (a small preview copy, phones play it inline) with Publish / Redo / Skip."""
    chat = chat or telegram.owner_id()
    if not chat:
        return
    text, buttons = video_message(ep)
    thumb = store.path(ep["thumb"]) if ep.get("thumb") and ep.get("status") != "failed" else None
    if thumb and thumb.is_file():                    # the custom thumbnail first, then the video with the buttons
        telegram.send_photo(chat, f"omnitek-{ep['date']}-thumb.jpg", thumb.read_bytes(), caption="🖼 Thumbnail")
    if preview:
        msg = telegram.send_video(chat, f"omnitek-{ep['date']}.mp4", preview, caption=text, buttons=buttons)
    else:
        msg = telegram.send(chat, text, buttons)
    if msg.get("message_id") and ep.get("status") == "video_ready":
        ep["video_message"] = {"chat_id": chat, "message_id": msg["message_id"]}
        store.write(f"episodes/{ep['date']}.json", ep)


def send_published(ep: dict) -> None:
    """The video went up (with its link), or the upload failed (retried automatically)."""
    title = ep.get("title") or ep["topic"]["title"]
    if ep.get("status") == "published":
        early = ep.get("thumb_early") == "set"
        later = (("\nCustom thumbnail set (checked again in about 30 minutes, once YouTube has processed the Short)."
                  if early else "\nThe custom thumbnail goes on in about 30 minutes, once YouTube has processed the Short.")
                 if ep.get("thumb_state") == "waiting" else "")
        telegram.tell_owner(f"📺 Published: {title}\n{ep['youtube_url']}{later}")
    else:
        telegram.tell_owner(f"⚠️ Upload of {ep['date']} ({title}) failed: {ep.get('error', 'unknown error')}\n"
                            f"Attempt {ep.get('attempts', 1)}; it's retried automatically in an hour.")


def _on_button(cq: dict, now: float) -> str:
    parts = (cq.get("data") or "").split("|")
    if len(parts) == 3 and parts[0] == "sc":
        return _on_script_button(cq, parts[1], parts[2], now)
    if len(parts) == 3 and parts[0] == "vd":
        return _on_video_button(cq, parts[1], parts[2], now)
    if len(parts) != 3 or parts[0] != "tp":
        return "Ignored."
    _, key, choice = parts
    result = picker.skip(key) if choice == "x" else picker.pick(key, int(choice), now=now) if choice.isdigit() else "Ignored."
    rec = picker.record(key)
    message = cq.get("message") or {}
    if rec and message.get("message_id"):            # replace the buttons with the outcome, so it can't be tapped twice
        telegram.edit(message["chat"]["id"], message["message_id"], *picker.suggestion_message(rec))
    return result


def _on_script_button(cq: dict, key: str, choice: str, now: float) -> str:
    from episodes import runner

    result = {"ok": lambda: runner.approve(key, now=now), "re": lambda: runner.rewrite(key),
              "x": lambda: runner.skip(key)}.get(choice, lambda: "Ignored.")()
    ep = runner.episode(key)
    message = cq.get("message") or {}
    if ep and message.get("message_id"):
        script = store.read(f"episodes/{key}/script.json")
        if script:
            telegram.edit(message["chat"]["id"], message["message_id"], *script_message(ep, script))
    return result


def _on_video_button(cq: dict, key: str, choice: str, now: float) -> str:
    from episodes import runner

    result = {"ok": lambda: runner.approve_video(key, now=now), "re": lambda: runner.redo_video(key),
              "x": lambda: runner.skip(key)}.get(choice, lambda: "Ignored.")()
    ep = runner.episode(key)
    message = cq.get("message") or {}
    if ep and message.get("message_id"):              # the outcome replaces the buttons, so it can't be tapped twice
        telegram.edit_caption(message["chat"]["id"], message["message_id"], video_message(ep)[0])
    return result


def apply_setting(name: str, value: str) -> str:
    try:
        now_value = settings.reset(name) if value.lower() in ("reset", "default") else settings.set_value(name, value)
    except ValueError as exc:
        return str(exc)
    return f"{name} = {now_value}"


def status_text(now: float) -> str:
    key = picker.day_key(now)
    rec = picker.record(key)
    lines = ["📊 OmniteK status"]
    if settings.get("paused") == "on":
        lines.append("⏸ Paused (/set paused off to resume).")
    if rec and rec.get("suggestions"):
        state = rec["status"].replace("_", " ")
        extra = f", auto-pick at {picker.clock(rec['deadline'])}" if rec["status"] == "suggested" else ""
        lines.append(f"Today: {state}{extra}.")
        if rec["status"] in ("picked", "auto_picked"):
            lines.append(f"Topic: {rec['suggestions'][rec['chosen']]['title']}")
    else:
        lines.append("Today: no suggestions.")
    made = picker.slots(key)
    if made:
        lines.append(f"Today's Shorts ({len(made)}; daily: {settings.get('shorts_per_day')}, "
                     f"cap: {settings.get('max_shorts_per_day')}):")
        lines += [f"  {ep['date']}: {(ep.get('title') or ep['topic']['title'])[:60]} ({ep['status'].replace('_', ' ')})"
                  for ep in made]
    day = datetime.fromtimestamp(now, picker.TZ)
    for ahead in range(1, 8):
        nxt = day + timedelta(days=ahead)
        if settings.is_publish_day(nxt.weekday()):
            lines.append(f"Next publishing day: {nxt.strftime('%a %d %b')}")
            break
    queued = store.read(picker.REQUESTS, default=[]) or []
    if queued:
        lines.append(f"Your queued topics: {len(queued)} (next: {queued[0]['title']})")
    lines.append(f"Covered so far: {len(picker.history())}")
    return "\n".join(lines)
