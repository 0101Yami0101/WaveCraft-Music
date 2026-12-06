import json
import os
import time

from config import DATA_DIR

# Lives under DATA_DIR so that pointing YTAUTO_DATA_DIR at a mounted volume
# makes an interrupted cloud run resumable on the next invocation.
CHECKPOINT_DIR = os.path.join(str(DATA_DIR), "checkpoints")


class CheckpointManager:
    """
    Tracks pipeline progress so interrupted runs can resume from the last
    completed step instead of starting over.

    When `enabled=False`, all methods are no-ops and `is_done()` always
    returns False — the pipeline behaves as if checkpoints don't exist.
    """

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.state: dict = {"steps": {}}
        self._path: str | None = None

        if enabled:
            os.makedirs(CHECKPOINT_DIR, exist_ok=True)

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def find_latest(self) -> tuple[str | None, dict | None]:
        """
        Return (run_id, state) for the most recently modified incomplete
        checkpoint, or (None, None) if none exist.
        """
        if not self.enabled or not os.path.exists(CHECKPOINT_DIR):
            return None, None

        candidates = []
        for fname in os.listdir(CHECKPOINT_DIR):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(CHECKPOINT_DIR, fname)
            try:
                with open(path) as f:
                    state = json.load(f)
                if not state.get("completed", False):
                    candidates.append((path, state))
            except Exception:
                pass

        if not candidates:
            return None, None

        candidates.sort(key=lambda x: os.path.getmtime(x[0]), reverse=True)
        _, state = candidates[0]
        return state.get("run_id"), state

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def load(self, run_id: str) -> bool:
        """Load an existing checkpoint. Returns True if file was found."""
        if not self.enabled:
            return False
        self._path = os.path.join(CHECKPOINT_DIR, f"{run_id}.json")
        if os.path.exists(self._path):
            with open(self._path) as f:
                self.state = json.load(f)
            print(f"📂 Checkpoint loaded for run: {run_id}")
            return True
        self.state = {"run_id": run_id, "completed": False, "steps": {}}
        return False

    def new(self, run_id: str) -> None:
        """Initialise a fresh checkpoint for a new run."""
        if not self.enabled:
            return
        self._path = os.path.join(CHECKPOINT_DIR, f"{run_id}.json")
        self.state = {
            "run_id": run_id,
            "completed": False,
            "steps": {},
            "created_at": time.time(),
        }
        self._write()

    # ------------------------------------------------------------------
    # Step tracking
    # ------------------------------------------------------------------

    def is_done(self, step: str) -> bool:
        """Return True if the step has been marked as completed."""
        return self.state.get("steps", {}).get(step, {}).get("done", False)

    def save(self, step: str, data: dict | None = None) -> None:
        """Mark a step as completed and persist its output data."""
        if not self.enabled:
            return
        self.state.setdefault("steps", {})[step] = {
            "done": True,
            "timestamp": time.time(),
            "data": data or {},
        }
        self._write()
        print(f"💾 Checkpoint saved: {step}")

    def get(self, step: str) -> dict:
        """Retrieve saved output data for a completed step."""
        return self.state.get("steps", {}).get(step, {}).get("data", {})

    # ------------------------------------------------------------------
    # Completion & cleanup
    # ------------------------------------------------------------------

    def complete(self) -> None:
        """Mark the entire pipeline run as successfully completed."""
        if not self.enabled:
            return
        self.state["completed"] = True
        self.state["completed_at"] = time.time()
        self._write()

    def delete(self) -> None:
        """Remove the checkpoint file from disk."""
        if self._path and os.path.exists(self._path):
            os.remove(self._path)
            print(f"🗑️  Checkpoint file removed")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _write(self) -> None:
        if not self.enabled or not self._path:
            return
        with open(self._path, "w") as f:
            json.dump(self.state, f, indent=2)
