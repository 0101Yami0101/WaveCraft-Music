"""
The speech recogniser used to find exactly when each word was spoken, so a take
of several sentences is cut between the right words (2026-12-04: cutting at the
nearest pause split "Congrats, | humanity").

Whisper base.en (OpenAI, Apache 2.0, ungated): safetensors only (the repo's
pytorch_model.bin / tf_model.h5 are excluded by intake.models.SAFE_PATTERNS),
pinned to a commit, baked into the image at build time, loaded offline.
Kept in its own file (and its own image step) so it never invalidates the
cached Qwen voice models.
"""

ALIGNER = ("openai/whisper-base.en", "911407f4214e0e1d82085af863093ec0b66f9cd6")   # checked 2026-12-04
ALIGNER_DIR = "/models/aligner"


def download():
    """Image build step: the pinned recogniser, safe files only."""
    from pathlib import Path

    from huggingface_hub import snapshot_download

    from intake.models import SAFE_PATTERNS, check_pinned, refuse_unsafe

    repo, rev = ALIGNER
    check_pinned(rev)
    path = snapshot_download(repo, revision=rev, allow_patterns=SAFE_PATTERNS, local_dir=ALIGNER_DIR)
    refuse_unsafe([str(p.relative_to(path)) for p in Path(path).rglob("*") if p.is_file()])
