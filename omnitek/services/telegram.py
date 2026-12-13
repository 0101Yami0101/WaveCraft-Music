"""
Telegram Bot API, the small part OmniteK needs. Without TELEGRAM_BOT_TOKEN
(e.g. before the bot exists) every call is a printed no-op, so the rest of
the pipeline still runs.

The first person to message the bot becomes its owner (stored on the
Volume); everyone else is ignored.
"""
import os

import requests

from services import store

OWNER_FILE = "telegram/owner.json"
TEXT_LIMIT = 4000


def api(method: str, **payload) -> dict:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(f"[telegram off] {method}: {str(payload.get('text', ''))[:200]}")
        return {}
    try:
        resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=20)
        body = resp.json()
        if not body.get("ok"):
            print(f"Telegram {method} rejected: {body.get('description')}")
        return body.get("result") or {}
    except Exception as exc:                 # never let a chat message break the pipeline
        print(f"Telegram {method} failed: {exc}")
        return {}


def download(file_id: str, max_bytes: int = 200_000) -> bytes:
    """A file someone sent the bot (getFile, then the file URL), at most max_bytes. b"" when it can't be had."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    info = api("getFile", file_id=file_id)
    path = info.get("file_path")
    if not token or not path or int(info.get("file_size") or 0) > max_bytes:
        return b""
    try:
        resp = requests.get(f"https://api.telegram.org/file/bot{token}/{path}", timeout=30)
        return resp.content[:max_bytes] if resp.ok else b""
    except Exception as exc:                 # noqa: BLE001
        print(f"Telegram download failed: {type(exc).__name__}")
        return b""


def keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    """[[("label", "callback data"), ...], ...] -> Telegram inline keyboard."""
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def send(chat_id: int, text: str, buttons: dict | None = None) -> dict:
    payload = {"chat_id": chat_id, "text": text[:TEXT_LIMIT], "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = buttons
    return api("sendMessage", **payload)


def edit(chat_id: int, message_id: int, text: str, buttons: dict | None = None) -> dict:
    return api("editMessageText", chat_id=chat_id, message_id=message_id, text=text[:TEXT_LIMIT],
               disable_web_page_preview=True, reply_markup=buttons or {"inline_keyboard": []})


def edit_caption(chat_id: int, message_id: int, caption: str, buttons: dict | None = None) -> dict:
    """Change a sent video's caption (and its buttons: none unless given)."""
    return api("editMessageCaption", chat_id=chat_id, message_id=message_id, caption=caption[:1000],
               reply_markup=buttons or {"inline_keyboard": []})


def send_document(chat_id: int, filename: str, data: bytes, caption: str = "", buttons: dict | None = None) -> dict:
    """Send a file (the full script, for reading on the phone)."""
    return _send_file("sendDocument", "document", chat_id, filename, data, caption, buttons)


def send_photo(chat_id: int, filename: str, data: bytes, caption: str = "", buttons: dict | None = None) -> dict:
    """Send a picture (a Short's custom thumbnail, with the video for the final OK)."""
    return _send_file("sendPhoto", "photo", chat_id, filename, data, caption, buttons)


def send_video(chat_id: int, filename: str, data: bytes, caption: str = "", buttons: dict | None = None) -> dict:
    """Send a video that plays inline (the finished video's preview, for the final OK). Bots may send up to 50 MB."""
    return _send_file("sendVideo", "video", chat_id, filename, data, caption, buttons, {"supports_streaming": "true"})


def _send_file(method: str, field: str, chat_id: int, filename: str, data: bytes, caption: str = "",
               buttons: dict | None = None, extra: dict | None = None) -> dict:
    import json

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(f"[telegram off] {method} {filename} ({len(data):,} bytes)")
        return {}
    form = {"chat_id": str(chat_id), "caption": caption[:1000], **(extra or {})}
    if buttons:
        form["reply_markup"] = json.dumps(buttons)
    try:
        resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=form,
                             files={field: (filename, data)}, timeout=180)
        body = resp.json()
        if not body.get("ok"):
            print(f"Telegram {method} rejected: {body.get('description')}")
        return body.get("result") or {}
    except Exception as exc:
        print(f"Telegram {method} failed: {exc}")
        return {}


def answer(callback_id: str, text: str = "") -> None:
    api("answerCallbackQuery", callback_query_id=callback_id, text=text[:190])


def owner_id() -> int | None:
    data = store.read(OWNER_FILE, default={}) or {}
    return data.get("owner_id")


def claim_owner(user_id: int) -> bool:
    """True if `user_id` is (or has just become) the owner."""
    current = owner_id()
    if current is None:
        store.write(OWNER_FILE, {"owner_id": user_id})
        return True
    return current == user_id


def tell_owner(text: str, buttons: dict | None = None) -> dict:
    chat = owner_id()
    return send(chat, text, buttons) if chat else {}
