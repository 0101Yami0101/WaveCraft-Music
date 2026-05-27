import io
import os
import pickle
import google_auth_oauthlib.flow
import googleapiclient.discovery
import googleapiclient.http
from PIL import Image

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

# 📁 Get current file directory (upload/)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 📁 Define paths inside upload folder
CLIENT_SECRETS_PATH = os.path.join(BASE_DIR, "client_secrets.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.pickle")


def authenticate_youtube():
    creds = None

    # ✅ Load existing token
    if os.path.exists(TOKEN_PATH):
        with open(TOKEN_PATH, "rb") as token:
            creds = pickle.load(token)

    # ❗ If no valid creds → login
    if not creds:
        flow = google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file(
            CLIENT_SECRETS_PATH, SCOPES
        )
        creds = flow.run_local_server(port=0)

        # ✅ Save token in upload folder
        with open(TOKEN_PATH, "wb") as token:
            pickle.dump(creds, token)

    return googleapiclient.discovery.build("youtube", "v3", credentials=creds)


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


def upload_video(video_path, title, description, tags, thumbnail_path):
    youtube = authenticate_youtube()

    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": "10"  # Music
            },
            "status": {
                "privacyStatus": "public"  # change to private if testing
            }
        },
        media_body=googleapiclient.http.MediaFileUpload(
            video_path,
            chunksize=-1,
            resumable=True
        )
    )

    response = request.execute()
    video_id = response["id"]

    print("Uploaded Video ID:", video_id)

    # ✅ Upload thumbnail — compress to JPEG under YouTube's 2 MB limit
    _THUMB_MAX_BYTES = 2 * 1024 * 1024  # 2 MB
    thumb_bytes = _compress_thumbnail(thumbnail_path, _THUMB_MAX_BYTES)
    youtube.thumbnails().set(
        videoId=video_id,
        media_body=googleapiclient.http.MediaIoBaseUpload(
            thumb_bytes, mimetype="image/jpeg", resumable=False
        ),
    ).execute()

    print("Thumbnail uploaded.")

    return video_id


# Optional test run
if __name__ == "__main__":
    upload_video(
        video_path="D:\\CODE\\Python\\Projects\\YTAuto\\data\\temp\\f7cfc411-df11-9d40-642a-aadd522ece77_visualiser+logo_lyrics.mp4",
        title=f"Street's Vengeance | Rap, Hip-Hop | WaveCraft Music ",
        description="""   
    Dive into the sound of emotion, rhythm, and atmosphere with WaveCraft Music.

    From late-night drives to quiet moments of reflection, every track is crafted to take you somewhere else.

    Let the music carry you — whether you're chasing memories, creating new ones, or just vibing in the moment.

    🔔 Subscribe for new music regularly
    🎧 Turn up the volume and feel the wave""",
        tags=["Rap", "Hip-Hop", "Chill"],
        thumbnail_path="D:\\CODE\\Python\\Projects\\YTAuto\\data\\f7cfc411-df11-9d40-642a-aadd522ece77_thumbnail.png"
    )