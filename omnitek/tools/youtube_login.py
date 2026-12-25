"""
One-time YouTube sign-in for the OmniteK channel. Run it on your PC (it opens a browser):

    cd omnitek
    ..\\wavecraft\\venv\\Scripts\\python.exe tools\\youtube_login.py

It reuses WaveCraft's Google login app (wavecraft/upload/client_secrets.json), so there's no new Google Cloud
setup, and WaveCraft's Python (which already has Google's sign-in library), so nothing is installed.
When Google asks, choose the account and the OmniteK channel (not WaveCraft). If it warns the app isn't
verified: Advanced -> continue (it's your own project).

The token goes straight into the Modal secret "omnitek-youtube" (as OMNITEK_SECRET_YOUTUBE_TOKEN_JSON, picked up
by modal_app._own_secrets); it is never printed or written to disk.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAIN = os.path.join(ROOT, "..", "..", "YTAuto")                  # the main checkout (a worktree has no venv/wavecraft)
CLIENT = next((p for p in (os.path.join(ROOT, "..", "wavecraft", "upload", "client_secrets.json"),
                           os.path.join(MAIN, "wavecraft", "upload", "client_secrets.json")) if os.path.isfile(p)),
              os.path.join(ROOT, "..", "wavecraft", "upload", "client_secrets.json"))
MODAL = next((p for p in (os.path.join(ROOT, "venv", "Scripts", "modal.exe"),
                          os.path.join(MAIN, "omnitek", "venv", "Scripts", "modal.exe")) if os.path.isfile(p)),
             os.path.join(ROOT, "venv", "Scripts", "modal.exe"))
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",            # upload videos
    "https://www.googleapis.com/auth/youtube.readonly",          # check the channel name; later, read comments/stats
    "https://www.googleapis.com/auth/yt-analytics.readonly",     # later: which Shorts perform (analytics phase)
]
NS = os.environ.get("OMNITEK_NS", "")                            # the moved workspace's names (yami-*), if set
SECRET = f"{NS}-youtube" if NS else "omnitek-youtube"


def main() -> int:
    import requests
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not os.path.isfile(CLIENT):
        print(f"WaveCraft's login app settings weren't found at {CLIENT}")
        return 1
    flow = InstalledAppFlow.from_client_secrets_file(CLIENT, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent",
                                  authorization_prompt_message="A browser window opens: sign in and choose the OmniteK channel.")
    if not creds.refresh_token:
        print("Google didn't return a long-lived login (refresh token). Run this again.")
        return 1
    me = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {creds.token}"}, timeout=30).json()
    channels = [c["snippet"]["title"] for c in me.get("items", [])]
    if not channels:
        print(f"That login has no YouTube channel ({me.get('error', {}).get('message', 'no channel')}). Run again and pick the channel.")
        return 1
    print(f"Signed in to the channel: {channels[0]}")
    if input("Use this channel for OmniteK uploads? [y/N] ").strip().lower() != "y":
        print("Nothing saved. Run again and pick the OmniteK channel.")
        return 1
    token = creds.to_json()
    json.loads(token)                                             # it's valid JSON before it's stored
    done = subprocess.run([MODAL, "secret", "create", SECRET, "--force", f"OMNITEK_SECRET_YOUTUBE_TOKEN_JSON={token}"] + ([f"OMNITEK_NS={NS}"] if NS else []),
                          capture_output=True, text=True)
    if done.returncode != 0:
        print("Couldn't save it to Modal: " + (done.stderr or done.stdout).replace(token, "***")[-300:])
        return 1
    print(f"Saved to the Modal secret '{SECRET}'. OmniteK can now upload to {channels[0]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
