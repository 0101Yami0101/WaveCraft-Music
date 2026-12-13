"""
The stage: one continuous animated canvas for the whole video.

Instead of a slideshow of separate scenes, every sentence is a BEAT that
changes a shared stage: things are added, moved, linked, highlighted, put
inside each other, counted, and a camera follows them. Anything still in
use carries over to the next beat and glides to its new place, so the
video plays as one reel.

The script only says WHAT happens (actions); this module decides WHERE:
it turns the beats into one full stage state per beat (world positions,
sizes, links, camera). The renderer (render/src/reel/) blends from each
state to the next. Keeping layout here means it is testable without a
browser and the script can never produce a broken layout.

Actions (one dict each; unknown keys ignored):
  {"add": id, "kind": icon|box|bars|meter|number, "icon", "label", "n", "in": box_id, "at": "left"|"right",
   "values", "labels", "value", "layout"}
  {"remove": id}                        {"move": id, "in": box_id|None, "at": "left"|"right", "after"|"before": id}
  {"set": id, label/icon/n/value/values/count...}
  {"link": a, "to": b, "label", "flow": icon}      {"unlink": a, "to": b}
  {"highlight": id}                     {"focus": id | "all"}
  {"layout": row|column|circle|grid}    {"pan": true, "keep": [ids]}   (move on to a fresh area)
  {"host": pose | "off"}                {"caption": "2-4 words"}

Richer things (kind):
  character  {"role": human|robot|animal|creature, "look": {...parts, video/cast.py}, "icon" (a creature's body),
              "mood": happy|worried|shocked|proud|tired|angry|calm, "pose", "size": small|big}
  words      {"words": ["The", "cat", "sat"]}       word tiles (tokens you can read)
  race       {"lanes": [{"label", "icon", "speed": 1-10}]}   a race; the fastest wins
  conveyor   {"words": [...], "icon"}              items riding a belt one at a time into the next thing
Any thing can be {"size": "small"|"big"}; links can be {"speed": slow|normal|fast}.

Drama (this beat only): {"slam": id} {"burst": id} {"stamp": id, "mark": "yes"|"no"} {"shake": id}
  {"glitch": id} {"spotlight": id} {"bigtext": "ONE OR TWO WORDS"}
Things happening between actors (this beat only; show the verb, don't just label it):
  {"send": "brain", "from": a, "to": b, "style": "haul"|"stream"|"throw"|"fly", "words": [...], "by": character}
     haul: something big is dragged out of a and hauled to b (b strains if it's a character);
     stream: a flood of small items (words/numbers) pours from a to b; throw: arcs into b (a bin);
     fly: a quick zip. The source shakes, the receiver recoils on arrival.
  {"check": words_id, "marks": ["yes","no",...], "by": character}   ticks/crosses each word in turn (red pen)
Characters also take "prop": pen|magnifier|coffee|megaphone|clipboard|trophy|wrench|stopwatch|none, and act on
their own: a character hauling strains, one checking holds a red pen, everyone looks at the action.
Mood (lasts until changed): {"mood": "danger"|"success"|"calm"}
Background for the current area: {"backdrop": "datacenter"|"city"|"circuit"|"lab"|"space"} (or "backdrop" on a pan).
Areas without one get the next set in turn.
"""
import math

from script.scenes import ICONS, POSES, guess_icon
from video import cast, motions

SCREEN_W, SCREEN_H = 1920, 1080
# The part of the screen the stage fills, per format. A Short (portrait 1080x1920) keeps its stage in the middle
# band: big words and the stage caption sit above it, word captions below it, and YouTube's own buttons and title
# cover the bottom of the screen. The renderer gets the same numbers (props "view").
VIEWS = {
    "landscape": {"screen": (1920, 1080), "w": 1920, "h": 1080, "cx": 960, "cy": 540, "max_row": 2300},
    "portrait": {"screen": (1080, 1920), "w": 1080, "h": 1100, "cx": 540, "cy": 790, "max_row": 1500},
}
GAP = 130
AREA_STEP = 3200            # how far a pan moves along the world
BOX_PAD, BOX_TITLE = 60, 80
KINDS = {"icon", "box", "bars", "meter", "number", "character", "words", "race", "conveyor"}
MOODS = {"happy", "worried", "shocked", "proud", "tired", "angry", "calm", "smug", "strained", "confused", "excited"}
PROPS = {"pen", "magnifier", "coffee", "megaphone", "clipboard", "trophy", "wrench", "stopwatch"}
SEND_STYLES = ("haul", "stream", "throw", "fly")
FX = ("slam", "burst", "stamp", "shake", "glitch", "spotlight")
SIZES = {"small": 0.72, "big": 1.45}
SETS = ["circuit", "datacenter", "city", "lab", "space"]
LAYOUTS = {"row", "column", "circle", "grid"}
MAX_ROW = 2300             # wider rows wrap onto a second line
MAX_ON_STAGE = 8            # top-level things in view at once (a warning only; LIMIT is enforced)
# At most this many things on stage at once, enforced after every sentence (owner, 2026-12-05: by the end of a video
# there were "so many items on screen with no context, connection or meaning"). Least recently used ones leave
# first, and anything no sentence has used for STALE sentences leaves on its own. They wait backstage and come back
# (same look) when the story mentions them again.
LIMIT = {"portrait": 3, "landscape": 4}
STALE = 2
HOST_SHIFT = 210            # content sits right of the host when the host is on
FOCUS_PAD = (440, 300)      # room around a focused thing (w, h): it fills most of the frame
FIT_PAD = (260, 240)        # room around everything when framing the whole area
FIT_ZOOM = (0.45, 1.6)      # zoom limits when framing the whole area


