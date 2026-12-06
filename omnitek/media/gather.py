"""
Real media for an episode's media scenes:

    screenshot  a source page, shot by a headless browser in a no-secrets container
    broll       stock video: searched with the keys here, downloaded by the intake
    ai_image    an illustration from Z-Image-Turbo (open model) on a GPU
    ai_clip     v1: an illustration the renderer animates with camera motion
                (real AI video clips come later)

Every step can fail without hurting the episode: a b-roll or screenshot that
can't be had becomes an illustration, and an illustration that can't be made
leaves the scene on its placeholder card. The work is passed in as functions
(paint, shoot, fetch_media, search) so this runs the same in tests.

    assets, notes, credits = gather(script, paint=..., shoot=..., fetch_media=..., search=...)
    # assets: {file name: bytes}; each media scene's visual gets "asset": file name
"""
STYLE = ("clean modern editorial illustration, cinematic soft lighting, rich detail, depth of field, "
         "no text, no letters, no logos, no watermark")


def _prompt(text: str) -> str:
    return f"{text.strip().rstrip('.')}, {STYLE}"


def gather(script: dict, *, paint, shoot=None, fetch_media=None, search=None) -> tuple[dict, list[str], list[dict]]:
    scenes = script["scenes"]
    assets, notes, credits = {}, [], []
    want_image: dict[str, str] = {}             # scene id -> prompt

    # Screenshots of researched pages.
    shots = [s for s in scenes if s["visual"]["type"] == "screenshot"]
    if shots and shoot:
        results = shoot([s["visual"]["url"] for s in shots])
        for s, res in zip(shots, results):
            if res.get("ok"):
                name = f"{s['id']}.png"
                assets[name] = res["data"]
                s["visual"]["asset"] = name
            else:
                notes.append(f"{s['id']} screenshot failed ({res.get('reason')}); using an illustration")
                want_image[s["id"]] = _prompt(s["visual"].get("caption") or s["narration"][:120])
    elif shots:
        for s in shots:
            want_image[s["id"]] = _prompt(s["visual"].get("caption") or s["narration"][:120])

    # Stock b-roll: search here (keys), download through the intake (no keys).
    for s in [s for s in scenes if s["visual"]["type"] == "broll"]:
        query = s["visual"]["query"]
        candidates = search(query) if search else []
        got = None
        for cand in candidates[:3]:
            res = fetch_media([{"url": cand["url"], "kind": "video"}])[0] if fetch_media else {"ok": False}
            if res.get("ok"):
                got = (cand, res)
                break
            notes.append(f"{s['id']} b-roll refused: {res.get('reason', 'no fetcher')}")
        if got:
            cand, res = got
            name = f"{s['id']}.mp4"
            assets[name] = res["data"]
            s["visual"].update(asset=name, asset_seconds=res.get("duration") or cand["duration"])
            credits.append({"scene": s["id"], "source": cand["source"], "author": cand["author"], "page": cand["page"]})
        else:
            if not candidates:
                notes.append(f"{s['id']} no stock footage for '{query}'; using an illustration")
            want_image[s["id"]] = _prompt(query)

    # Illustrations (and the stills that ai_clip scenes animate).
    for s in scenes:
        if s["visual"]["type"] in ("ai_image", "ai_clip"):
            want_image[s["id"]] = _prompt(s["visual"]["prompt"])
    if want_image:
        ids = list(want_image)
        try:
            images = paint([want_image[i] for i in ids])
        except Exception as exc:
            images = [None] * len(ids)
            notes.append(f"illustrations failed ({type(exc).__name__}: {exc}); those scenes keep placeholder cards")
        by_id = {s["id"]: s for s in scenes}
        for sid, data in zip(ids, images):
            if not data:
                continue
            name = f"{sid}.png"
            assets[name] = data
            visual = by_id[sid]["visual"]
            visual["asset"] = name
            if visual["type"] in ("broll", "screenshot"):
                visual["asset_kind"] = "image"            # it became an illustration
    return assets, notes, credits


def credits_text(credits: list[dict]) -> str:
    if not credits:
        return ""
    lines = ["Stock footage:"] + [f"- {c['source']} / {c['author']}: {c['page']}" for c in credits]
    return "\n".join(lines)
