"""
YouTube upload.

Credentials resolve in this order:

  1. YOUTUBE_TOKEN_JSON — the authorized-user JSON, held as a Modal or
     Actions secret. This is the cloud path.
  2. upload/token.json  — the same JSON on disk.
  3. upload/client_secrets.json — runs the interactive consent flow, then
     writes token.json. Workstation first-run only.

The old token.pickle is still read if present, but pickled credentials do
not survive a google-auth upgrade and cannot be held in a secret, so
anything it loads is migrated to JSON on the next run.

To mint credentials for the cloud, run this module directly:

    python -m upload.upload_vid --auth

and paste the JSON it prints into the YOUTUBE_TOKEN_JSON secret.
"""
import io
import json
import os
import pickle
import sys

import google_auth_oauthlib.flow
import googleapiclient.discovery
import googleapiclient.http
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from PIL import Image

from config import env_bool, env_str

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLIENT_SECRETS_PATH = os.path.join(BASE_DIR, "client_secrets.json")
TOKEN_JSON_PATH = os.path.join(BASE_DIR, "token.json")
TOKEN_PICKLE_PATH = os.path.join(BASE_DIR, "token.pickle")

PRIVACY_STATUS = env_str("YOUTUBE_PRIVACY_STATUS", "public")
CATEGORY_ID = env_str("YOUTUBE_CATEGORY_ID", "10")          # 10 = Music
MADE_FOR_KIDS = env_bool("YOUTUBE_MADE_FOR_KIDS", False)

_THUMB_MAX_BYTES = 2 * 1024 * 1024


# ============================================================
# CREDENTIALS
# ============================================================

def _load_credentials() -> Credentials:
    """Return usable credentials, refreshing them if they have expired."""
    creds = None

    token_env = os.getenv("YOUTUBE_TOKEN_JSON")
    if token_env and token_env.strip():
        creds = Credentials.from_authorized_user_info(json.loads(token_env), SCOPES)
    elif os.path.exists(TOKEN_JSON_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_JSON_PATH, SCOPES)
    elif os.path.exists(TOKEN_PICKLE_PATH):
        # Legacy store — load once, then persist as JSON and move on.
        with open(TOKEN_PICKLE_PATH, "rb") as fh:
            creds = pickle.load(fh)
        print("Migrating legacy token.pickle to token.json")
        _save_credentials(creds)

    if creds is None:
        if not os.path.exists(CLIENT_SECRETS_PATH):
            raise RuntimeError(
                "No YouTube credentials. Set YOUTUBE_TOKEN_JSON, or place "
                f"client_secrets.json at {CLIENT_SECRETS_PATH} and run "
                "'python -m upload.upload_vid --auth'."
            )
        flow = google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file(
            CLIENT_SECRETS_PATH, SCOPES
        )
        creds = flow.run_local_server(port=0)
        _save_credentials(creds)
        return creds

    if not creds.valid:
        if not creds.refresh_token:
            raise RuntimeError(
                "Stored YouTube credentials are expired and carry no refresh "
                "token. Re-run 'python -m upload.upload_vid --auth'."
            )
        creds.refresh(Request())
        # Only rewrite the on-disk copy; a secret is managed outside the app.
        if not os.getenv("YOUTUBE_TOKEN_JSON"):
            _save_credentials(creds)

    return creds


def _save_credentials(creds: Credentials) -> None:
    with open(TOKEN_JSON_PATH, "w", encoding="utf-8") as fh:
        fh.write(creds.to_json())


def authenticate_youtube():
    """Build an authenticated YouTube Data API client."""
    return googleapiclient.discovery.build(
        "youtube", "v3", credentials=_load_credentials(), cache_discovery=False
    )


# ============================================================
# THUMBNAIL
# ============================================================

def _compress_thumbnail(path: str, max_bytes: int) -> io.BytesIO:
    """Re-encode thumbnail as JPEG, stepping quality down until it fits."""
    img = Image.open(path).convert("RGB")
    for quality in (92, 85, 75, 65, 55):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        if buf.tell() <= max_bytes:
            buf.seek(0)
            return buf
    # Last resort: halve resolution and try again
    w, h = img.size
    img = img.resize((w // 2, h // 2), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75, optimize=True)
    buf.seek(0)
    return buf


# ============================================================
# UPLOAD
# ============================================================

# A publish time closer than this isn't worth scheduling: it goes public now.
SCHEDULE_MIN_LEAD_SEC = 15 * 60


def scheduled_status(publish_at: float | None, now: float | None = None) -> dict:
    """
    The `status` fields that make YouTube publish the video itself at
    `publish_at` (a Unix time): it is uploaded private with a publishAt,
    and YouTube flips it to public then. Empty (publish as usual) when no
    time is given, when it's about due anyway, or when uploads aren't meant
    to be public at all (YOUTUBE_PRIVACY_STATUS other than public).
    """
    import time
    from datetime import datetime, timezone

    now = time.time() if now is None else now
    if publish_at is None or PRIVACY_STATUS != "public" or publish_at - now < SCHEDULE_MIN_LEAD_SEC:
        return {}
    when = datetime.fromtimestamp(publish_at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"privacyStatus": "private", "publishAt": when}


def upload_video(video_path, title, description, tags, thumbnail_path=None, publish_at=None):
    """
    Upload a video and set its thumbnail. Returns the YouTube video id.

    `publish_at` (Unix time) schedules it: YouTube keeps it private until
    then and publishes it itself, so nothing here has to run at that time.

    A video insert costs 1600 of the 10,000 daily quota units and a
    thumbnail set costs 50, so one upload a day uses under 17% of quota.
    """
    youtube = authenticate_youtube()
    status = {
        "privacyStatus": PRIVACY_STATUS,
        "selfDeclaredMadeForKids": MADE_FOR_KIDS,
        **scheduled_status(publish_at),
    }
    if "publishAt" in status:
        print(f"Scheduled to go public at {status['publishAt']}.")

    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": title[:100],          # YouTube hard-caps titles at 100 chars
                "description": description[:5000],
                "tags": tags,
                "categoryId": CATEGORY_ID,
            },
            "status": status,
        },
        media_body=googleapiclient.http.MediaFileUpload(
            video_path,
            chunksize=-1,
            resumable=True,
        ),
    )

    response = request.execute()
    video_id = response["id"]
    print("Uploaded Video ID:", video_id)

    # Shorts pass None: YouTube picks a Short's cover from its own frames.
    if not thumbnail_path:
        return video_id

    set_thumbnail(video_id, thumbnail_path, youtube=youtube)
    return video_id


def set_thumbnail(video_id: str, thumbnail_path, youtube=None) -> None:
    """
    Set a video's custom thumbnail (50 quota units). On its own so a Short's
    can be set later, once YouTube has processed it: set any earlier and it
    may silently not apply (services/short_thumbs.py does the waiting).
    """
    youtube = youtube or authenticate_youtube()
    thumb_bytes = _compress_thumbnail(str(thumbnail_path), _THUMB_MAX_BYTES)
    youtube.thumbnails().set(
        videoId=video_id,
        media_body=googleapiclient.http.MediaIoBaseUpload(
            thumb_bytes, mimetype="image/jpeg", resumable=False
        ),
    ).execute()
    print(f"Thumbnail uploaded for {video_id}.")


if __name__ == "__main__":
    if "--auth" in sys.argv:
        credentials = _load_credentials()
        print("\nCredentials ready. Set this as YOUTUBE_TOKEN_JSON:\n")
        print(credentials.to_json())
    else:
        print(__doc__)
