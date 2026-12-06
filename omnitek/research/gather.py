"""
Find and read the pages an episode is researched from.

Sources, in order of trust:
  1. the topic's own sources (the articles and papers it was picked from;
     a Hugging Face paper also brings its arXiv page);
  2. pages Gemini's Google Search grounding finds for the topic (optional:
     skipped quietly if the key doesn't allow it);
  3. background from Wikipedia, via its official API.

Every page is read through the safe intake (`fetch`); the only direct call
here is the search request to Gemini, a trusted API. Page text stays
untrusted: the fact sheet step wraps it before Gemini reads it.
"""
import json
import os
import re
from urllib.parse import quote

import requests

from config import env_str

MAX_SOURCES = 8
MIN_CHARS = 400                      # less than this is a cookie wall or an error page, not a source
MAX_CHARS_PER_SOURCE = 12_000
SKIP_HOSTS = ("news.ycombinator.com",)          # discussion threads aren't sources
GROUNDING_MODEL = env_str("OMNITEK_GROUNDING_MODEL", env_str("GEMINI_MODEL", "gemini-3.6-flash"))


NEWS_DAYS = 30                       # news search looks this far back
NEWS_MAX = 4                         # news articles kept per episode (the first that read cleanly)
NEWS_TRIES = 8                       # news links tried: many news sites refuse automated readers


def search_query(title: str) -> str:
    """'What is a vector database?' -> 'vector database'; 'Why X happened (post-quantum cryptography explained)'
    -> 'post-quantum cryptography' (a bracketed subject is the real topic)."""
    inner = re.search(r"\(([^()]{3,80})\)", title)
    if inner:
        return re.sub(r"\s*\b(explained|explainer)\b\s*", " ", inner.group(1), flags=re.I).strip(" ?!.")
    q = re.sub(r"^(what|how|why|who)\s+(is|are|does|do|did|can)\s+(an?\s+|the\s+)?", "", title.strip(), flags=re.I)
    q = re.sub(r"\s+(work|works|mean|matter)\??$", "", q, flags=re.I)
    return q.strip(" ?!.")


