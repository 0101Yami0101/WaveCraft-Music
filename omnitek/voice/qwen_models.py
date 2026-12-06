"""
The Qwen3-TTS model files: which repos, pinned where, downloaded how.

Kept apart from voice/qwen.py on purpose: the narrator image downloads the
models at build time from THIS file only, so everyday changes to the voice
code don't throw away the cached models (each re-download took 10-35 min).

Safety: safetensors only (checked 2026-12-01), pinned to exact commits,
ungated, baked into the image and loaded offline. No pickle files, no
trust_remote_code.
"""

REPOS = {
    "custom": ("Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", "0c0e3051f131929182e2c023b9537f8b1c68adfe"),
    "design": ("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "5ecdb67327fd37bb2e042aab12ff7391903235d3"),
    "base": ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", "fd4b254389122332181a7c3db7f27e918eec64e3"),
}
MODEL_DIR = "/models/qwen3tts"


def download():
    """Image build step: the three pinned repos, safe files only."""
    from pathlib import Path

    from huggingface_hub import snapshot_download

    from intake.models import SAFE_PATTERNS, check_pinned, refuse_unsafe

    for name, (repo, rev) in REPOS.items():
        check_pinned(rev)
        path = snapshot_download(repo, revision=rev, allow_patterns=SAFE_PATTERNS, local_dir=f"{MODEL_DIR}/{name}")
        refuse_unsafe([str(p.relative_to(path)) for p in Path(path).rglob("*") if p.is_file()])
