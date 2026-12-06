"""
Narration with Kokoro (open model, Apache 2.0), via its ONNX build.

Why the ONNX build: the official Kokoro weights are PyTorch pickle files,
which can carry code and so fail our model rules (intake/models.py). The
ONNX model is plain data, and the voice pack is a NumPy archive loaded with
pickle disabled. Both files are pinned by SHA-256 and checked when the
cloud image is built (verify_model_files), so a swapped file fails the build.

    wavs = speak_scenes(script, voice="af_heart")   # scene id -> WAV bytes
"""
import hashlib
import io
from pathlib import Path

MODEL_DIR = Path("/models/kokoro")
MODEL_FILES = {
    # file: (download URL, SHA-256), pinned from the first build (2026-11-30).
    "kokoro-v1.0.onnx": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
                         "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    "voices-v1.0.bin": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
                        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
SAMPLE_RATE = 24000
DEFAULT_VOICE = "am_michael"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_model_files(folder: Path = MODEL_DIR) -> dict:
    """Each file's hash; raises if a pinned hash doesn't match."""
    found = {}
    for name, (_, pinned) in MODEL_FILES.items():
        digest = sha256(folder / name)
        if pinned and digest != pinned:
            raise RuntimeError(f"{name} doesn't match its pinned SHA-256 (got {digest}); refusing to use it")
        found[name] = digest
    return found


_engine = None


def engine():
    global _engine
    if _engine is None:
        from kokoro_onnx import Kokoro

        # kokoro_onnx reads the voice pack with numpy.load, whose default is
        # allow_pickle=False: a tampered voice file can't smuggle in code.
        _engine = Kokoro(str(MODEL_DIR / "kokoro-v1.0.onnx"), str(MODEL_DIR / "voices-v1.0.bin"))
    return _engine


def to_wav(samples, rate: int) -> bytes:
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def speak(text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[bytes, float]:
    """(WAV bytes, seconds) for one piece of narration."""
    samples, rate = engine().create(text, voice=voice, speed=speed, lang="en-us")
    return to_wav(samples, rate), len(samples) / rate


def speak_scenes(script: dict, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[dict, dict]:
    """({scene id: WAV bytes}, {scene id: seconds})."""
    wavs, durations = {}, {}
    for s in script["scenes"]:
        wavs[s["id"]], durations[s["id"]] = speak(s["narration"], voice, speed)
    return wavs, durations
