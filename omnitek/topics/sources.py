"""
Where topic candidates come from. Free, official APIs and feeds only.

Collectors never download anything themselves: they're given `fetch`, which
in the cloud is the safe intake container (modal_app.py), and they only
parse the text it hands back. Everything in a Candidate came from the web,
so it's untrusted: scoring wraps it before an LLM sees it.

    candidates, report = collect_all(fetch, now)
    fetch(urls) -> [{"ok": bool, "text": str, "reason": str, "url": str}, ...]
"""
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from intake.text import parse_xml

HN_MIN_POINTS = 60
WINDOW_HOURS = 72                     # news: only the last 3 days count as trending
SLOW_WINDOW_HOURS = 7 * 24            # lab blogs and papers post weekly, not daily
SLOW_SOURCES = {"Hugging Face papers", "Hugging Face blog", "Google AI blog", "OpenAI news"}

# Official feeds: established tech news and the labs/companies whose launches
# are the news. A feed that fails one day is just skipped that day.
FEEDS = {
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
    "TechCrunch": "https://techcrunch.com/feed/",
    "IEEE Spectrum": "https://spectrum.ieee.org/feeds/feed.rss",
    "Hugging Face blog": "https://huggingface.co/blog/feed.xml",
    "Google AI blog": "https://blog.google/technology/ai/rss/",
    "OpenAI news": "https://openai.com/news/rss.xml",
    "MIT Tech Review": "https://www.technologyreview.com/feed/",
}


@dataclass
class Candidate:
    source: str
    title: str
    url: str
    summary: str = ""
    published: float = 0.0               # unix time; 0 if unknown
    signals: dict = field(default_factory=dict)
    id: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


_TAGS = re.compile(r"<[^>]+>")


def _plain(text: str | None, limit: int = 300) -> str:
    text = _TAGS.sub(" ", text or "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def hn_url(now: float) -> str:
    since = int(now - WINDOW_HOURS * 3600)
    return ("https://hn.algolia.com/api/v1/search?tags=story&hitsPerPage=60"
            f"&numericFilters=created_at_i>{since},points>{HN_MIN_POINTS}")


def parse_hn(text: str) -> list[Candidate]:
    out = []
    for hit in json.loads(text).get("hits", []):
        title = _plain(hit.get("title"), 200)
        if not title:
            continue
        item = f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        out.append(Candidate(
            source="Hacker News", title=title, url=hit.get("url") or item,
            published=float(hit.get("created_at_i") or 0),
            signals={"points": int(hit.get("points") or 0), "comments": int(hit.get("num_comments") or 0),
                     "discussion": item},
        ))
    return out


HF_PAPERS_URL = "https://huggingface.co/api/daily_papers"


def parse_hf_papers(text: str) -> list[Candidate]:
    out = []
    for entry in json.loads(text):
        paper = entry.get("paper", entry)
        title = _plain(paper.get("title"), 200)
        pid = paper.get("id", "")
        if not title or not pid:
            continue
        out.append(Candidate(
            source="Hugging Face papers", title=title, url=f"https://huggingface.co/papers/{pid}",
            summary=_plain(paper.get("summary")), published=_iso(entry.get("publishedAt") or paper.get("publishedAt")),
            signals={"upvotes": int(paper.get("upvotes") or 0), "arxiv": f"https://arxiv.org/abs/{pid}"},
        ))
    return out


def github_url(now: float) -> str:
    since = datetime.fromtimestamp(now - 7 * 86400, tz=timezone.utc).strftime("%Y-%m-%d")
    return f"https://api.github.com/search/repositories?q=created:%3E{since}&sort=stars&order=desc&per_page=30"


def parse_github(text: str) -> list[Candidate]:
    out = []
    for repo in json.loads(text).get("items", []):
        name = repo.get("full_name")
        if not name:
            continue
        out.append(Candidate(
            source="GitHub", title=name, url=repo.get("html_url", f"https://github.com/{name}"),
            summary=_plain(repo.get("description")), published=_iso(repo.get("created_at")),
            signals={"stars": int(repo.get("stargazers_count") or 0), "language": repo.get("language") or ""},
        ))
    return out


_ATOM = "{http://www.w3.org/2005/Atom}"


def parse_feed(text: str, name: str) -> list[Candidate]:
    """RSS 2.0 or Atom."""
    root = parse_xml(text)
    out = []
    for item in root.iter("item"):                                   # RSS
        out.append(Candidate(
            source=name, title=_plain(item.findtext("title"), 200), url=(item.findtext("link") or "").strip(),
            summary=_plain(item.findtext("description")), published=_rfc822(item.findtext("pubDate")),
        ))
    for entry in root.iter(f"{_ATOM}entry"):                         # Atom
        # Not `a or b`: an XML element with no children is falsy.
        link = entry.find(f"{_ATOM}link[@rel='alternate']")
        if link is None:
            link = entry.find(f"{_ATOM}link")
        out.append(Candidate(
            source=name, title=_plain(entry.findtext(f"{_ATOM}title"), 200),
            url=(link.get("href") if link is not None else "") or "",
            summary=_plain(entry.findtext(f"{_ATOM}summary") or entry.findtext(f"{_ATOM}content")),
            published=_iso(entry.findtext(f"{_ATOM}published") or entry.findtext(f"{_ATOM}updated")),
        ))
    return [c for c in out if c.title and c.url.startswith("https://")]


def _iso(value) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _rfc822(value) -> float:
    if not value:
        return 0.0
    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return 0.0


def collect_all(fetch, now: float | None = None) -> tuple[list[Candidate], dict]:
    """
    Every source in one fetch batch. Returns (candidates, report): report says
    how many came from each source, or why a source failed (a failed source
    is skipped; it never stops the others).
    """
    now = time.time() if now is None else now
    # No standalone GitHub search: on 2026-11-30 its "fastest-rising new repos"
    # were generic Windows tools with ~1,800 stars in days, the pattern of
    # fake-star repos used as malware lures. Real projects still arrive when
    # Hacker News or a news feed links to them. (parse_github is kept for
    # looking up a repo that a trusted source already pointed at.)
    plan = [("Hacker News", hn_url(now), parse_hn),
            ("Hugging Face papers", HF_PAPERS_URL, parse_hf_papers)]
    plan += [(name, url, lambda t, n=name: parse_feed(t, n)) for name, url in FEEDS.items()]

    results = fetch([url for _, url, _ in plan])
    candidates, report = [], {}
    for (name, url, parse), res in zip(plan, results):
        if not res.get("ok"):
            report[name] = f"failed: {res.get('reason', 'unknown')}"
            continue
        try:
            found = parse(res["text"])
        except Exception as exc:                       # a changed or broken feed
            report[name] = f"couldn't read it: {type(exc).__name__}: {exc}"[:200]
            continue
        window = (SLOW_WINDOW_HOURS if name in SLOW_SOURCES else WINDOW_HOURS) * 3600
        recent = [c for c in found if not c.published or now - c.published <= window]
        report[name] = f"{len(recent)} recent of {len(found)}"
        candidates.extend(recent)

    seen = set()
    unique = []
    for c in candidates:
        key = c.url.split("?")[0].rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(c)
    for i, c in enumerate(unique, 1):
        c.id = f"c{i}"
    return unique, report
