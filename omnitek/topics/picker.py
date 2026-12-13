"""
The topic picker: one record per publishing day, moving through

    suggested --(you pick)--> picked
              --(deadline)--> auto_picked      (the top suggestion)
              --(you skip)--> skipped
    (or "empty" when nothing good turned up)

A picked topic becomes an episode record (episodes/<day>.json) that Phase 2
(research and script) takes from there. Topics you ask for with /topic are
queued: the next publishing day suggests yours first, and it's what gets
auto-picked if you don't choose. /run starts a queued one today, right away,
with no topic search (run_queued).

Nothing here knows about Telegram; `notify(text, buttons)` is passed in.
"""
import time
from datetime import datetime, timedelta, timezone

from config import env_int
from services import settings, store

TZ = timezone(timedelta(minutes=env_int("OMNITEK_TZ_OFFSET_MIN", 330)))      # your clock (IST by default)
HISTORY = "topics/history.json"
REQUESTS = "topics/requested.json"
OPEN = ("suggested",)
DONE = ("picked", "auto_picked", "skipped", "empty")


def day_key(now: float) -> str:
    return datetime.fromtimestamp(now, TZ).strftime("%Y-%m-%d")


def clock(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%a %H:%M")


def _day(key: str) -> str:
    return f"topics/days/{key}.json"


def record(key: str) -> dict | None:
    return store.read(_day(key))


def history() -> list[str]:
    return [h["title"] for h in store.read(HISTORY, default=[]) or []]


def request_topic(idea: str, now: float | None = None, topic: dict | None = None) -> int:
    """Queue a topic for a later day: your own idea, or a suggestion you picked (`topic`, kept whole so its
    research links come along). Returns its place in line."""
    idea = " ".join(idea.split())[:200]
    queue = store.read(REQUESTS, default=[]) or []
    entry = {"title": idea, "at": now or time.time()}
    if topic:
        entry["topic"] = {**topic, "requested": True}
    queue.append(entry)
    store.write(REQUESTS, queue[-10:])
    return len(queue[-10:])


def _requested(title: str) -> dict:
    return {"title": title, "pitch": "Your requested topic.", "why_now": "You asked for it.",
            "score": 99.0, "scores": {}, "sources": [], "requested": True}


def _today_taken(key: str) -> dict | None:
    """Today's episode, if one is already being made or done (a skipped one frees the day)."""
    ep = store.read(f"episodes/{key}.json")
    return ep if ep and ep.get("status") not in ("skipped",) else None


def slots(date: str) -> list[dict]:
    """Every Short started for a day (skipped ones don't count): the day's own episode (key = the date) and any
    extra ones (date-2, date-3...), owner 2026-12-06: "manually run more than the default"."""
    out = []
    for k in [date] + [f"{date}-{i}" for i in range(2, 10)]:
        ep = store.read(f"episodes/{k}.json")
        if ep and ep.get("status") != "skipped":
            out.append(ep)
    return out


def free_slot(date: str) -> str | None:
    """The episode key the day's next Short goes to, or None once the day's safety cap is reached."""
    if len(slots(date)) >= settings.get("max_shorts_per_day"):
        return None
    if not _today_taken(date):
        return date
    for i in range(2, 10):
        ep = store.read(f"episodes/{date}-{i}.json")
        if not ep or ep.get("status") == "skipped":
            return f"{date}-{i}"
    return None


def _start(key: str, chosen: dict, now: float, by: str = "you") -> None:
    """Make a Short about `chosen` under episode `key` (production starts at the next check, or at once from chat)."""
    past = store.read(HISTORY, default=[]) or []
    past.append({"title": chosen["title"], "date": key})
    store.write(HISTORY, past[-500:])
    store.write(f"episodes/{key}.json", {"date": key, "status": "topic_picked", "topic": chosen, "picked_by": by,
                                         "picked_at": now})


def _cap_text(date: str) -> str:
    return (f"Today already has {len(slots(date))} Short(s), the daily cap. /set max_shorts_per_day <n> to allow more; "
            "the topic stays queued.")


def queued() -> list[str]:
    """The queued topics' titles, first in line first (/queue)."""
    return [q["title"] for q in store.read(REQUESTS, default=[]) or []]


def unqueue(n: int) -> str:
    """/unqueue <n>: take topic n off the queue."""
    queue = store.read(REQUESTS, default=[]) or []
    if not 1 <= n <= len(queue):
        return f"Pick a number from 1 to {len(queue)} (see /queue)." if queue else "Nothing queued."
    gone = queue.pop(n - 1)
    store.write(REQUESTS, queue)
    return f"Removed: {gone['title']}"


def clear_queue() -> str:
    """/clearqueue: empty the queue."""
    n = len(store.read(REQUESTS, default=[]) or [])
    store.write(REQUESTS, [])
    return f"Queue cleared ({n} topic{'s' if n != 1 else ''} removed)." if n else "The queue was already empty."


def to_top(n: int) -> str:
    """/top <n>: move topic n to the front of the queue (next to be made)."""
    queue = store.read(REQUESTS, default=[]) or []
    if not 1 <= n <= len(queue):
        return f"Pick a number from 1 to {len(queue)} (see /queue)." if queue else "Nothing queued."
    queue.insert(0, queue.pop(n - 1))
    store.write(REQUESTS, queue)
    return f"Now first in line: {queue[0]['title']}"


def start_now(chosen: dict, now: float) -> str | None:
    """Start `chosen` as today's next Short. Returns its episode key, or None when the day's cap is reached. As the
    day's first Short it also settles the day's topic choice; an extra one leaves that as it is."""
    key = day_key(now)
    slot = free_slot(key)
    if slot is None:
        return None
    if slot == key:
        rec = record(key) or {"date": key, "suggestions": [], "report": {}, "candidates": 0, "error": ""}
        rec.update(status="picked", chosen=0, picked_at=now, suggestions=[chosen] + [s for s in rec.get("suggestions", [])
                                                                                  if not s.get("requested")])
        store.write(_day(key), rec)
    _start(slot, chosen, now)
    return slot


def run_queued(n: int = 1, now: float | None = None) -> str:
    """/run [n]: make a Short from queued topic n (default the top one) right now, with no topic search. It's taken
    off the queue. If today already has its Short, this one is an extra Short today (date-2, date-3...), up to the
    max_shorts_per_day cap."""
    now = time.time() if now is None else now
    key = day_key(now)
    queue = store.read(REQUESTS, default=[]) or []
    if not queue:
        return "Nothing queued. Add a topic with /topic <idea>, then /run."
    if not 1 <= n <= len(queue):
        return f"Pick a number from 1 to {len(queue)} (see /queue)."
    if free_slot(key) is None:
        return _cap_text(key)
    idea = queue[n - 1]["title"]
    chosen = queue[n - 1].get("topic") or _requested(idea)
    store.write(REQUESTS, queue[:n - 1] + queue[n:])
    slot = start_now(chosen, now)
    if slot != key:
        return (f"▶️ Starting now (Short #{len(slots(key))} today): {idea}\nResearch and script take about 10 "
                "minutes; the script comes here for your OK. /status shows where it's at.")
    return (f"▶️ Starting now: {idea}\nResearch and script take about 10 minutes; the script comes here "
            "for your OK. /status shows where it's at.")


def _take_request() -> dict | None:
    queue = store.read(REQUESTS, default=[]) or []
    if not queue:
        return None
    first, rest = queue[0], queue[1:]
    store.write(REQUESTS, rest)
    return first.get("topic") or _requested(first["title"])


def discover(fetch, now: float | None = None, notify=None, chat_json=None, force: bool = False) -> dict:
    """
    The daily run: on a publishing day, collect candidates, score them, save
    the day's suggestions and send them. Returns the day's record (or a
    {"skipped": reason} note). `force` runs on a non-publishing day too.
    """
    from topics import scoring
    from topics.sources import collect_all

    now = time.time() if now is None else now
    key = day_key(now)
    if settings.get("paused") == "on":
        return {"skipped": "paused"}
    if not force and not settings.is_publish_day(datetime.fromtimestamp(now, TZ).weekday()):
        return {"skipped": "not a publishing day"}
    existing = record(key)
    if existing and existing.get("status") in OPEN + DONE and not force:
        return existing
    browse = force and bool(_today_taken(key))     # today's Short is already made: these are ideas for later
    if browse:
        key = f"{key}-more"

    requested = None if browse else _take_request()
    candidates, report = collect_all(fetch, now)
    wanted = settings.get("suggestions") - (1 if requested else 0)
    error = ""
    try:
        found = scoring.score([c.as_dict() for c in candidates], history(), wanted, chat_json=chat_json) if wanted else []
    except Exception as exc:
        found, error = [], f"{type(exc).__name__}: {exc}"[:300]
    suggestions = ([requested] if requested else []) + found

    rec = {
        "date": key.removesuffix("-more"),
        "key": key,
        "status": "suggested" if suggestions else "empty",
        "suggested_at": now,
        "suggestions": suggestions,
        "report": report,
        "candidates": len(candidates),
        "error": error,
    }
    if browse:
        rec["browse"] = True                       # no deadline: nothing is picked automatically from these
    else:
        rec["deadline"] = now + settings.get("topic_pick_hours") * 3600
    store.write(_day(key), rec)

    if not suggestions:
        if notify:
            notify(f"No topic today: {error or 'nothing explainable turned up'}.\n"
                   "Send /topic <idea> to queue one, or /discover to try again.", None)
        return rec
    if settings.get("topic_pick_hours") == 0 and not browse:
        pick(key, 0, by="auto", now=now)
        rec = record(key)
    if notify:
        msg = notify(*suggestion_message(rec))
        if msg and msg.get("message_id"):
            rec["message"] = {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"]}
            store.write(_day(key), rec)
    return rec


def suggestion_message(rec: dict) -> tuple[str, dict | None]:
    """The Telegram text and buttons for a day's record."""
    from services.telegram import keyboard

    day = datetime.strptime(rec['date'], '%Y-%m-%d').strftime('%a %d %b')
    lines = [f"💡 More topic ideas ({day}: today's Short is already made, so a pick is queued for a later day)"
             if rec.get("browse") else f"🧠 OmniteK topics for {day}"]
    for i, s in enumerate(rec["suggestions"], 1):
        tag = " 📥 queued" if s.get("queued") else " (your request)" if s.get("requested") else f"  [{s['score']:.1f}]"
        lines.append(f"\n{i}. {s['title']}{tag}\n   {s['pitch']}")
        if s.get("why_now") and not s.get("requested"):
            lines.append(f"   Why now: {s['why_now']}")
    status = rec["status"]
    key = rec.get("key", rec["date"])
    if status == "suggested" and rec.get("browse"):
        lines.append("\nTap a number to queue it (/queue shows the line, /run makes #1 now when today's slot is free).")
        return "\n".join(lines), keyboard([[(str(i), f"tp|{key}|{i - 1}") for i in range(1, len(rec["suggestions"]) + 1)]])
    if status == "suggested":
        lines.append(f"\nPick one, or #1 is taken automatically at {clock(rec['deadline'])}.")
        buttons = keyboard([[(str(i), f"tp|{key}|{i - 1}") for i in range(1, len(rec["suggestions"]) + 1)],
                            [("Skip today", f"tp|{key}|x")]])
        return "\n".join(lines), buttons
    if status in ("picked", "auto_picked"):
        chosen = rec["suggestions"][rec["chosen"]]
        how = "you picked" if status == "picked" else "picked automatically"
        lines.append(f"\n✅ {chosen['title']} ({how}). Research and script come next.")
    elif status == "skipped":
        lines.append("\n⏭ Skipped today.")
    return "\n".join(lines), None


def pick(key: str, idx: int, by: str = "you", now: float | None = None) -> str:
    now = time.time() if now is None else now
    rec = record(key)
    if not rec:
        return "There are no topics for that day."
    if rec["status"] != "suggested":
        return f"Already decided: {rec['status'].replace('_', ' ')}."
    if not 0 <= idx < len(rec["suggestions"]):
        return f"Pick a number from 1 to {len(rec['suggestions'])}."
    chosen = rec["suggestions"][idx]
    if rec.get("browse") or _today_taken(rec["date"]):   # never replaces a Short already being made: it's queued
        if chosen.get("queued"):
            return f"Already queued: {chosen['title']}"
        place = request_topic(chosen["title"], now, topic=chosen)
        chosen["queued"] = True
        store.write(_day(rec.get("key", key)), rec)
        return f"📥 Queued (#{place} in line): {chosen['title']}"
    rec.update(status="picked" if by == "you" else "auto_picked", chosen=idx, picked_at=now)
    _start(key, chosen, now, by)
    # shorts_per_day > 1: the day's other Shorts start too, queued topics first, then the next best suggestions
    extra = []
    wanted = settings.get("shorts_per_day") - 1
    spare = [s for j, s in enumerate(rec["suggestions"]) if j != idx and not s.get("queued")]
    spare.sort(key=lambda s: not s.get("requested"))           # your own idea first, then the best suggestions
    while len(extra) < wanted:
        slot = free_slot(key)
        if slot is None:                                          # the day's safety cap
            break
        topic = _take_request() or (spare.pop(0) if spare else None)
        if topic is None:
            break
        _start(slot, topic, now, "auto")
        extra.append(topic["title"])
    if extra:
        rec["extras"] = extra
    store.write(_day(key), rec)
    more = f"\n➕ Also today: {'; '.join(extra)}" if extra else ""
    return f"✅ {chosen['title']}{more}"


def skip(key: str) -> str:
    rec = record(key)
    if not rec or rec["status"] != "suggested":
        return "Nothing to skip."
    rec["status"] = "skipped"
    store.write(_day(key), rec)
    return "Skipped today."


def tick(now: float | None = None, edit=None) -> list[str]:
    """Auto-pick every open day whose deadline has passed. Returns what it did."""
    now = time.time() if now is None else now
    done = []
    for p in store.listing("topics/days"):
        rec = store.read(f"topics/days/{p.name}")
        if not rec or rec.get("status") != "suggested" or now < rec.get("deadline", now + 1):
            continue
        result = pick(rec["date"], 0, by="auto", now=now)
        done.append(f"{rec['date']}: auto-picked {result}")
        if edit and rec.get("message"):
            edit(rec["message"]["chat_id"], rec["message"]["message_id"], *suggestion_message(record(rec["date"])))
    return done