def _icon(name, fallback_text=""):
    name = str(name or "").strip().lower()
    return name if name in ICONS else guess_icon(fallback_text or name)


def _concept(action: dict) -> str:
    """What an item is drawn as (video/objects.py concept_for): never an icon (owner, 2026-12-10)."""
    from video import objects
    return objects.concept_for(action)


def _thing(concept, icon=None) -> str:
    """A drawn object's reference for the renderer: "obj:<library name>|<fallback icon>"."""
    from video import objects
    concept = " ".join(str(concept).split())[:60]
    return f"obj:{objects.slug(concept)}|{_icon(icon, concept)}"


_SET_WORDS = {"city": ("city", "street", "town", "road", "office", "shop", "store", "bank", "market"),
              "lab": ("lab", "science", "hospital", "clinic", "factory", "workshop", "kitchen"),
              "space": ("space", "planet", "orbit", "moon", "star", "galaxy", "rocket", "sky"),
              "datacenter": ("server", "data", "cloud", "network", "computer", "room", "vault")}


def _backdrop(place) -> str | None:
    """A standard set by name, or any place the script describes: drawn for this story (video/objects.py, kind
    "scene"), "scene:<library name>|<the standard set to fall back to>"."""
    from video import objects
    place = " ".join(str(place or "").split())[:80]
    if not place:
        return None
    if place in SETS:
        return place
    low = place.lower()
    fallback = next((k for k, words in _SET_WORDS.items() if any(w in low for w in words)), "circuit")
    return f"scene:{objects.slug(place)}|{fallback}"


def _short(text, words=4):
    return " ".join(str(text or "").split()[:words])


