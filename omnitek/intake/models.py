"""
Rules for AI model weights (Hugging Face and similar).

About 95% of malicious models found on Hugging Face use Python's pickle
format (.bin, .pt, .pth, .ckpt, .pkl), which can run code the moment it's
loaded. Safetensors and GGUF are plain data and can't. So:

  - only safetensors / GGUF weight files are downloaded (allow_patterns below);
  - every model is pinned to an exact commit, so a later upload can't swap it;
  - trust_remote_code is never turned on;
  - models are downloaded once, while the cloud image is built, never at run time.

Use these when baking a model into an image:

    snapshot_download(repo, revision=PINNED_COMMIT, allow_patterns=SAFE_PATTERNS)
    refuse_unsafe(os.listdir(local_dir))
"""
from pathlib import PurePosixPath

SAFE_PATTERNS = [
    "*.safetensors", "*.gguf",
    "*.json", "*.txt", "*.model", "*.tiktoken", "*.md",      # configs, tokenizers, licences
]
UNSAFE_SUFFIXES = {".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".joblib", ".npy", ".npz",
                   ".h5", ".keras", ".py", ".sh", ".exe", ".dll", ".so", ".zip", ".tar", ".gz", ".7z"}


class UnsafeModel(Exception):
    pass


def unsafe_files(names) -> list[str]:
    return sorted(n for n in names if PurePosixPath(str(n)).suffix.lower() in UNSAFE_SUFFIXES)


def refuse_unsafe(names) -> None:
    bad = unsafe_files(names)
    if bad:
        raise UnsafeModel(f"refusing model files that can carry code: {', '.join(bad)}")


def check_pinned(revision: str | None) -> None:
    """A model must be pinned to a full commit hash, not a branch like 'main'."""
    if not revision or len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision.lower()):
        raise UnsafeModel(f"model revision must be a full 40-character commit hash, not {revision!r}")