_TERMS_SCHEMA = {"type": "OBJECT", "properties": {
    "query": {"type": "STRING"}, "news": {"type": "STRING"},
    "wikipedia": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["query", "news", "wikipedia"]}


def _phrase(text, words: int = 8, chars: int = 80) -> str:
    t = " ".join(re.sub(r"[^\w\s'+.#:/-]", " ", str(text or "")).split())
    return t if t and len(t) <= chars and len(t.split()) <= words else ""


def search_terms(title: str, chat_json=None) -> dict:
    """What to search for: {"query" (the subject, for Wikipedia and grounding), "news" (for news search),
    "wikipedia" (up to 3 article titles)}. Gemini picks them when chat_json is given (a topic you typed can be a
    long sentence); search_query's guess otherwise, or when the reply is unusable."""
    base = search_query(title)
    terms = {"query": base, "news": base, "wikipedia": []}
    if chat_json is None:
        return terms
    from intake.text import UNTRUSTED_RULE
    try:
        reply = chat_json(f"""A tech explainer video is being researched. Give the search terms for its topic.
{UNTRUSTED_RULE}
TOPIC: {title}

- query: the subject itself in 1-5 words (e.g. the technology's name), for an encyclopedia search.
- news: 3-7 words a news search would match for the STORY behind this title: keep the title's own actors and
  event (who did or said what), plus the subject. E.g. "Apple bans app sideloading" not "app distribution".
- wikipedia: 1-3 exact English Wikipedia article titles that explain the subject and its background.

Return ONLY JSON: {{"query": "...", "news": "...", "wikipedia": ["..."]}}""", temperature=0.2, schema=_TERMS_SCHEMA)
    except Exception:
        return terms
    reply = reply or {}
    terms["query"] = _phrase(reply.get("query"), 6) or base
    terms["news"] = _phrase(reply.get("news"), 8) or terms["query"]
    terms["wikipedia"] = [t for t in (_phrase(w, 8) for w in (reply.get("wikipedia") or [])[:3]) if t]
    return terms


def hn_search_url(query: str, now: float) -> str:
    return (f"https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage=10&query={quote(query)}"
            f"&numericFilters=created_at_i>{int(now - NEWS_DAYS * 86400)}")


def bing_news_url(query: str) -> str:
    return f"https://www.bing.com/news/search?q={quote(query)}&format=rss"


def parse_hn_search(text: str) -> list[dict]:
    """Hacker News stories (the linked articles, most upvoted first)."""
    hits = json.loads(text).get("hits", [])
    hits.sort(key=lambda h: -(h.get("points") or 0))
    return [{"url": h["url"], "title": h.get("title", ""), "origin": "news (Hacker News)"}
            for h in hits if str(h.get("url") or "").startswith("https://")]


def parse_bing_news(text: str) -> list[dict]:
    """Bing News RSS. Its links are Bing redirects carrying the article's address in `url=`."""
    from urllib.parse import parse_qs, urlparse

    from intake.text import parse_xml
    out = []
    for item in parse_xml(text).iter("item"):
        link = (item.findtext("link") or "").strip()
        real = (parse_qs(urlparse(link).query).get("url") or [link])[0]
        if real.startswith("https://") and "bing.com/" not in real:
            out.append({"url": real, "title": " ".join((item.findtext("title") or "").split())[:200],
                        "origin": "news (Bing)"})
    return out


def news_urls(query: str, fetch, now: float | None = None) -> tuple[list[dict], list[str]]:
    """Recent articles about the topic from two free, keyless searches (no Google quota needed), read through
    the intake like every other page. Returns (pages to read, notes)."""
    import time

    now = time.time() if now is None else now
    found, notes = [], []
    feeds = [("Hacker News search", hn_search_url(query, now), parse_hn_search),
             ("Bing News", bing_news_url(query), parse_bing_news)]
    for (name, _, parse), res in zip(feeds, fetch([u for _, u, _ in feeds])):
        if not res.get("ok"):
            notes.append(f"{name}: {res.get('reason', 'failed')}")
            continue
        try:
            found.append(parse(res["text"]))
        except Exception as exc:
            notes.append(f"{name} unreadable ({type(exc).__name__})")
    picked = []                                    # alternate between the searches so neither crowds out the other
    for i in range(max((len(f) for f in found), default=0)):
        for f in found:
            if i < len(f) and not any(h in f[i]["url"] for h in SKIP_HOSTS):
                picked.append(f[i])
    return picked[:NEWS_TRIES], notes


def topic_urls(topic: dict) -> list[dict]:
    out = []
    for s in topic.get("sources", []):
        url = s.get("url", "")
        if not url.startswith("https://") or any(h in url for h in SKIP_HOSTS):
            continue
        out.append({"url": url, "title": s.get("title", ""), "origin": s.get("source", "topic")})
        m = re.match(r"https://huggingface\.co/papers/([\w.\-]+)$", url)
        if m:
            out.append({"url": f"https://arxiv.org/abs/{m.group(1)}", "title": s.get("title", ""), "origin": "arXiv"})
    return out


def grounded_urls(query: str, limit: int = 4) -> list[dict]:
    """Pages Google Search grounding returns for the topic; [] if unavailable."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return []
    try:
        resp = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{GROUNDING_MODEL}:generateContent",
            headers={"x-goog-api-key": key},
            json={"contents": [{"parts": [{"text": f"Find authoritative, technical sources that explain: {query}. "
                                                   "Prefer official documentation, the original announcement or paper, "
                                                   "and established technical publications."}]}],
                  "tools": [{"google_search": {}}]},
            timeout=90,
        )
        resp.raise_for_status()
        chunks = (resp.json().get("candidates") or [{}])[0].get("groundingMetadata", {}).get("groundingChunks", [])
    except Exception as exc:
        resp = getattr(exc, "response", None)
        detail = f"HTTP {resp.status_code}: {resp.text[:160]}" if resp is not None else type(exc).__name__
        print(f"  Search grounding unavailable ({detail}); using topic sources and Wikipedia.")
        return []
    out = []
    for c in chunks:
        web = c.get("web") or {}
        if web.get("uri", "").startswith("https://"):
            out.append({"url": web["uri"], "title": web.get("title", ""), "origin": "search"})
    return out[:limit]


def wikipedia_search_url(query: str) -> str:
    return ("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=2"
            f"&srsearch={quote(query)}")


def wikipedia_extract_url(title: str) -> str:
    return ("https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&redirects=1"
            f"&format=json&titles={quote(title)}")


def gather(topic: dict, fetch, grounding: bool = True, chat_json=None, news: bool = True,
           now: float | None = None) -> tuple[list[dict], list[str]]:
    """
    ([{id, url, title, origin, text}], notes). `fetch(urls)` is the intake.
    Sources that fail or are too thin are left out and noted.
    """
    terms = search_terms(topic["title"], chat_json)
    query = terms["query"]
    planned = topic_urls(topic) + (grounded_urls(query) if grounding else [])
    notes = [f"searched for: {query} / news: {terms['news']}"]
    if news:
        found, news_notes = news_urls(terms["news"], fetch, now)
        planned += found
        notes += news_notes
    for title in terms["wikipedia"]:                # articles named outright, then a search for the subject
        planned.append({"url": wikipedia_extract_url(title), "title": f"Wikipedia: {title}", "origin": "Wikipedia",
                        "page": f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"})

    wiki = fetch([wikipedia_search_url(query)])[0]
    if wiki.get("ok"):
        try:
            for hit in json.loads(wiki["text"]).get("query", {}).get("search", []):
                planned.append({"url": wikipedia_extract_url(hit["title"]), "title": f"Wikipedia: {hit['title']}",
                                "origin": "Wikipedia", "page": f"https://en.wikipedia.org/wiki/{quote(hit['title'].replace(' ', '_'))}"})
        except (ValueError, KeyError):
            notes.append("Wikipedia search unreadable")

    seen, unique = set(), []
    for p in planned:
        key = p["url"].split("#")[0].rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)

    results = fetch([p["url"] for p in unique])
    sources = []
    for p, res in zip(unique, results):
        if not res.get("ok"):
            notes.append(f"{p['url'][:80]}: {res.get('reason', 'failed')}")
            continue
        text = res["text"]
        if p["origin"] == "Wikipedia":
            try:
                pages = json.loads(text).get("query", {}).get("pages", {})
                text = next(iter(pages.values()), {}).get("extract", "")
            except (ValueError, StopIteration):
                text = ""
        if len(text) < MIN_CHARS:
            notes.append(f"{p['url'][:80]}: too little text")
            continue
        if p["origin"].startswith("news") and sum(s["origin"].startswith("news") for s in sources) >= NEWS_MAX:
            continue
        sources.append({
            "url": p.get("page") or res.get("final_url") or p["url"],
            "title": p["title"] or res.get("final_url", ""),
            "origin": p["origin"],
            "text": text[:MAX_CHARS_PER_SOURCE],
        })
        if len(sources) >= MAX_SOURCES:
            break
    for i, s in enumerate(sources, 1):
        s["id"] = f"S{i}"
    return sources, notes
