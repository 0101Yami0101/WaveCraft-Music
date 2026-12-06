import os
import signal
import subprocess
import time
from pathlib import Path

import psutil
import requests

from config import env_int as _env_int, env_str as _env_str


ACESTEP_DIR = _env_str("ACESTEP_DIR", str(Path.home() / "AceStep"))
ACESTEP_URL = _env_str("ACESTEP_URL", "http://127.0.0.1:7860")
ACESTEP_START_CMD = _env_str("ACESTEP_START_CMD", "uv run acestep-api --host 127.0.0.1 --port 7860")
# A cold start downloads the DiT + LM checkpoints (multi-GB) before the
# server reports ready, so this needs real headroom on the very first run —
# every run after that reuses whatever ACESTEP_DIR/checkpoints already has.
ACESTEP_START_TIMEOUT_SEC = _env_int("ACESTEP_START_TIMEOUT_SEC", 1800)


def is_acestep_running():
    """
    True once the REST API is not just listening, but has finished loading
    its models — `/health` can return 200 while `models_initialized` is
    still false, mid-startup.
    """
    try:
        resp = requests.get(f"{ACESTEP_URL}/health", timeout=5)
        if resp.status_code != 200:
            return False
        return bool(resp.json().get("data", {}).get("models_initialized"))
    except (requests.RequestException, ValueError):
        return False


def kill_process_tree(pid):
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                print(f"Killing child PID: {child.pid}")
                child.kill()
            except Exception:
                pass
        print(f"Killing parent PID: {pid}")
        parent.kill()
    except psutil.NoSuchProcess:
        pass


def kill_existing_acestep():
    print("Checking for existing AceStep processes...")
    for proc in psutil.process_iter(attrs=["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info["cmdline"]
            if not cmdline:
                continue
            cmd_str = " ".join(cmdline).lower()
            if "acestep" in cmd_str or "uv run acestep" in cmd_str:
                print(f"Found AceStep process (PID: {proc.pid})")
                kill_process_tree(proc.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue


def start_acestep():
    print("Starting AceStep server...")
    kill_existing_acestep()

    try:
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        cmd = ACESTEP_START_CMD.split()
        proc = subprocess.Popen(
            cmd,
            cwd=ACESTEP_DIR,
            creationflags=creation_flags,
            stdout=None,
            stderr=None,
        )
    except FileNotFoundError:
        raise RuntimeError("Failed to start AceStep. Ensure command in ACESTEP_START_CMD exists.")

    for elapsed in range(ACESTEP_START_TIMEOUT_SEC):
        if is_acestep_running():
            print(f"AceStep fully ready after {elapsed}s")
            return proc
        if elapsed and elapsed % 60 == 0:
            print(f"  ...still waiting on AceStep ({elapsed}s elapsed, likely downloading checkpoints)")
        time.sleep(1)

    print("AceStep failed to start, cleaning up...")
    stop_acestep(proc)
    raise RuntimeError("AceStep failed to start within timeout")


def stop_acestep(proc):
    print("Stopping AceStep...")
    if proc is None:
        print("No process to stop")
        return

    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.terminate()
        proc.wait(timeout=10)
        print("AceStep stopped gracefully")
    except subprocess.TimeoutExpired:
        print("Graceful stop failed, killing process tree...")
        kill_process_tree(proc.pid)
    except Exception as e:
        print(f"Error while stopping AceStep: {e}")
        kill_process_tree(proc.pid)

