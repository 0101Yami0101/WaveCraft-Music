"""Entrypoint. Pass a song request as an argument, or set SONG_REQUEST."""
import sys

from pipeline import init_pipeline

if __name__ == "__main__":
    init_pipeline(" ".join(sys.argv[1:]) or None)
