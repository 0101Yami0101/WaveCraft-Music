"""
Tests for services/song_brief.py: the roll's no-repeat memory, the overlap
check, and the fallbacks that keep the daily run going. The LLM is mocked
and the history file lives in a temp folder.

    python -m unittest tests.test_song_brief -v
"""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import song_brief as sb


class _TempHistory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(sb, "HISTORY_PATH", Path(self._tmp.name) / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)


class RollTests(_TempHistory):
    def test_picks_are_distinct_and_complete(self):
        rng = random.Random(1)
        for _ in range(50):
            r = sb.roll({}, rng)
            self.assertIn(len(r["genres"]), (1, 2, 3))
            self.assertEqual(len(set(r["genres"])), len(r["genres"]))
            self.assertEqual(len(set(r["instrument"])), 2)
            self.assertEqual(len(set(r["mood"])), 2)
            self.assertEqual(r["tempo"], sb.tempo_name(r["bpm"]))

    def test_every_song_is_one_of_the_five_families(self):
        rng = random.Random(2)
        for _ in range(300):
            r = sb.roll({}, rng)
            family = sb.FAMILIES[r["family"]]
            primary = r["genres"][0]
            self.assertIn(primary, family["subgenres"])
            lo, hi = family["subgenres"][primary]
            self.assertTrue(lo <= r["bpm"] <= hi, (primary, r["bpm"]))
            self.assertIn(r["vocals"], family["vocals"])
            self.assertTrue(set(r["instrument"]) <= set(family["instrument"]))
            self.assertTrue(set(r["genres"]) <= set(sb.GENRES))
            own = [g for g in r["genres"] if sb.family_of(g) == r["family"]]
            self.assertLessEqual(len(r["genres"]) - len(own), 1)    # at most one crossover
            if r["time_signature"] in sb.ODD_METERS:
                self.assertIn(primary, sb.ODD_METER_GENRES)

    def test_families_rotate(self):
        random.seed(5)
        families = []
        for _ in range(12):
            r = sb.roll()
            self.assertNotIn(r["family"], families[-sb.AVOID_RECENT_FAMILIES:])
            families.append(r["family"])
            sb.remember(r, sb.template_brief(r))
        self.assertEqual(set(families), set(sb.FAMILIES))

    def test_every_subgenre_lands_in_its_own_youtube_playlist(self):
        import tomllib
        profile = Path(__file__).resolve().parent.parent / "profiles" / "wavecraft.toml"
        rules = tomllib.loads(profile.read_text(encoding="utf-8"))["platforms"]["youtube"]["playlists"]
        for key, family in sb.FAMILIES.items():
            for genre in family["subgenres"]:
                matched = [t for t, words in rules.items() if any(w in genre.lower() for w in words)]
                self.assertIn(family["label"].upper(), matched, genre)

    def test_against_the_grain_songs_avoid_the_familys_usual_emotion(self):
        rng = random.Random(6)
        rolls = [sb.roll({}, rng) for _ in range(400)]
        against = [r for r in rolls if r["against_grain"]]
        self.assertTrue(0.5 < len(against) / len(rolls) < 0.7)
        for r in against:
            self.assertNotIn(r["mood"][0], sb.USUAL[r["family"]]["moods"])
            self.assertNotEqual(r["mood"][0], r["mood"][1])
            self.assertIn("AGAINST the grain", sb.describe(r))
        straight = [r for r in rolls if not r["twist"]]
        self.assertTrue(0.15 < len(straight) / len(rolls) < 0.35)
        for r in rolls:
            self.assertIn(r["angle"], sb.AXES["angle"])
            self.assertIn(sb.USUAL[r["family"]]["lyrics"], sb.describe(r))

    def test_lyric_prompts_carry_the_emotion(self):
        from services import lyric_writer as lw
        r = sb.roll({}, random.Random(12))
        r.update(against_grain=True, mood=["depressed", "tender"], family="metal",
                 genres=["doom metal"])
        text = lw._must_state(r)
        self.assertIn("depressed", text)
        self.assertIn("rising up", text)          # metal's usual lyric, named so it's avoided

    def test_brief_names_the_family_and_subgenres(self):
        r = sb.roll({}, random.Random(8))
        text = sb.template_brief(r)
        self.assertIn(sb.family_label(r), text)
        for genre in r["genres"]:
            self.assertIn(genre, text)

    def test_consecutive_songs_share_no_genre_theme_or_instrument(self):
        random.seed(7)
        seen = {"genres": [], "theme": [], "instrument": []}
        for _ in range(8):
            r = sb.roll()
            for key in seen:
                values = r[key] if isinstance(r[key], list) else [r[key]]
                for v in values:
                    self.assertNotIn(v, seen[key], f"{key} repeated: {v}")
                seen[key].extend(values)
            sb.remember(r, sb.template_brief(r))

    def test_falls_back_to_full_list_when_everything_is_recent(self):
        history = {"genres": list(sb.GENRES)}
        r = sb.roll(history, random.Random(3))
        self.assertTrue(set(r["genres"]) <= set(sb.GENRES))


class SimilarityTests(unittest.TestCase):
    def test_identical_and_unrelated(self):
        a = "Gritty delta blues with slide guitar about a lighthouse keeper at night"
        b = "Glossy K-pop with supersaw synths about a carnival in the desert"
        self.assertAlmostEqual(sb.similarity(a, a), 1.0)
        self.assertLess(sb.similarity(a, b), 0.1)

    def test_shared_music_words_do_not_count(self):
        a = "A song with vocals, a chorus, drums and a bridge"
        b = "This track has vocals, verses, drums and a chorus"
        self.assertEqual(sb.similarity(a, b), 0.0)


class MakeBriefTests(_TempHistory):
    def test_uses_llm_brief_when_fresh(self):
        text = "A slow doom metal crawl about an old photograph, " * 2
        with mock.patch.object(sb.llm, "chat_json", return_value={"brief": text}):
            brief, roll = sb.make_brief()
        self.assertEqual(brief, " ".join(text.split()))
        self.assertIn("genres", roll)

    def test_llm_failure_falls_back_to_template(self):
        with mock.patch.object(sb.llm, "chat_json", side_effect=RuntimeError("down")):
            brief, roll = sb.make_brief()
        self.assertEqual(brief, sb.template_brief(roll))
        for genre in roll["genres"]:
            self.assertIn(genre, brief)

    def test_near_copy_of_recent_brief_is_rerolled_then_templated(self):
        old = "Moody shoegaze with fuzz bass about racing the sunrise on a motorbike, hazy and wistful"
        sb._save_history({"briefs": [old]})
        with mock.patch.object(sb.llm, "chat_json", return_value={"brief": old}) as chat:
            brief, roll = sb.make_brief()
        self.assertEqual(chat.call_count, sb.MAX_REROLLS)
        self.assertEqual(brief, sb.template_brief(roll))

    def test_remember_keeps_recent_briefs_only(self):
        for i in range(sb.RECENT_BRIEFS + 5):
            r = sb.roll()
            sb.remember(r, f"brief {i}")
        briefs = sb._load_history()["briefs"]
        self.assertEqual(len(briefs), sb.RECENT_BRIEFS)
        self.assertEqual(briefs[-1], f"brief {sb.RECENT_BRIEFS + 4}")


if __name__ == "__main__":
    unittest.main()
