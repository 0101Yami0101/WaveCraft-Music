"""
Art agent: the one-click version of local_art.py.

Windows runs this quietly, with no console, at logon, on unlock and every
hour while you're logged in. It asks Modal whether a song is waiting for
artwork. If none is, it exits without a trace. If one is, a small window
asks what to do:

    Go          make the artwork for the ticked songs. Every waiting song is
                listed, in the cloud's order (pinned with /next first, then
                newest or oldest per /order); the first is ticked by default,
                so Go with no changes is the automatic choice. Chrome opens
                (minimise it and carry on), ChatGPT draws the background and
                thumbnail, both are
                uploaded, the cloud's publish pass is started straight away
                (render, YouTube upload, Telegram link), and a last window
                says it's done. The PC isn't needed after that.
    Later       ask again in 2 hours.
    Not today   ask again tomorrow morning.

    python art_agent.py              # what the scheduled task runs
    python art_agent.py --now        # skip the question and start
    python art_agent.py --install    # register the scheduled task (no admin needed)
    python art_agent.py --uninstall  # remove it

What it may do is deliberately narrow, so it can't harm the PC: it runs as
you with no admin rights, opens no ports, talks only to your Modal app (and
ChatGPT, through the existing crawler), and never runs anything it
receives; the queue's scene text is only ever typed into ChatGPT. One copy
runs at a time. Everything it does is logged to data/logs/art_agent.log.

local_art.py is untouched and still there for anything hands-on: editing
prompts in Notepad, picking songs, uploading images by hand.
"""
import argparse
import ctypes
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from xml.sax.saxutils import escape

from config import DATA_DIR, env_int

BASE_DIR = Path(__file__).resolve().parent
TASK_NAME = "YTAuto art agent"
LOG_PATH = DATA_DIR / "logs" / "art_agent.log"
STATE_PATH = DATA_DIR / "art_agent_state.json"

LATER_SECONDS = 2 * 3600          # "Later", and the pause after a failed run
TOMORROW_HOUR = 6                 # "Not today" asks again from this hour tomorrow
LOG_MAX_BYTES = 1_000_000
SHOWN_IN_POPUP = 6
# How many songs the popup ticks by default (and --now does). One a day
# matches one song a day; tick more in the popup to clear a backlog.
ART_BATCH = max(1, env_int("YTAUTO_ART_BATCH", 1))


# ============================================================
# PLUMBING: log, single instance, state
# ============================================================

