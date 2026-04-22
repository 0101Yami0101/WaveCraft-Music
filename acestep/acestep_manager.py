import subprocess
import time
import requests
import os
import signal
import psutil
import sys

ACESTEP_DIR = r"D:\CODE\Python\Projects\AceStep"
ACESTEP_URL = "http://127.0.0.1:7860"


def is_acestep_running():
    try:
        requests.get(ACESTEP_URL, timeout=2)
        return True
    except requests.RequestException:
        return False


def kill_process_tree(pid):
    """Kill a process and all its children"""
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)

        for child in children:
            try:
                print(f"🔪 Killing child PID: {child.pid}")
                child.kill()
            except Exception:
                pass

        print(f"💀 Killing parent PID: {pid}")
        parent.kill()

    except psutil.NoSuchProcess:
        pass


def kill_existing_acestep():
    print("🧹 Checking for existing AceStep processes...")

    for proc in psutil.process_iter(attrs=["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info["cmdline"]
            if not cmdline:
                continue

            cmd_str = " ".join(cmdline).lower()

            # Target only AceStep / uv run acestep processes
            if "acestep" in cmd_str or "uv run acestep" in cmd_str:
                print(f"⚠️ Found AceStep process (PID: {proc.pid})")
                kill_process_tree(proc.pid)

        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue


def start_acestep():
    print("🚀 Starting AceStep server...")

    kill_existing_acestep()

    try:
        # CREATE_NEW_PROCESS_GROUP is key for proper termination on Windows
        creation_flags = 0
        if os.name == "nt":
            creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP

        proc = subprocess.Popen(
            ["uv", "run", "acestep"],
            cwd=ACESTEP_DIR,
            creationflags=creation_flags,
            stdout=None,  # keep logs visible
            stderr=None
        )

    except FileNotFoundError:
        raise RuntimeError("❌ 'uv' not found. Make sure it is installed and in PATH.")

    # Wait until server is reachable
    max_wait = 120
    for i in range(max_wait):
        if is_acestep_running():
            print("✅ AceStep server responded")

            # Warmup buffer
            warmup_time = 10
            print(f"⏳ Waiting {warmup_time}s for model warm-up...")
            time.sleep(warmup_time)

            print("🔥 AceStep fully ready")
            return proc

        time.sleep(1)

    # Failed to start
    print("❌ AceStep failed to start, cleaning up...")
    stop_acestep(proc)
    raise RuntimeError("❌ AceStep failed to start within timeout")


def stop_acestep(proc):
    print("🛑 Stopping AceStep...")

    if proc is None:
        print("⚠️ No process to stop")
        return

    try:
        if os.name == "nt":
            # Send CTRL_BREAK to the whole process group
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.terminate()

        proc.wait(timeout=10)
        print("✅ AceStep stopped gracefully")

    except subprocess.TimeoutExpired:
        print("💀 Graceful stop failed, killing process tree...")
        kill_process_tree(proc.pid)

    except Exception as e:
        print(f"⚠️ Error while stopping AceStep: {e}")
        kill_process_tree(proc.pid)
        