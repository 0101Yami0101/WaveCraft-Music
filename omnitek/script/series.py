"""
OmniteK's recurring series (owner, 2026-12-09, growth plan step 7): every Short belongs to one, so viewers recognise
a format they liked and binge the rest of it. Each series has its own hook and ending style and title pattern; a
small tag shows its name during the hook (render/src/reel/Reel.tsx) and its hashtag goes in the description.

The writer picks the series that fits the topic best (in the call it already makes), preferring ones not used in
the last few Shorts (store "series/recent.json"), so the channel rotates through them.
"""
SERIES = {
    "how-it-works": {
        "name": "How It Actually Works", "tag": "#HowItActuallyWorks",
        "fits": "a technology people use every day without knowing what happens inside",
        "hook": "open on the everyday thing and the one part of it nobody understands",
        "ending": "the 'aha': the inside, said in one plain line that loops back to the opening",
        "title": "How <the thing> Actually Works"},
    "myth-or-fact": {
        "name": "Myth or Fact", "tag": "#MythOrFact",
        "fits": "a popular belief about tech that's wrong, half-right or surprisingly true",
        "hook": "state the popular belief as if it were obviously true",
        "ending": "the verdict (myth, fact, or both) and the one reason why",
        "title": "Myth or Fact: <the belief>?"},
    "older-than-you-think": {
        "name": "Older Than You Think", "tag": "#OlderThanYouThink",
        "fits": "an idea that sounds brand new but was first tried or proposed long ago",
        "hook": "present the 'new' thing as cutting-edge, then hint it isn't",
        "ending": "the year it really started, and what finally made it work now",
        "title": "<the thing> Is Older Than You Think"},
    "what-happens-if": {
        "name": "What Happens If", "tag": "#WhatHappensIf",
        "fits": "a 'what if' about tech: something failing, running out, or pushed to the limit",
        "hook": "ask the what-if as a vivid moment the viewer can picture",
        "ending": "the surprising consequence, then the safeguard (or lack of one)",
        "title": "What Happens If <the what-if>?"},
    "behind-the-headline": {
        "name": "Behind the Headline", "tag": "#BehindTheHeadline",
        "fits": "a tech news story from the last few weeks",
        "hook": "the headline in plain words, and why it should matter to the viewer",
        "ending": "what it means for the viewer, and what happens next",
        "title": "<the news, plainly>: What It Means"},
}
RECENT = 3                       # prefer a series not used in this many Shorts


def menu(recent: list[str]) -> str:
    """The series list for the writer, with the ones used lately marked."""
    lately = [s for s in recent[-RECENT:] if s in SERIES]
    lines = [f'- "{key}" ({s["name"]}): for {s["fits"]}. Hook: {s["hook"]}. Ending: {s["ending"]}. Title like: "{s["title"]}".'
             for key, s in SERIES.items()]
    return "\n".join(lines) + (f"\n  Used in the last Shorts: {', '.join(lately)}; pick another unless the topic clearly "
                               "belongs to one of those." if lately else "")


def pick(asked, recent: list[str]) -> str:
    """The writer's series if it's a real one, else the one used least lately."""
    if asked in SERIES:
        return asked
    lately = recent[-len(SERIES):]
    return min(SERIES, key=lambda k: (lately.count(k), -lately[::-1].index(k) if k in lately else 0))