class Stage:
    def __init__(self, aspect: str = "landscape", seed: str = ""):
        view = VIEWS.get(aspect, VIEWS["landscape"])
        self.aspect = aspect if aspect in VIEWS else "landscape"
        self.view_w, self.view_h, self.max_row = view["w"], view["h"], view["max_row"]
        self.actors: dict[str, dict] = {}    # id -> definition (kind, icon, label, parent, area, order...)
        self.links: dict[tuple, dict] = {}
        self.area = 0
        self.layout = {0: "row"}
        self.host = None
        self.counter = 0
        self.dropping: set[str] = set()      # left behind by a pan; removed next beat
        self.mood = "calm"
        self.say = ""                        # the sentence being staged (a person's nationality can be in it)
        self.sets: dict[int, str] = {}
        self.seed = seed                     # makes each video's cast look different (video/cast.py)
        self.beat_no = 0
        self.used: dict[str, int] = {}       # id -> the last sentence that used it
        self.backstage: dict[str, dict] = {}  # things that left the stage, kept so they can come back as they were
        self.tones = 0                       # things: colours 1..4 in turn (the renderer's palette)
        self.cast = 0                        # characters: colours 0, 1, 2... so two robots never match
        self.notes: list[str] = []

    # ---------------------------------------------------------------- actions
    def _ensure(self, aid, spec=None):
        aid = str(aid)
        if aid not in self.actors:
            spec = spec or {}
            kind = spec.get("kind") if spec.get("kind") in KINDS else "icon"
            label = spec.get("label", aid.replace("_", " "))
            self.counter += 1
            if kind == "character":
                tone = self.cast
                self.cast += 1
            else:
                tone = 1 + self.tones % 4            # every palette has at least 5 colours (render/src/reel/heroes.tsx)
                self.tones += 1
            # every plain item is drawn, never an icon (owner, 2026-12-10): its "thing", else its label
            first = _thing(_concept({"add": aid, **spec})) if kind == "icon" else _icon(spec.get("icon"), f"{label} {aid}")
            self.actors[aid] = {"kind": kind, "icon": first,
                                "label": _short(label), "parent": None, "area": self.area,
                                "order": self.counter, "n": 1, "layout": "row", "tone": tone, "_id": aid}
            if kind == "character":
                role = "creature" if cast.is_thing(aid, label) else "human"
                self.actors[aid].update({"role": role, "mood": "calm", "pose": "talk", "_look": {},
                                         "costume": cast.look_for(role, None, self.seed, aid, self._hint(aid, label))})
        return self.actors[aid]

    def _hint(self, aid: str, label: str) -> str:
        """Where a person's nationality can be read from: their id and label first ("english_scientist"), else the
        sentence they appear in, when it names one region only (video/cast.py region_of)."""
        own = f"{aid.replace('_', ' ')} {label}"
        return own if cast.region_of(own) else self.say

    def _set_fields(self, a, spec):
        if "label" in spec:
            a["label"] = _short(spec["label"])
        if "icon" in spec and not str(a.get("icon", "")).startswith("obj:"):   # a drawn thing keeps its drawing
            a["icon"] = _icon(spec["icon"], a["label"])
        if spec.get("thing"):                      # an object drawn for this story (video/objects.py), icon as fallback
            a["icon"] = _thing(spec["thing"], spec.get("icon"))
        if "n" in spec:
            a["n"] = max(1, min(int(spec["n"]), 12))
        if "count" in spec:
            a["count"] = spec["count"]
        if "value" in spec:
            a["value"] = max(0.0, min(float(str(spec["value"]).rstrip("%")), 100.0)) if a["kind"] == "meter" else str(spec["value"])[:10]
        if "values" in spec:
            a["values"] = [float(v) for v in spec["values"]][:6]
            a["labels"] = [_short(x, 2) for x in spec.get("labels", a.get("labels", []))][:6]
        if spec.get("layout") in LAYOUTS:
            a["layout"] = spec["layout"]
        if spec.get("size") in SIZES or spec.get("size") == "normal":
            a["size"] = spec["size"]
        if a["kind"] == "character":
            role = str(spec.get("role") or "").lower()
            if role in ("human", "animal") and cast.is_thing(a["_id"], a["label"]):
                role = "creature"                  # "the browser" is a browser with a face, never a person
                if "icon" not in spec and "thing" not in spec:
                    a["icon"] = _icon(None, f"{a['label']} {a['_id']}")
            if isinstance(spec.get("look"), dict):  # what the script asked for this one, kept across sentences
                a["_look"] = {**a.get("_look", {}), **spec["look"]}
            if role in cast.ROLES and role != a["role"]:
                a["role"] = role
            if (role in cast.ROLES and role != a.get("_cast_role")) or isinstance(spec.get("look"), dict) or "label" in spec:
                a["_cast_role"] = a["role"]
                a["costume"] = cast.look_for(a["role"], a.get("_look"), self.seed, a["_id"], self._hint(a["_id"], a["label"]))
            if spec.get("mood") in MOODS:
                a["mood"] = spec["mood"]
            if spec.get("pose") in POSES:
                a["pose"] = spec["pose"]
            if spec.get("prop") in PROPS:
                a["prop"] = spec["prop"]
            elif spec.get("prop") == "none":
                a.pop("prop", None)
        if "words" in spec:
            a["words"] = [str(w)[:14] for w in spec["words"] if str(w).strip()][:8]
        if "lanes" in spec:
            lanes = []
            for lane in spec["lanes"][:4]:
                lane = lane if isinstance(lane, dict) else {"label": str(lane)}
                lanes.append({"label": _short(lane.get("label", ""), 3), "icon": _icon(lane.get("icon"), lane.get("label", "")),
                              "speed": max(1.0, min(float(lane.get("speed", 5)), 10.0))})
            a["lanes"] = lanes

    def _place(self, aid, spec):
        a = self.actors[aid]
        parent = spec.get("in")
        if parent is not None:
            parent = str(parent)
            if parent == aid or parent not in self.actors:
                parent = None
            elif self.actors[parent]["kind"] != "box":
                self.actors[parent]["kind"] = "box"
        if "in" in spec:
            a["parent"] = parent
        if spec.get("at") == "left":
            a["order"] = min((x["order"] for x in self.actors.values()), default=0) - 1
        elif spec.get("at") == "right":
            self.counter += 1
            a["order"] = self.counter
        for key, step in (("after", 0.5), ("before", -0.5)):        # {"after": id}: right next to that thing
            other = str(spec.get(key, ""))
            if other in self.actors and other != aid:
                self.actors[aid]["order"] = self.actors[other]["order"] + step
                self._renumber()
        a["area"] = self.actors[a["parent"]]["area"] if a["parent"] else self.area

    def _renumber(self):
        for i, k in enumerate(sorted(self.actors, key=lambda k: self.actors[k]["order"]), 1):
            self.actors[k]["order"] = i
        self.counter = len(self.actors)

    def _remove(self, aid, backstage: bool = False):
        aid = str(aid)
        if aid not in self.actors:
            return
        for child in [k for k, v in self.actors.items() if v["parent"] == aid]:
            if backstage:
                self.backstage[child] = self.actors[child]
            self._remove(child, backstage)
        if not backstage:
            self.backstage.pop(aid, None)
        del self.actors[aid]
        self.links = {k: v for k, v in self.links.items() if aid not in k}

    REFS = (("add", "set", "move", "link", "to", "from", "by", "check", "highlight", "focus", "remove", "into", "on", "around")
            + FX + tuple(motions.VERBS))

    def _refs(self, action: dict) -> list[str]:
        return [str(action[k]) for k in self.REFS if k in action and isinstance(action[k], (str, int))]

    def _touch(self, beat: dict, ids):
        for aid in ids:
            if aid in self.actors:
                self.used[aid] = self.beat_no
                beat.setdefault("touched", [])
                if aid not in beat["touched"]:
                    beat["touched"].append(aid)

    def _revive(self, aid: str):
        """Something that left the stage comes back (same look) when the story uses it again."""
        if aid in self.backstage and aid not in self.actors:
            a = self.backstage.pop(aid)
            self.counter += 1
            a.update(parent=None, area=self.area, order=self.counter)
            self.actors[aid] = a

    def tidy(self, beat: dict):
        """After a sentence: things unused for STALE sentences leave, then the least recently used leave until at
        most LIMIT are on stage. What this sentence used always stays."""
        limit = LIMIT.get(self.aspect, 4)
        touched = set(beat.get("touched", []))
        top = [k for k, v in self.actors.items() if v["parent"] is None and v["area"] == self.area and k not in self.dropping
               and v.get("held_by") not in self.actors]
        stale = [k for k in top if k not in touched and self.used.get(k, -1) < self.beat_no - STALE]
        keep = [k for k in top if k not in stale]
        spare = sorted((k for k in keep if k not in touched), key=lambda k: self.used.get(k, -1))
        while len(keep) > limit and spare:
            k = spare.pop(0)
            keep.remove(k)
            stale.append(k)
        stale += [k for k, v in self.actors.items() if v.get("held_by") in stale and k not in stale]   # in their hands
        for k in stale:
            self.backstage[k] = self.actors[k]
            self._remove(k, backstage=True)
            beat.setdefault("left", []).append(k)

    def apply(self, action: dict, beat: dict):
        if not isinstance(action, dict):
            return
        for aid in self._refs(action):
            if "add" not in action or aid != str(action["add"]):
                self._revive(aid)
        try:
            verb = motions.is_motion(action)
            if verb and "add" not in action and "set" not in action:
                self._motion(verb, action, beat)
            elif "add" in action:
                aid = str(action["add"])
                a = self._ensure(aid, action)
                self._set_fields(a, action)
                self._place(aid, action)
                if str(action.get("enter", "")).lower() in motions.ENTRANCES:   # arrives from a side, not a pop
                    a["enter"], a["enter_beat"] = str(action["enter"]).lower(), self.beat_no
            elif "remove" in action:
                self._remove(action["remove"])
            elif "move" in action:
                aid = str(action["move"])
                if aid in self.actors:
                    self._place(aid, action)
            elif "set" in action:
                aid = str(action["set"])
                if aid in self.actors:
                    self._set_fields(self.actors[aid], action)
            elif "link" in action:
                a, b = str(action["link"]), str(action.get("to", ""))
                if a != b and a in self.actors and b in self.actors:
                    flow = action.get("flow")
                    speed = action.get("speed") if action.get("speed") in ("slow", "normal", "fast") else "normal"
                    self.links[(a, b)] = {"from": a, "to": b, "label": _short(action.get("label", ""), 3),
                                          "flow": _icon(flow) if flow else None, "speed": speed}
            elif "unlink" in action:
                self.links.pop((str(action["unlink"]), str(action.get("to", ""))), None)
            elif "send" in action:
                self._send(action, beat)
            elif "check" in action:
                self._check(action, beat)
            elif "highlight" in action:
                if str(action["highlight"]) in self.actors:
                    beat["highlight"].append(str(action["highlight"]))
            elif "focus" in action:
                beat["focus"] = str(action["focus"])
            elif "layout" in action:
                if action["layout"] in LAYOUTS:
                    self.layout[self.area] = action["layout"]
            elif "pan" in action:
                keep = {str(k) for k in action.get("keep", [])}
                self.area += 1
                self.layout.setdefault(self.area, "row")
                for aid, a in self.actors.items():
                    if a["parent"] is None and aid not in keep:
                        self.dropping.add(aid)
                    elif a["parent"] is None:
                        a["area"] = self.area
                for aid, a in self.actors.items():         # children follow their box
                    if a["parent"]:
                        root = a
                        while root["parent"] and root["parent"] in self.actors:
                            root = self.actors[root["parent"]]
                        a["area"] = root["area"]
                beat["pan"] = True
                if _backdrop(action.get("backdrop")):
                    self.sets[self.area] = _backdrop(action.get("backdrop"))
            elif "host" in action:
                pose = action["host"]
                self.host = None if pose == "off" else (pose if pose in POSES else "talk")
            elif "caption" in action:
                beat["caption"] = _short(action["caption"], 5)
            elif "bigtext" in action:
                beat["bigtext"] = _short(action["bigtext"], 3).upper()
            elif "backdrop" in action:
                if _backdrop(action["backdrop"]):
                    self.sets[self.area] = _backdrop(action["backdrop"])
            elif "mood" in action:
                if action["mood"] in ("danger", "success", "calm"):
                    self.mood = action["mood"]
            elif any(k in action for k in FX):
                kind = next(k for k in FX if k in action)
                target = str(action[kind])
                if target in self.actors:
                    fx = {"type": kind, "id": target}
                    if kind == "stamp":
                        fx["mark"] = "no" if action.get("mark") == "no" else "yes"
                    beat["fx"].append(fx)
        except (TypeError, ValueError) as exc:
            self.notes.append(f"ignored {action}: {exc}")
        if "remove" not in action:
            self._touch(beat, self._refs(action))

    def _motion(self, verb: str, action: dict, beat: dict):
        """A verb from the action grammar (video/motions.py): queued for the renderer, plus what it changes for
        the sentences after it (who holds what, fill levels, sizes, lids, broken things)."""
        m = motions.clean(action, verb)
        aid = m["id"]
        if aid not in self.actors:
            self.notes.append(f"{verb} needs a thing on stage: {action}")
            return
        if verb in ("spin", "flip") and not motions.says_turning(self.say):
            # Pointing something out isn't a 360 (owner, 2026-12-09: "simply highlighting it would be enough"):
            # a spin or flip the sentence doesn't talk about becomes a highlight.
            beat.setdefault("highlight", []).append(aid)
            self.notes.append(f"{verb} on {aid} became a highlight (the sentence doesn't say it turns)")
            return
        for key in ("by", "to", "into", "from", "on", "around"):
            if key in m and m[key] not in self.actors and not (key == "by" and verb in ("grow", "shrink")) \
                    and not (key == "into" and verb == "transform"):          # transform names an object, not an actor
                m.pop(key)                                   # names nothing on stage: dropped, the rest still plays
        a = self.actors[aid]
        if verb == "pour" and a.get("kind") == "character":
            # A person or robot doesn't tip over like a jug (owner, 2026-12-13): it pours what it's holding, or the
            # renderer puts a jug in its hand (render/src/reel/motion.tsx).
            held = next((k for k, v in self.actors.items() if v.get("held_by") == aid and k != aid), None)
            if held:
                m["id"] = aid = held
                a = self.actors[aid]
        if m.get("stuff"):                                   # a built-in particle, or the real thing drawn for the story
            m["stuff"] = motions.builtin_stuff(m["stuff"]) or _thing(m["stuff"])
        if verb == "orbit" and not m.get("around"):
            self.notes.append(f"orbit needs something to circle: {action}")
            return
        holder = m.get("by") if verb == "hold" else m.get("to") if verb == "give" else None
        if verb in ("hold", "give"):
            if a["kind"] != "icon":                          # word tiles, numbers, charts aren't things to carry
                self.notes.append(f"{verb} is for objects, not {a['kind']}: {action}")
                return
            if not holder or self.actors[holder]["kind"] != "character" or holder == aid:
                self.notes.append(f"{verb} needs a character: {action}")
                return
            a["held_by"] = holder
            a["parent"] = None
        elif verb == "drop":
            a.pop("held_by", None)
        elif verb == "pour" and m.get("into"):
            t = self.actors[m["into"]]
            t["fill"] = min(1.0, t.get("fill", 0) + 0.6)
            t["fill_color"] = m.get("color") or t.get("fill_color") or "#5aa9ff"
        elif verb == "fill":
            a["fill"] = m.get("level", 0.8)
            a["fill_color"] = m.get("color") or a.get("fill_color") or "#5aa9ff"
        elif verb == "drain":
            a["fill"] = 0.0
        elif verb in ("grow", "shrink"):
            a["grow"] = round(max(0.35, min(2.6, a.get("grow", 1.0) * m["by"])), 3)
        elif verb in ("open", "close"):
            a["open"] = verb == "open"
        elif verb in ("break", "launch"):
            self.dropping.add(aid)                           # gone from the next sentence on
        if verb == "fall":                                   # it drops from where it is and stays down (no snap up)
            if a.get("sunk"):
                m["again"] = True                            # already down: a small bump where it lies
            a["sunk"] = True
        elif verb in ("float", "fly", "launch", "jump") and a.get("sunk"):
            a["sunk"] = False                                # lifted back up (smoothly, between the sentences)
        elif verb == "transform" and m.get("into"):
            a["icon"] = _thing(m["into"])
        elif verb == "run" and m.get("to"):
            self._place(aid, {"after": m["to"]})
        beat.setdefault("motions", []).append(m)

    def _send(self, action, beat):
        src, dst = str(action.get("from", "")), str(action.get("to", ""))
        if src == dst or src not in self.actors or dst not in self.actors:
            self.notes.append(f"send needs two different things on stage: {action}")
            return
        what = str(action["send"])
        act = {"type": "send", "from": src, "to": dst,
               "style": action.get("style") if action.get("style") in SEND_STYLES else "fly",
               "icon": _thing(_concept(action), action.get("icon") or what),
               "label": _short(action.get("label", ""), 3)}
        words = [str(w)[:10] for w in (action.get("words") or []) if str(w).strip()][:8]
        if words:
            act["words"] = words
        by = str(action.get("by", ""))
        if by in self.actors and self.actors[by]["kind"] == "character":
            act["by"] = by
        beat["acts"].append(act)

    def _check(self, action, beat):
        target = str(action["check"])
        a = self.actors.get(target)
        if not a or a["kind"] != "words":
            self.notes.append(f"check needs a words thing: {action}")
            return
        n = len(a.get("words") or [a["label"]])
        marks = ["no" if m == "no" else "yes" for m in (action.get("marks") or [])][:n]
        act = {"type": "check", "id": target, "marks": marks + ["yes"] * (n - len(marks))}
        by = str(action.get("by", ""))
        if by in self.actors and self.actors[by]["kind"] == "character":
            act["by"] = by
        beat["acts"].append(act)

    # ---------------------------------------------------------------- layout
    def _size(self, aid) -> tuple[float, float]:
        a = self.actors[aid]
        kind = a["kind"]
        if kind == "box":
            kids = self._children(aid)
            if not kids:
                return 420, 300
            sizes = [self._size(k) for k in kids]
            if a.get("layout") == "column":
                w = max(s[0] for s in sizes)
                h = sum(s[1] for s in sizes) + GAP * 0.5 * (len(sizes) - 1)
            else:
                w = sum(s[0] for s in sizes) + GAP * 0.5 * (len(sizes) - 1)
                h = max(s[1] for s in sizes)
            return w + 2 * BOX_PAD, h + 2 * BOX_PAD + BOX_TITLE
        if kind == "bars":
            return 620, 440
        if kind == "meter":
            return 520, 380
        k = SIZES.get(a.get("size"), 1.0) * a.get("grow", 1.0)
        if kind == "number":
            return 440 * k, 260 * k
        if kind == "character":
            base = (330, 600) if a.get("role", "human") == "human" else (360, 560)
            return base[0] * k, base[1] * k
        if kind == "words":
            words = a.get("words") or [a["label"]]
            return sum(len(w) * 28 + 92 for w in words) + 24 * (len(words) - 1), 210     # tile: ~28px a letter + padding
        if kind == "race":
            return 1300, 150 * max(1, len(a.get("lanes", []))) + 110
        if kind == "conveyor":
            return 1250, 400
        n = a.get("n", 1)
        if n > 1:
            cols = math.ceil(math.sqrt(n))
            rows = math.ceil(n / cols)
            return max(300, cols * 120), rows * 120 + 70
        if str(a.get("icon", "")).startswith("obj:"):      # a drawn object holds its own next to the characters
            return 420 * k, 460 * k
        return 300 * k, 320 * k

    def _children(self, aid):
        return sorted((k for k, v in self.actors.items() if v["parent"] == aid), key=lambda k: self.actors[k]["order"])

    def _arrange(self, ids, sizes, mode, cx, cy, gap=GAP):
        """Centre positions for `ids` around (cx, cy)."""
        out = {}
        n = len(ids)
        if not n:
            return out
        if mode == "circle" and n > 2:
            out[ids[0]] = (cx, cy)
            r = max(max(sizes[i]) for i in ids) * 1.35 + gap
            for k, i in enumerate(ids[1:]):
                ang = -math.pi / 2 + 2 * math.pi * k / (n - 1)
                out[i] = (cx + math.cos(ang) * r * 1.35, cy + math.sin(ang) * r)
            return out
        if mode == "grid":
            cols = math.ceil(math.sqrt(n)) if mode == "grid" else math.ceil(n / 2)
            cw = max(sizes[i][0] for i in ids) + gap
            ch = max(sizes[i][1] for i in ids) + gap
            rows = math.ceil(n / cols)
            for k, i in enumerate(ids):
                r, c = divmod(k, cols)
                out[i] = (cx + (c - (cols - 1) / 2) * cw, cy + (r - (rows - 1) / 2) * ch)
            return out
        if mode == "row" and n > (2 if self.aspect == "landscape" else 1) and sum(sizes[i][0] for i in ids) + gap * (n - 1) > self.max_row:
            rows, cur, width = [], [], 0.0                # wrap: greedy lines no wider than the view allows
            for i in ids:
                if cur and width + gap + sizes[i][0] > self.max_row:
                    rows.append(cur)
                    cur, width = [], 0.0
                width += (gap if cur else 0) + sizes[i][0]
                cur.append(i)
            rows.append(cur)
            heights = [max(sizes[i][1] for i in r) for r in rows]
            y = cy - (sum(heights) + gap * (len(rows) - 1)) / 2
            for r, h in zip(rows, heights):
                out.update(self._arrange(r, sizes, "row", cx, y + h / 2, gap))
                y += h + gap
            return out
        horizontal = mode != "column"
        total = sum(sizes[i][0 if horizontal else 1] for i in ids) + gap * (n - 1)
        pos = -total / 2
        floor = max(sizes[i][1] for i in ids) / 2          # a row stands on one floor: bottoms line up
        for i in ids:
            span = sizes[i][0 if horizontal else 1]
            centre = pos + span / 2
            out[i] = (cx + centre, cy + floor - sizes[i][1] / 2) if horizontal else (cx, cy + centre)
            pos += span + gap
        return out

    PORTRAIT_GAP = 70

    def _arrange_tall(self, ids, sizes, cx, cy):
        """A tall phone screen (owner, 2026-12-07: "plan ahead for Shorts... multiple items in a single row look too
        small"): tries one row, two then the rest, and one on top with the rest below, and keeps whichever lets the
        camera show the things biggest. Each row stands on its own floor, centred."""
        gap = self.PORTRAIT_GAP
        n = len(ids)
        splits = [[ids]]
        if n >= 2:
            splits.append([ids[:1], ids[1:]])
        if n >= 3:
            splits.append([ids[:2], ids[2:]])

        def zoom(rows):
            width = max(sum(sizes[i][0] for i in r) + gap * (len(r) - 1) for r in rows)
            height = sum(max(sizes[i][1] for i in r) for r in rows) + gap * (len(rows) - 1)
            return min(self.view_w / (width + FIT_PAD[0]), self.view_h / (height + FIT_PAD[1])), width, height

        best = max(splits, key=lambda rows: zoom(rows)[0])
        _, _, height = zoom(best)
        out = {}
        y = cy - height / 2
        for r in best:
            h = max(sizes[i][1] for i in r)
            out.update(self._arrange(r, sizes, "row", cx, y + h / 2, gap))
            y += h + gap
        return out

    def snapshot(self, beat: dict) -> dict:
        sizes = {aid: self._size(aid) for aid in self.actors}
        pos = {}
        areas = sorted({a["area"] for a in self.actors.values()})
        for area in areas:
            top = sorted((k for k, v in self.actors.items() if v["parent"] is None and v["area"] == area
                          and v.get("held_by") not in self.actors), key=lambda k: self.actors[k]["order"])
            if len(top) > MAX_ON_STAGE and area == self.area:
                self.notes.append(f"{len(top)} things on stage (more than {MAX_ON_STAGE})")
            cx, cy = area * AREA_STEP + self.view_w / 2, self.view_h / 2
            if self.aspect == "portrait" and self.layout.get(area, "row") == "row" and len(top) > 1:
                pos.update(self._arrange_tall(top, sizes, cx, cy))
            else:
                pos.update(self._arrange(top, sizes, self.layout.get(area, "row"), cx, cy))

        def place_children(box):
            kids = self._children(box)
            if not kids:
                return
            bx, by = pos[box]
            inner_cy = by + BOX_TITLE / 2
            mode = "column" if self.actors[box].get("layout") == "column" else "row"
            pos.update(self._arrange(kids, sizes, mode, bx, inner_cy, gap=GAP * 0.5))
            for k in kids:
                place_children(k)

        for aid, a in self.actors.items():
            if a["parent"] is None:
                place_children(aid)
        for aid, a in self.actors.items():                   # held things go where their holder is (the hand is drawn)
            holder = a.get("held_by")
            if holder in pos:
                pos[aid] = pos[holder]
                hold = sizes[holder][1] * 0.34
                sizes[aid] = (hold, hold + 40)

        actors = {}
        for aid, a in self.actors.items():
            if aid not in pos:
                continue
            x, y = pos[aid]
            w, h = sizes[aid]
            item = {"x": round(x, 1), "y": round(y, 1), "w": round(w), "h": round(h), "kind": a["kind"],
                    "icon": a["icon"], "label": a["label"], "n": a.get("n", 1), "z": self._depth(aid),
                    "hl": aid in beat["highlight"]}
            for key in ("count", "value", "values", "labels", "role", "mood", "pose", "words", "lanes", "size", "tone", "prop",
                        "costume", "held_by", "fill", "fill_color", "open", "sunk"):
                if key in a:
                    item[key] = a[key]
            if a.get("enter") and a.get("enter_beat") == self.beat_no:
                item["enter"] = a["enter"]
            actors[aid] = item
        links = [l for l in self.links.values() if l["from"] in actors and l["to"] in actors
                 and l["from"] not in self.dropping and l["to"] not in self.dropping]    # no arrows stretched across a pan
        camera = self._camera(actors, beat)
        self._mark_cut(actors, camera)
        return {"actors": actors, "links": links, "camera": camera,
                "host": self.host, "caption": beat.get("caption"), "bigtext": beat.get("bigtext"),
                "fx": [f for f in beat["fx"] if f["id"] in actors], "mood": self.mood,
                "acts": [a for a in beat["acts"] if all(a.get(k) in actors for k in ("from", "to", "id", "by") if k in a)],
                "motions": motions.schedule([m for m in beat.get("motions", []) if m["id"] in actors]),
                # what this sentence is about (the renderer dims the rest a little, so the eye goes there)
                "touched": sorted({self._root(t) for t in beat.get("touched", []) if t in actors}),
                "set": self.sets.setdefault(self.area, SETS[self.area % len(SETS)]), "area": self.area}

    def _mark_cut(self, actors, cam):
        """Flag things the frame edge would slice (partly in view); the renderer fades them out."""
        hw, hh = self.view_w / 2 / cam["zoom"], self.view_h / 2 / cam["zoom"]
        vx0, vx1, vy0, vy1 = cam["x"] - hw, cam["x"] + hw, cam["y"] - hh, cam["y"] + hh
        tol = 8 / cam["zoom"]
        for a in actors.values():
            x0, x1 = a["x"] - a["w"] / 2, a["x"] + a["w"] / 2
            y0, y1 = a["y"] - a["h"] / 2, a["y"] + a["h"] / 2
            inside = x0 >= vx0 - tol and x1 <= vx1 + tol and y0 >= vy0 - tol and y1 <= vy1 + tol
            outside = x1 <= vx0 or x0 >= vx1 or y1 <= vy0 or y0 >= vy1
            a["cut"] = not inside and not outside
        for aid, a in actors.items():                 # a sliced box takes its contents with it
            parent = self.actors[aid]["parent"]
            while parent and parent in actors:
                if actors[parent]["cut"]:
                    a["cut"] = True
                    break
                parent = self.actors[parent]["parent"]

    def _root(self, aid):
        a = aid
        while self.actors.get(a, {}).get("parent") and self.actors[a]["parent"] in self.actors:
            a = self.actors[a]["parent"]
        return a

    def _depth(self, aid):
        d, a = 0, self.actors[aid]
        while a["parent"] and a["parent"] in self.actors:
            d += 1
            a = self.actors[a["parent"]]
        return d

    def _camera(self, actors, beat):
        cam = self._frame(actors, beat)
        # Leave room for on-screen text: a caption sits at the bottom, big words at the top. (Portrait keeps them
        # outside the stage's band already.)
        nudge = 0 if self.aspect == "portrait" else (110 if beat.get("caption") else 0) - (90 if beat.get("bigtext") else 0)
        cam["y"] = round(cam["y"] + nudge / cam["zoom"], 1)
        return cam

    def _frame(self, actors, beat):
        focus = beat.get("focus")
        if not focus:                              # a spotlight also points the camera at its target
            focus = next((f["id"] for f in beat.get("fx", []) if f["type"] == "spotlight"), None)
        if focus and focus != "all" and focus in actors:
            a = actors[focus]
            room_w = self.view_w - (2 * HOST_SHIFT if self.host else 0)
            zoom = min(room_w / (a["w"] + FOCUS_PAD[0]), self.view_h / (a["h"] + FOCUS_PAD[1]), 2.2)
            cx = a["x"] - (HOST_SHIFT / zoom if self.host else 0)        # keep clear of the host, as for "all"
            return {"x": round(cx, 1), "y": a["y"], "zoom": round(zoom, 3)}
        here = [a for aid, a in actors.items() if self.actors[aid]["area"] == self.area and a["z"] == 0
                and aid not in self.dropping]
        if not here:
            return {"x": self.area * AREA_STEP + self.view_w / 2, "y": self.view_h / 2, "zoom": 1.0}
        x0 = min(a["x"] - a["w"] / 2 for a in here)
        x1 = max(a["x"] + a["w"] / 2 for a in here)
        y0 = min(a["y"] - a["h"] / 2 for a in here)
        y1 = max(a["y"] + a["h"] / 2 for a in here)
        room_w = self.view_w - (2 * HOST_SHIFT if self.host else 0)
        zoom = max(FIT_ZOOM[0], min(room_w / (x1 - x0 + FIT_PAD[0]), self.view_h / (y1 - y0 + FIT_PAD[1]), FIT_ZOOM[1]))
        cx = (x0 + x1) / 2 - (HOST_SHIFT / zoom if self.host else 0)
        return {"x": round(cx, 1), "y": round((y0 + y1) / 2, 1), "zoom": round(zoom, 3)}


