"""
YouTube itself: each release goes into the playlist for its genre, plus an
"all songs" one, which keeps viewers on the channel for the next song.

Needs a YouTube login with the full "youtube" permission; the upload login
only has "youtube.upload". Make one with `python -m social auth youtube`.
Each playlist add costs 50 of the 10,000 daily quota units, and creating a
playlist (once, the first time a genre shows up) another 50.
"""
import json

from social.http import PlatformError
from social.platforms.base import Limits, Platform, Post, Posted

SCOPES = ["https://www.googleapis.com/auth/youtube"]


def _run(request) -> dict:
    from googleapiclient.errors import HttpError

    try:
        return request.execute()
    except HttpError as exc:
        status = int(getattr(exc, "status_code", 0) or getattr(exc.resp, "status", 0) or 0)
        raise PlatformError(f"YouTube: {getattr(exc, 'reason', exc)}", retryable=status >= 500) from exc


class YouTube(Platform):
    name = "youtube"
    label = "YouTube playlists"
    limits = Limits(text=0, hashtags=0)
    secrets = ("token_json",)

    def token_file(self):
        return self.profile.data_dir / "youtube_token.json"

    def missing(self) -> list:
        if self.token_file().is_file():
            return []
        return [f"a login: run `python -m social auth youtube` (or set {self.cfg.env_name('token_json')})"
                ] if super().missing() else []

    def _client(self):
        import googleapiclient.discovery
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        raw = self.cfg.secret("token_json") or self.token_file().read_text(encoding="utf-8")
        creds = Credentials.from_authorized_user_info(json.loads(raw), SCOPES)
        if not creds.valid:
            creds.refresh(Request())
        return googleapiclient.discovery.build("youtube", "v3", credentials=creds, cache_discovery=False)

    def check(self) -> str:
        yt = self._client()
        items = _run(yt.channels().list(part="snippet", mine=True)).get("items") or []
        if not items:
            raise PlatformError("this login has no YouTube channel")
        _run(yt.playlists().list(part="id", mine=True, maxResults=1))   # proves the playlist permission
        return f"channel {items[0]['snippet']['title']}"

    def compose(self, release, ctx) -> Post:
        names = self.playlists_for(release)
        preview = "into: " + ", ".join(names) if names else "no playlist matches this genre"
        return Post(text="", link=release.youtube_url, extra={"preview": preview})

    def playlists_for(self, release) -> list:
        """Playlist titles for this release: every rule whose words appear in its genre, plus "all"."""
        genre = (release.genre or "").lower()
        rules = self.cfg.get("playlists") or {}
        names = [title for title, words in rules.items() if any(str(w).lower() in genre for w in words)]
        if not names and self.cfg.get("other"):
            names.append(self.cfg.get("other"))
        if self.cfg.get("all"):
            names.append(self.cfg.get("all"))
        return names

    def publish(self, post, release, ctx) -> Posted:
        yt = self._client()
        mine = self._my_playlists(yt)
        placed, first = [], ""
        wanted = [(t, release.youtube_id) for t in self.playlists_for(release)]
        if self.cfg.get("shorts") and release.short_id:
            wanted.append((self.cfg.get("shorts"), release.short_id))
        for title, video in wanted:
            pid = mine.get(title.lower()) or self._create(yt, title)
            mine[title.lower()] = pid
            self._add(yt, pid, video)
            placed.append(title)
            first = first or pid
        if not placed:
            return Posted(note="no playlist matched this genre")
        return Posted(url=f"https://www.youtube.com/playlist?list={first}", id=first,
                      note="in " + ", ".join(placed))

    def _my_playlists(self, yt) -> dict:
        out, page_token = {}, None
        while True:
            page = _run(yt.playlists().list(part="snippet", mine=True, maxResults=50, pageToken=page_token))
            for p in page.get("items", []):
                out[p["snippet"]["title"].lower()] = p["id"]
            page_token = page.get("nextPageToken")
            if not page_token:
                return out

    def _create(self, yt, title: str) -> str:
        body = {"snippet": {"title": title, "description": f"Music by {self.profile.channel}."},
                "status": {"privacyStatus": "public"}}
        return _run(yt.playlists().insert(part="snippet,status", body=body))["id"]

    def _add(self, yt, playlist_id: str, video_id: str) -> None:
        have = _run(yt.playlistItems().list(part="id", playlistId=playlist_id, videoId=video_id, maxResults=1))
        if have.get("items"):
            return
        _run(yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}))