def _setup_log() -> None:
    """
    Under pythonw there is no console (sys.stdout is None), so everything,
    including the crawler's logging, goes to the log file instead.
    """
    if sys.stdout is not None and sys.stdout.isatty():
        return
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_MAX_BYTES:
        tail = LOG_PATH.read_bytes()[-LOG_MAX_BYTES // 5:]
        LOG_PATH.write_bytes(tail)
    stream = open(LOG_PATH, "a", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = stream
    print(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S} =====")


_mutex = None


def _first_instance() -> bool:
    """A named Windows mutex: False if another copy already holds it."""
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\YTAutoArtAgent")
    return ctypes.windll.kernel32.GetLastError() != 183      # ERROR_ALREADY_EXISTS


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def snooze_until(choice: str, now: dt.datetime) -> float:
    """When to ask again after `choice` ("later" or "skip")."""
    if choice == "skip":
        morning = dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time(TOMORROW_HOUR))
        return morning.timestamp()
    return (now + dt.timedelta(seconds=LATER_SECONDS)).timestamp()


# ============================================================
# WINDOWS: the question, and the closing message
# ============================================================

def ask(songs: list) -> tuple[str, list]:
    """
    ('go' | 'later' | 'skip', the songs ticked). Every waiting song is
    listed in the cloud's order (pinned first, then the `order` setting);
    the first ART_BATCH are ticked, so Go or Enter with no changes is the
    automatic choice. Closing the window counts as 'later'.
    """
    try:
        return _ask_tk(songs)
    except Exception:
        traceback.print_exc()
        return _ask_messagebox(songs)


def _label(s: dict) -> str:
    age_h = (time.time() - (s.get("created_at") or time.time())) / 3600
    pin = "   ← next (pinned)" if s.get("pinned") else ""     # plain arrow: Tk may not draw emoji
    return f"{s['song_name']}  ({s['genre']}, {age_h:.0f}h old){pin}"


def _summary(songs: list) -> tuple[str, str]:
    """Heading and a plain list, for the message-box fallback (no checkboxes there)."""
    n = len(songs)
    head = f"{n} song{'s' if n != 1 else ''} ready for artwork"
    lines = [("☑ " if i < ART_BATCH else "☐ ") + _label(s)
             for i, s in enumerate(songs[:SHOWN_IN_POPUP])]
    if n > SHOWN_IN_POPUP:
        lines.append(f"   …and {n - SHOWN_IN_POPUP} more (use /next on Telegram to bring one up)")
    return head, "\n".join(lines)


def _ask_tk(songs: list) -> tuple[str, list]:
    import tkinter as tk
    from tkinter import font

    shown = songs[:SHOWN_IN_POPUP]
    choice = {"value": "later"}
    root = tk.Tk()
    root.title("YTAuto")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    ticks = [tk.IntVar(root, value=1 if i < ART_BATCH else 0) for i in range(len(shown))]

    def pick(value):
        choice["value"] = value
        root.destroy()

    frame = tk.Frame(root, padx=22, pady=18)
    frame.pack()
    bold = font.nametofont("TkDefaultFont").copy()
    bold.configure(size=11, weight="bold")
    n = len(songs)
    tk.Label(frame, text=f"{n} song{'s' if n != 1 else ''} ready for artwork: tick the ones to do now",
             font=bold, anchor="w").pack(fill="x")

    rows = tk.Frame(frame, pady=8)
    rows.pack(fill="x")
    for s, var in zip(shown, ticks):
        tk.Checkbutton(rows, text=_label(s), variable=var, anchor="w",
                       command=lambda: refresh()).pack(fill="x")
    if n > SHOWN_IN_POPUP:
        tk.Label(rows, fg="#555", anchor="w",
                 text=f"…and {n - SHOWN_IN_POPUP} more (use /next on Telegram to bring one up)").pack(fill="x")

    tk.Label(frame, justify="left", anchor="w", fg="#555",
             text="Chrome will open: minimise it and carry on.\n"
                  "Each one publishes as soon as its artwork is uploaded.").pack(fill="x")

    buttons = tk.Frame(frame, pady=14)
    buttons.pack(fill="x")
    go = tk.Button(buttons, text="Go", width=12, default="active", command=lambda: pick("go"))
    go.pack(side="left")
    tk.Button(buttons, text="Later (2 h)", width=12, command=lambda: pick("later")).pack(side="left", padx=8)
    tk.Button(buttons, text="Not today", width=12, command=lambda: pick("skip")).pack(side="left")

    def refresh():
        go.configure(state="normal" if any(v.get() for v in ticks) else "disabled")

    refresh()
    root.protocol("WM_DELETE_WINDOW", lambda: pick("later"))
    root.bind("<Return>", lambda _e: pick("go") if any(v.get() for v in ticks) else None)
    root.bind("<Escape>", lambda _e: pick("later"))
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.lift()
    root.focus_force()
    go.focus_set()
    root.mainloop()
    return choice["value"], [s for s, var in zip(shown, ticks) if var.get()]


_MB_YESNOCANCEL, _MB_OK = 0x3, 0x0
_MB_ICONQUESTION, _MB_ICONINFO, _MB_ICONWARNING = 0x20, 0x40, 0x30
_MB_TOPMOST, _MB_SETFOREGROUND = 0x40000, 0x10000


def _ask_messagebox(songs: list) -> tuple[str, list]:
    """Fallback without checkboxes: Go does the ticked (default) ones."""
    head, lines = _summary(songs)
    text = f"{head}:\n\n{lines}\n\nYes = Go (the ticked ones)    No = Later (2 h)    Cancel = Not today"
    flags = _MB_YESNOCANCEL | _MB_ICONQUESTION | _MB_TOPMOST | _MB_SETFOREGROUND
    answer = ctypes.windll.user32.MessageBoxW(None, text, "YTAuto", flags)
    return {6: "go", 7: "later"}.get(answer, "skip"), songs[:ART_BATCH]


def notify(text: str, warning: bool = False) -> None:
    flags = _MB_OK | _MB_TOPMOST | _MB_SETFOREGROUND | (_MB_ICONWARNING if warning else _MB_ICONINFO)
    ctypes.windll.user32.MessageBoxW(None, text, "YTAuto", flags)


# ============================================================
# THE WORK
# ============================================================

def run_art(songs: list) -> tuple[list, list]:
    """Artwork for each song, oldest first. Returns (done, [(song, error)])."""
    import local_art

    done, failed = [], []
    for i, song in enumerate(songs, 1):
        print(f"[{i}/{len(songs)}] {song['song_name']} ({song['run_id']})")
        try:
            bg, thumb = local_art.make_art(song)
            local_art.upload_art(song["run_id"], bg, thumb)
            bg.unlink(missing_ok=True)
            thumb.unlink(missing_ok=True)
            done.append(song)
        except Exception as exc:
            traceback.print_exc()
            failed.append((song, exc))
    return done, failed


PUBLISH_WAIT_MINUTES = 45      # if another publish is running, the cloud waits this long for it


def trigger_publish() -> str | None:
    """
    Start the cloud's publish pass now instead of at its scheduled time.
    Returns None, or why it couldn't start (the scheduled pass still will).
    It is spawned, not awaited: rendering and uploading take a while, and
    the PC doesn't need to stay on for it.
    """
    try:
        import modal
        from local_art import APP_NAME

        modal.Function.from_name(APP_NAME, "publish_pass").spawn(wait_minutes=PUBLISH_WAIT_MINUTES)
        print("Publish pass started in the cloud.")
        return None
    except Exception as exc:
        traceback.print_exc()
        return str(exc)[:200]


def closing_message(done: list, failed: list, publish_error: str | None = None) -> str:
    parts = []
    if done:
        names = ", ".join(f"“{s['song_name']}”" for s in done)
        parts.append(f"Artwork uploaded for {names}.\nYou can close Chrome now.")
        if publish_error:
            parts.append(f"Couldn't start publishing right away ({publish_error}).\n"
                         "The daily scheduled publish will release it instead.")
        else:
            parts.append("Publishing has started in the cloud: it renders, uploads to YouTube, "
                         "and Telegram sends you the link when it's live. "
                         "Your PC can be switched off.")
    if failed:
        names = "\n".join(f"•  {s['song_name']}: {str(e)[:150]}" for s, e in failed)
        parts.append(f"These failed and will be offered again in 2 hours:\n{names}\n\nDetails: {LOG_PATH}")
    return "\n\n".join(parts)


def check_and_run(now: bool = False, ignore_snooze: bool = False) -> int:
    import local_art

    state = load_state()
    if not (now or ignore_snooze) and time.time() < state.get("snooze_until", 0):
        print(f"Snoozed until {dt.datetime.fromtimestamp(state['snooze_until']):%a %H:%M}.")
        return 0

    try:
        songs = local_art.fetch_queue()
    except Exception as exc:            # offline, Modal asleep, token missing: try next hour
        print(f"Could not reach the queue: {exc}")
        return 0
    if not songs:
        print("Nothing awaiting artwork.")
        return 0
    # Already in order from the cloud: pinned with /next first, then the
    # `order` setting (newest first by default). Held songs aren't sent.
    print(f"{len(songs)} awaiting artwork: {', '.join(s['song_name'] for s in songs)}")

    if now:
        chosen = songs[:ART_BATCH]
    else:
        choice, chosen = ask(songs)
        print(f"Answer: {choice}; ticked: {', '.join(s['song_name'] for s in chosen) or 'none'}")
        if choice != "go" or not chosen:
            state["snooze_until"] = snooze_until("skip" if choice == "skip" else "later", dt.datetime.now())
            save_state(state)
            return 0

    done, failed = run_art(chosen)
    publish_error = trigger_publish() if done else None
    state["snooze_until"] = snooze_until("later", dt.datetime.now()) if failed else 0
    state["last_run"] = {"at": time.time(), "done": [s["run_id"] for s in done],
                         "failed": [s["run_id"] for s, _ in failed]}
    save_state(state)
    print(f"Done: {len(done)} uploaded, {len(failed)} failed.")
    notify(closing_message(done, failed, publish_error), warning=bool(failed or publish_error))
    return 1 if failed else 0


# ============================================================
# SCHEDULED TASK
# ============================================================

def _pythonw() -> Path:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def task_xml(user: str, pythonw: Path, script: Path, workdir: Path) -> str:
    """
    The task: at logon, on unlock and hourly; as you, never elevated; one
    copy at a time; only with a network; killed if it somehow runs 3 hours.
    """
    u, cmd, arg, wd = (escape(str(v)) for v in (user, pythonw, f'"{script}"', workdir))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Asks whether to make artwork when a YTAuto song is waiting (art_agent.py).</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>{u}</UserId><Delay>PT2M</Delay></LogonTrigger>
    <SessionStateChangeTrigger><Enabled>true</Enabled><StateChange>SessionUnlock</StateChange><UserId>{u}</UserId><Delay>PT1M</Delay></SessionStateChangeTrigger>
    <TimeTrigger>
      <Enabled>true</Enabled>
      <StartBoundary>2026-01-01T00:05:00</StartBoundary>
      <Repetition><Interval>PT1H</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{u}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT3H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{cmd}</Command><Arguments>{arg}</Arguments><WorkingDirectory>{wd}</WorkingDirectory></Exec>
  </Actions>
</Task>
"""


def install() -> int:
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ['USERNAME']}".lstrip("\\")
    xml = task_xml(user, _pythonw(), Path(__file__).resolve(), BASE_DIR)
    with tempfile.NamedTemporaryFile("w", suffix=".xml", encoding="utf-16", delete=False) as f:
        f.write(xml)
    try:
        subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", f.name, "/F"], check=True)
    finally:
        os.unlink(f.name)
    print(f"Installed '{TASK_NAME}': checks at logon, on unlock and hourly.")
    return 0


def uninstall() -> int:
    subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], check=False)
    return 0


# ============================================================
# ENTRY
# ============================================================

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--now", action="store_true", help="skip the question and start")
    ap.add_argument("--install", action="store_true", help="register the scheduled task")
    ap.add_argument("--uninstall", action="store_true", help="remove the scheduled task")
    args = ap.parse_args()

    if args.install:
        return install()
    if args.uninstall:
        return uninstall()

    _setup_log()
    if not _first_instance():
        print("Another copy is already running.")
        return 0
    try:
        # Later / Not today only quiet the automatic checks (the scheduled
        # task runs with no console). Running it yourself always asks.
        by_hand = sys.stdin is not None and sys.stdin.isatty()
        return check_and_run(now=args.now, ignore_snooze=by_hand)
    except Exception:
        traceback.print_exc()
        notify(f"The art agent hit an error. Details: {LOG_PATH}", warning=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