def compile_beats(beats: list[dict], aspect: str = "landscape", seed: str = "") -> tuple[list[dict], list[str]]:
    """One stage state per beat ({"say", "do": [actions]} in, states out). `seed` (the video's title) rolls the
    looks the script didn't choose, so every video's cast is different."""
    stage = Stage(aspect, seed)
    states = []
    for b in beats:
        stage.say = b.get("say", "")
        for aid in list(stage.dropping):          # left behind by last beat's pan: gone now
            stage._remove(aid)
        stage.dropping.clear()
        beat = {"highlight": [], "fx": [], "acts": [], "motions": []}
        for action in b.get("do") or []:
            stage.apply(action, beat)
        if not (b.get("do") or []):
            stage.notes.append(f"no action for: {b.get('say', '')[:60]}")
        stage.tidy(beat)
        states.append(stage.snapshot(beat))
        stage.beat_no += 1
    return states, stage.notes


def prompt_menu() -> str:
    """The stage vocabulary for the script writer, built from the same lists the stage validates against."""
    from script.scenes import ICONS

    from video import objects

    return f"""STAGE ACTIONS ("do": a list of these JSON objects per sentence; ids are short names you invent, like "bot" or "mem"):
- {{"add": id, "kind": "icon", "thing": "the exact object, 1-4 words", "icon": ICON, "label": "1-3 words"}}   a thing
     "thing" is drawn for THIS story if it isn't in the library yet (e.g. "cracked phone
     screen", "rocket engine"), so name exactly what the sentence means; "icon" is only the fallback. Every new object gets
     its own exact "thing" (never one drawing standing in for something else). Library: {objects.menu()}
- {{"add": id, "kind": "character", "role": ROLE, "look": {{...}}, "label": "...", "mood": MOOD, "pose": POSE, "prop": PROP, "size": "small"|"big"}}
     CAST FROM THE STORY, and make it varied: people dressed for their part, animals, living objects, robots ONLY for
     AI/machines. Give "look" the parts that matter (a hacker: {{"outfit": "hoodie", "face": "mask"}}; a CEO: {{"outfit":
     "suit"}}); the rest is chosen randomly. A creature is the thing itself come alive: give it "icon" (e.g. a nervous
     toaster: {{"role": "creature", "thing": "toaster", "icon": "box"}}). Software, devices, companies and data are
     ALWAYS creatures or things, never people.
- {{"add": id, "kind": "words", "words": ["The", "cat"], "label": "..."}}   word tiles: ONLY the literal example text being
     processed (an example sentence's words/tokens, a password, a query), never labels or concepts
- {{"add": id, "kind": "number", "value": "$30,000", "label": "..."}}       a big number: ONLY the one number the Short is
     about, at most once per Short; show other amounts through the picture
- {{"add": id, "kind": "bars", "label": "...", "values": [1, 2.5], "labels": ["before", "after"]}}   a bar chart
- {{"add": id, "kind": "meter", "value": 80, "label": "..."}}              a gauge (0-100)
- {{"add": id, "kind": "race", "label": "...", "lanes": [{{"label": "...", "icon": ICON, "speed": 1-10}}]}}   who is faster
- {{"add": id, "kind": "conveyor", "words": [...], "label": "..."}}         items riding a belt
- placement on "add": "at": "left"|"right", or "after"/"before": other id
- {{"set": id, ...any of label/mood/pose/prop/words/values/value...}}    change a thing that's already there
- {{"remove": id}}   (keep at most 3 things on stage at once: remove what the story is done with)
- {{"send": "brain", "thing": "...", "from": id, "to": id, "style": "haul"|"stream"|"throw"|"fly", "words": [...], "by": character_id}}
     SHOW THE VERB: haul = dragged out of one thing into another; stream = a flood of items; throw = into a bin; fly = a zip
- {{"check": words_id, "marks": ["yes","no",...], "by": character_id}}    a red pen ticks/crosses each word
- {{"link": id, "to": id, "speed": "slow"|"normal"|"fast", "flow": ICON}}   an energy beam with packets   {{"unlink": id, "to": id}}
- {{"focus": id | "all"}}   camera on one thing   {{"highlight": id}}   {{"caption": "2-5 words"}} (sparingly)
- drama (this sentence only): {{"slam": id}} {{"burst": id}} {{"stamp": id, "mark": "yes"|"no"}} {{"shake": id}} {{"glitch": id}}
  {{"spotlight": id}} {{"bigtext": "1-3 WORDS"}}
- {{"mood": "danger"|"success"|"calm"}} (screen tint, lasts)
- {{"backdrop": "the PLACE this happens, a few words"}} e.g. "a cosy kitchen at night", "a bank vault", "a rocket launch
  pad": drawn for this story; change it when the story moves somewhere else. {{"pan": true, "keep": [ids],
  "backdrop": "..."}} moves on to a fresh area with a new place.
Characters act by themselves around sends and checks (strain, inspect, look at the action).

ACTIONS (the heart of every sentence: they combine freely, several per sentence, each optionally timed with "at"/"dur"):
{motions.menu()}
Example, "she pours coffee into her mug and spills it everywhere": {{"hold": "pot", "by": "her"}},
{{"pour": "pot", "into": "mug", "stuff": "drops", "color": "#6b4423"}}, {{"emit": "mug", "stuff": "drops", "at": 0.7}},
{{"set": "her", "mood": "shocked"}}. Only a container pours (a pot, jug, bucket, bottle): a person or robot holds one
and pours IT, never pours itself.
ICON: {", ".join(ICONS)}
ROLE: {", ".join(cast.ROLES)}
LOOK parts by role:
{cast.menu()}
MOOD: {", ".join(sorted(MOODS))}
POSE: {", ".join(POSES)}
PROP: {", ".join(sorted(PROPS))}, none
Standard backdrops (if no place fits): {", ".join(SETS)}"""


def lead_character(beats: list[dict], seed: str = "") -> dict | None:
    """The first character the video brings on, built exactly as the video draws it (same seed): the thumbnail's
    star. {"role", "costume", "icon"}, or None when the story has no characters."""
    states, _ = compile_beats(beats, "portrait", seed)
    for state in states:
        for a in state["actors"].values():                 # in the order they came on stage
            if a["kind"] == "character":
                return {"role": a.get("role", "human"), "costume": a.get("costume", {}), "icon": a["icon"]}
    return None
