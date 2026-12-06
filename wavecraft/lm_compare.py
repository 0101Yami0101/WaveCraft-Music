"""
Fetch the A/B test renders so you can actually listen to them.

    modal run modal_app.py --action lmtest     # render on Modal
    python lm_compare.py --fetch               # pull both down

Both files are the same song — same caption, lyrics, bpm, key and canvas —
rendered by different 5Hz LM checkpoints, so any difference you hear is the
LM's composition, not a different song.
"""
import argparse
import sys
from pathlib import Path

from config import SHARED_DIR, ensure_dirs, env_str

APP_NAME = env_str("YTAUTO_MODAL_APP", "ytauto")


def fetch(dest: Path) -> list[Path]:
    import modal

    volume = modal.Volume.from_name(f"{APP_NAME}-data")
    ensure_dirs()
    dest.mkdir(parents=True, exist_ok=True)

    got = []
    for entry in volume.listdir("handoff"):
        name = Path(entry.path).name
        if not name.startswith("lmtest-"):
            continue
        out = dest / name
        with open(out, "wb") as fh:
            for chunk in volume.read_file(entry.path):
                fh.write(chunk)
        size_mb = out.stat().st_size / 1024 / 1024
        print(f"  {name}  ({size_mb:.1f} MB)  -> {out}")
        got.append(out)
    return got


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="download the renders")
    ap.add_argument("--dest", default=str(SHARED_DIR / "lmtest"), help="where to put them")
    args = ap.parse_args()

    if not args.fetch:
        ap.print_help()
        return 0

    files = fetch(Path(args.dest))
    if not files:
        print("Nothing found — run:  modal run modal_app.py --action lmtest")
        return 1
    print(f"\n{len(files)} file(s) in {args.dest} — listen and pick a winner.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
