"""
Tests for local_art.py: editing a song's details and prompts in Notepad,
and uploading images by hand. No network, no browser, no Modal, no real
editor: the queue, ChatGPT, the cloud save and the upload are faked, and a
fake editor edits the file the way a person would.

    python -m unittest tests.test_local_art -v
"""
import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import local_art
from chatgpt.crawler import build_prompts
from local_art import SKIP, Edit

SCENE = ("A dark-fantasy sorceress with long silver hair and a black leather coat stands in a "
         "ruined cathedral, gold sparks drifting around her. Silver chains.")
SONG = {"run_id": "run-a", "status": "awaiting_art", "song_name": "Song A", "genre": "Metal", "scene": SCENE,
        "created_at": 0, "tagline": "Wings That Never Came", "tags": ["anime music", "metal"],
        "description": "A heavy song about falling.\n\nSecond paragraph."}
SONG_B = {"run_id": "run-b", "status": "ready", "song_name": "Song B", "genre": "Rock", "scene": "Another scene.",
          "created_at": 0, "tagline": "", "tags": [], "description": "About something."}
BG0, TH0 = build_prompts(SCENE, "Song A")


def editor(change, took=60.0):
    """A fake `_run_editor`: applies `change(text) -> text` to the file, as if you'd saved it."""
    opened = []

    def run(path):
        opened.append(Path(path))
        text = Path(path).read_bytes().decode("utf-8-sig")
        Path(path).write_bytes(change(text).encode("utf-8"))        # bytes: no newline translation, like a real editor
        return took
    run.opened = opened
    return run


def edit(song, change, took=60.0, ask=None):
    said = []
    fake = editor(change, took)
    with mock.patch.object(local_art, "_run_editor", fake):
        result = local_art.edit_song_prompts(song, ask=ask or (lambda _: ""), say=said.append)
    return result, "\n".join(said), fake


class FileFormat(unittest.TestCase):
    def test_unedited_file_reads_back_to_the_exact_originals(self):
        block, bg, thumb = local_art.parse_prompt_file(local_art.prompt_file_text(SONG, BG0, TH0))
        self.assertEqual(bg, " ".join(BG0.split()))
        self.assertEqual(thumb, TH0.strip())
        self.assertEqual(local_art.parse_details(block, SONG), {})            # nothing counts as changed

    def test_file_shows_details_and_both_whole_prompts(self):
        text = local_art.prompt_file_text(SONG, BG0, TH0)
        for needle in (local_art.DETAILS_MARK, local_art.BG_MARK, local_art.TH_MARK, "Name: Song A",
                       "Genre: Metal", "Catchy line: Wings That Never Came", "Tags: anime music, metal",
                       "Second paragraph.", "Scene to illustrate:", "silver hair", "BACK: the atmospheric scene"):
            self.assertIn(needle, text)
        background_part = text.split(local_art.TH_MARK)[0]
        self.assertTrue(all(len(line) <= 110 for line in background_part.splitlines()))   # fits a window

    def test_windows_line_endings_are_fine(self):
        text = local_art.prompt_file_text(SONG, BG0, TH0).replace("\n", "\r\n")
        block, _, _ = local_art.parse_prompt_file(text)
        self.assertEqual(local_art.parse_details(block, SONG), {})

    def test_hash_inside_a_prompt_is_not_treated_as_a_comment(self):
        _, bg, _ = local_art.parse_prompt_file(local_art.prompt_file_text(SONG, BG0 + " #1 hit", TH0))
        self.assertTrue(bg.endswith("#1 hit"))

    def test_emptied_file_means_skip(self):
        self.assertIs(local_art.parse_prompt_file(""), SKIP)
        self.assertIs(local_art.parse_prompt_file("# just the instructions\n\n"), SKIP)

    def test_damaged_files_are_errors_not_skips(self):
        full = local_art.prompt_file_text(SONG, BG0, TH0)
        for broken in (full.replace(local_art.TH_MARK, ""), full.replace(local_art.BG_MARK, ""),
                       "some text with no markers", f"{local_art.TH_MARK}\nb\n{local_art.BG_MARK}\na",
                       f"{local_art.BG_MARK}\n\n{local_art.TH_MARK}\nthumb"):
            with self.assertRaises(ValueError):
                local_art.parse_prompt_file(broken)

    def test_deleting_the_details_section_just_leaves_details_alone(self):
        text = local_art.prompt_file_text(SONG, BG0, TH0)
        without = text[:text.index(local_art.DETAILS_MARK)] + text[text.index(local_art.BG_MARK):]
        block, _, _ = local_art.parse_prompt_file(without)
        self.assertIsNone(block)

    def test_old_cloud_app_without_detail_fields_gets_no_details_section(self):
        old = {k: v for k, v in SONG.items() if k not in ("tagline", "tags", "description")}
        self.assertNotIn(local_art.DETAILS_MARK, local_art.prompt_file_text(old, BG0, TH0))


class Details(unittest.TestCase):
    def test_each_detail_can_be_changed_on_its_own(self):
        text = local_art.details_text(SONG)
        self.assertEqual(local_art.parse_details(text.replace("Name: Song A", "Name:  New  Name "), SONG),
                         {"song_name": "New Name"})
        self.assertEqual(local_art.parse_details(text.replace("Genre: Metal", "genre: Symphonic Metal"), SONG),
                         {"genre": "Symphonic Metal"})
        self.assertEqual(local_art.parse_details(text.replace("Wings That Never Came", "Falling Up"), SONG),
                         {"tagline": "Falling Up"})
        self.assertEqual(local_art.parse_details(text.replace("anime music, metal", "#a, b ,, c"), SONG),
                         {"tags": ["a", "b", "c"]})

    def test_description_keeps_its_paragraphs_and_can_hold_colons(self):
        text = local_art.details_text(SONG).replace("Second paragraph.", "Name: not a field\n\nThird.")
        self.assertEqual(local_art.parse_details(text, SONG),
                         {"description": "A heavy song about falling.\n\nName: not a field\n\nThird."})

    def test_blank_catchy_line_and_tags_are_allowed(self):
        text = local_art.details_text(SONG).replace("Wings That Never Came", "").replace("anime music, metal", "")
        self.assertEqual(local_art.parse_details(text, SONG), {"tagline": "", "tags": []})

    def test_blank_name_or_genre_is_refused(self):
        text = local_art.details_text(SONG)
        with self.assertRaisesRegex(ValueError, "needs a name"):
            local_art.parse_details(text.replace("Name: Song A", "Name:"), SONG)
        with self.assertRaisesRegex(ValueError, "needs a genre"):
            local_art.parse_details(text.replace("Genre: Metal", "Genre: "), SONG)

    def test_a_deleted_line_leaves_that_detail_alone(self):
        text = "\n".join(ln for ln in local_art.details_text(SONG).splitlines() if not ln.startswith("Genre"))
        self.assertEqual(local_art.parse_details(text, SONG), {})

    def test_youtube_title(self):
        self.assertEqual(local_art.youtube_title(SONG), "Song A - Metal - Wings That Never Came")
        self.assertEqual(local_art.youtube_title(SONG_B), "Song B - Rock")


class EditOneSong(unittest.TestCase):
    def test_unchanged_means_nothing_to_do(self):
        result, said, fake = edit(SONG, lambda t: t)
        self.assertEqual(result, Edit(None, {}))
        self.assertEqual(len(fake.opened), 1)

    def test_changing_a_few_words_in_the_scene_takes_effect(self):
        result, _, _ = edit(SONG, lambda t: t.replace("silver hair", "white hair"))
        bg, thumb = result.prompts
        self.assertIn("white hair", bg)
        self.assertEqual(bg.replace("white hair", "silver hair"), BG0)   # nothing else moved
        self.assertEqual(thumb, TH0)                                      # untouched prompt comes back verbatim
        self.assertEqual(result.details, {})

    def test_renaming_the_song_also_renames_it_on_the_thumbnail(self):
        result, _, _ = edit(SONG, lambda t: t.replace("Name: Song A", "Name: Falling Star"))
        self.assertEqual(result.details, {"song_name": "Falling Star"})
        self.assertIsNone(result.prompts)        # standard prompts, which will be built with the new name

        # ...and when the thumbnail prompt was hand-edited too, the new name is carried into it.
        result, _, _ = edit(SONG, lambda t: t.replace("Name: Song A", "Name: Falling Star")
                                             .replace("large, bold", "huge, bold"))
        self.assertIn("exactly 'Falling Star'", result.prompts[1])
        self.assertIn("huge, bold", result.prompts[1])
        self.assertNotIn("Song A", result.prompts[1])

    def test_details_and_prompt_edits_together(self):
        result, _, _ = edit(SONG, lambda t: t.replace("Genre: Metal", "Genre: Symphonic Metal")
                                             .replace("silver hair", "white hair"))
        self.assertEqual(result.details, {"genre": "Symphonic Metal"})
        self.assertIn("white hair", result.prompts[0])

    def test_rewrapping_the_background_prompt_is_harmless(self):
        result, _, _ = edit(SONG, lambda t: t.replace("sorceress with", "sorceress\n\n   with"))
        self.assertEqual(result, Edit(None, {}))

    def test_emptying_the_file_skips_the_song(self):
        self.assertIs(edit(SONG, lambda t: "")[0], SKIP)

    def test_damaged_file_reopens_with_the_reason_and_your_text_then_takes_the_fix(self):
        attempts = []

        def change(text):
            attempts.append(text)
            if len(attempts) == 1:
                return text.replace(local_art.TH_MARK, "oops").replace("silver hair", "white hair")
            return text.replace("oops", local_art.TH_MARK)

        result, said, fake = edit(SONG, change)
        self.assertEqual(len(fake.opened), 2)
        self.assertIn("white hair", result.prompts[0])
        self.assertIn("Reopening", said)
        self.assertTrue(attempts[1].startswith("# PROBLEM:"))
        self.assertIn("white hair", attempts[1])                          # your edit is kept, not reset

    def test_blank_name_reopens_rather_than_saving_it(self):
        attempts = []

        def change(text):
            attempts.append(text)
            return text.replace("Name: Song A", "Name:") if len(attempts) == 1 else text.replace("Name:", "Name: Fixed", 1)

        result, said, _ = edit(SONG, change)
        self.assertEqual(result.details, {"song_name": "Fixed"})
        self.assertIn("needs a name", said)

    def test_gives_up_after_three_tries_and_changes_nothing(self):
        result, said, fake = edit(SONG, lambda t: "garbage")
        self.assertEqual(result, Edit(None, {}))
        self.assertEqual(len(fake.opened), 3)
        self.assertIn("leaving everything as it is", said)

    def test_editor_that_returns_at_once_makes_it_wait_for_enter(self):
        asked = []
        result, _, _ = edit(SONG, lambda t: t.replace("silver hair", "white hair"), took=0.2,
                            ask=lambda prompt: asked.append(prompt) or "")
        self.assertEqual(len(asked), 1)
        self.assertIn("press Enter", asked[0])
        self.assertIn("white hair", result.prompts[0])

    def test_editor_that_blocks_never_asks(self):
        def no_asking(_):
            raise AssertionError("shouldn't ask")
        edit(SONG, lambda t: t, took=30.0, ask=no_asking)

    def test_no_editor_available_carries_on_unchanged(self):
        with mock.patch.object(local_art, "_run_editor", side_effect=FileNotFoundError("notepad")):
            said = []
            result = local_art.edit_song_prompts(SONG, ask=lambda _: "", say=said.append)
        self.assertEqual(result, Edit(None, {}))
        self.assertIn("Couldn't open an editor", "\n".join(said))

    def test_editor_saving_in_the_windows_code_page_is_read(self):
        def run(path):
            text = Path(path).read_bytes().decode("utf-8-sig").replace("silver hair", "café-silver hair")
            Path(path).write_bytes(text.encode("cp1252"))
            return 30.0
        with mock.patch.object(local_art, "_run_editor", run):
            result = local_art.edit_song_prompts(SONG, ask=lambda _: "", say=lambda *_: None)
        self.assertIn("café-silver hair", result.prompts[0])

    def test_temp_file_is_cleaned_up_and_named_after_the_song(self):
        result, _, fake = edit(SONG, lambda t: t)
        self.assertEqual(fake.opened[0].name, "Song A - song.txt")
        self.assertFalse(fake.opened[0].exists())

    def test_ugly_song_names_still_make_a_valid_file_name(self):
        result, _, fake = edit({**SONG, "song_name": 'Why? <Not> "Me"/You'}, lambda t: t)
        self.assertNotIn("?", fake.opened[0].name)
        self.assertNotIn("/", fake.opened[0].name)


class Flow(unittest.TestCase):
    """edit_prompts_for and main(), with a scratch folder for images and everything else faked."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.enterContext(mock.patch.object(local_art, "SHARED_DIR", self.tmp))
        self.songs = [dict(SONG), dict(SONG_B)]
        self.saved = []

        def fake_save(run_id, changes):
            self.saved.append((run_id, dict(changes)))
            return {"run_id": run_id, "changed": sorted(changes), "title": "the new title"}
        self.enterContext(mock.patch.object(local_art, "save_details", fake_save))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_songs_with_art_on_disk_are_not_opened(self):
        (self.tmp / "run-b_bg.png").write_bytes(b"x")
        (self.tmp / "run-b_thumbnail.png").write_bytes(b"x")
        fake = editor(lambda t: t.replace("silver hair", "white hair"))
        with mock.patch.object(local_art, "_run_editor", fake):
            songs, edits = local_art.edit_prompts_for(self.songs, ask=lambda _: "", say=lambda *_: None)
        self.assertEqual([s["run_id"] for s in songs], ["run-a", "run-b"])
        self.assertEqual(list(edits), ["run-a"])
        self.assertEqual(len(fake.opened), 1)
        self.assertEqual(self.saved, [])                                   # prompt-only edit: nothing sent to the cloud

    def test_skipped_songs_are_dropped_and_nothing_is_saved(self):
        with mock.patch.object(local_art, "_run_editor", editor(lambda t: "")):
            songs, edits = local_art.edit_prompts_for(self.songs, ask=lambda _: "", say=lambda *_: None)
        self.assertEqual((songs, edits, self.saved), ([], {}, []))

    def test_changed_details_are_saved_to_the_cloud_and_used_for_the_art(self):
        said = []
        change = lambda t: t.replace("Name: Song A", "Name: Falling Star").replace("Genre: Metal", "Genre: Power Metal")
        with mock.patch.object(local_art, "_run_editor", editor(change)):
            songs, edits = local_art.edit_prompts_for([dict(SONG)], ask=lambda _: "", say=said.append)
        self.assertEqual(self.saved, [("run-a", {"song_name": "Falling Star", "genre": "Power Metal"})])
        self.assertEqual((songs[0]["song_name"], songs[0]["genre"]), ("Falling Star", "Power Metal"))
        self.assertEqual(edits, {})                                        # standard prompts, built from the new name
        self.assertIn("YouTube title: the new title", "\n".join(said))

    def test_if_the_cloud_save_fails_the_song_is_held_back(self):
        said = []
        with mock.patch.object(local_art, "save_details", side_effect=RuntimeError("modal is down")), \
             mock.patch.object(local_art, "_run_editor", editor(lambda t: t.replace("Name: Song A", "Name: X"))):
            songs, edits = local_art.edit_prompts_for([dict(SONG)], ask=lambda _: "", say=said.append)
        self.assertEqual(songs, [])
        self.assertIn("modal is down", "\n".join(said))

    def run_main(self, argv, *, tty=True, change=lambda t: t, answers=("1",)):
        made, uploaded = [], []
        opened = editor(change)

        def fake_generate(**kw):
            made.append((kw["song_title"], kw["bg_prompt"], kw["thumbnail_prompt"]))
            Path(kw["bg_output_path"]).write_bytes(b"x")
            Path(kw["thumbnail_output_path"]).write_bytes(b"x")

        with mock.patch.object(local_art, "fetch_queue", lambda *a: [dict(s) for s in self.songs]), \
             mock.patch.object(local_art, "_run_editor", opened), \
             mock.patch("chatgpt.crawler.generate_bg_and_thumbnail_images", fake_generate), \
             mock.patch.object(local_art, "upload_art", lambda rid, *a: uploaded.append(rid)), \
             mock.patch.object(sys, "argv", ["local_art.py", *argv]), \
             mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: tty)), \
             mock.patch("builtins.input", side_effect=list(answers)), \
             redirect_stdout(io.StringIO()) as out:
            code = local_art.main()
        return code, made, uploaded, opened.opened, out.getvalue()

    def test_picking_a_song_opens_notepad_and_the_edit_reaches_chatgpt(self):
        code, made, uploaded, opened, _ = self.run_main(
            [], change=lambda t: t.replace("silver hair", "white hair"))
        self.assertEqual((code, uploaded, len(opened)), (0, ["run-a"], 1))
        title, bg, thumb = made[0]
        self.assertIn("white hair", bg)
        self.assertEqual((title, thumb), ("Song A", TH0))

    def test_unedited_song_is_generated_exactly_as_before(self):
        code, made, _, _, _ = self.run_main([])
        self.assertEqual(made, [("Song A", None, None)])
        self.assertEqual(self.saved, [])

    def test_renaming_reaches_the_cloud_and_chatgpt_gets_the_new_title(self):
        code, made, uploaded, _, out = self.run_main([], change=lambda t: t.replace("Name: Song A", "Name: Falling Star"))
        self.assertEqual(self.saved, [("run-a", {"song_name": "Falling Star"})])
        self.assertEqual(made, [("Falling Star", None, None)])             # the crawler builds the thumbnail with it
        self.assertEqual(uploaded, ["run-a"])

    def test_notepad_opens_for_each_picked_song_in_turn_then_chrome_runs(self):
        code, made, uploaded, opened, _ = self.run_main([], answers=("1,2",))
        self.assertEqual(len(opened), 2)
        self.assertEqual(uploaded, ["run-a", "run-b"])

    def test_emptying_one_song_skips_only_that_song(self):
        seen = []

        def change(text):
            seen.append(text)
            return "" if len(seen) == 1 else text
        code, made, uploaded, opened, _ = self.run_main([], change=change, answers=("1,2",))
        self.assertEqual([m[0] for m in made], ["Song B"])

    def test_all_runs_unattended_without_opening_notepad(self):
        code, made, uploaded, opened, out = self.run_main(["--all"], answers=())
        self.assertEqual((len(opened), uploaded), (0, ["run-a", "run-b"]))

    def test_all_with_edit_flag_opens_notepad(self):
        code, made, uploaded, opened, _ = self.run_main(["--all", "--edit"], answers=())
        self.assertEqual(len(opened), 2)

    def test_no_edit_flag_skips_notepad(self):
        code, made, uploaded, opened, _ = self.run_main(["--no-edit"])
        self.assertEqual((len(opened), made), (0, [("Song A", None, None)]))

    def test_piped_input_skips_notepad_politely(self):
        code, made, uploaded, opened, out = self.run_main([], tty=False)
        self.assertEqual(len(opened), 0)
        self.assertIn("Notepad is skipped", out)

    def test_ctrl_c_while_editing_cancels_with_nothing_generated_or_saved(self):
        with mock.patch.object(local_art, "fetch_queue", lambda *a: [dict(s) for s in self.songs]), \
             mock.patch.object(local_art, "_run_editor", side_effect=KeyboardInterrupt), \
             mock.patch("chatgpt.crawler.generate_bg_and_thumbnail_images") as gen, \
             mock.patch.object(local_art, "upload_art") as up, \
             mock.patch.object(sys, "argv", ["local_art.py"]), \
             mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)), \
             mock.patch("builtins.input", side_effect=["1"]), \
             redirect_stdout(io.StringIO()):
            code = local_art.main()
        self.assertEqual(code, 130)
        gen.assert_not_called()
        up.assert_not_called()
        self.assertEqual(self.saved, [])

    # ---------- --details ----------

    def details(self, change, *answers, choice=None, songs=None):
        said = []
        queue = songs if songs is not None else [dict(SONG), dict(SONG_B), {**SONG, "run_id": "old", "status": "published"}]
        with mock.patch.object(local_art, "fetch_queue", lambda *a: queue), \
             mock.patch.object(local_art, "_run_editor", editor(change)):
            code = local_art.details_mode(choice, ask=script_answers(answers), say=said.append)
        return code, "\n".join(str(s) for s in said)

    def test_details_mode_edits_a_ready_song_without_touching_art(self):
        code, said = self.details(lambda t: t.replace("Catchy line: ", "Catchy line: Loud And Clear"), "2")
        self.assertEqual(self.saved, [("run-b", {"tagline": "Loud And Clear"})])
        self.assertIn("Song B - Rock", said)                               # listed with its current title
        self.assertNotIn("old", [rid for rid, _ in self.saved])

    def test_details_mode_lists_only_unpublished_songs(self):
        code, said = self.details(lambda t: t, "")
        self.assertIn("2 song(s) not yet published", said)
        self.assertIn("Cancelled", said)

    def test_details_mode_unchanged_or_emptied_saves_nothing(self):
        self.details(lambda t: t, choice="run-a")
        self.details(lambda t: "", choice="run-a")
        self.assertEqual(self.saved, [])

    def test_details_mode_warns_when_a_ready_songs_name_changes(self):
        code, said = self.details(lambda t: t.replace("Name: Song B", "Name: Song Z"), choice="run-b")
        self.assertEqual(self.saved, [("run-b", {"song_name": "Song Z"})])
        self.assertIn("still shows the old name", said)

    def test_details_mode_needs_the_new_cloud_app(self):
        old = [{k: v for k, v in SONG.items() if k not in ("tagline", "tags", "description")}]
        code, said = self.details(lambda t: t, songs=old)
        self.assertEqual(code, 1)
        self.assertIn("Deploy modal_app.py", said)


class ManualUpload(unittest.TestCase):
    """--manual: images downloaded by hand, uploaded for a queued song. Queue and upload are faked."""

    def setUp(self):
        from PIL import Image

        self.tmp = Path(tempfile.mkdtemp())
        self.shared = self.tmp / "shared"
        self.enterContext(mock.patch.object(local_art, "SHARED_DIR", self.shared))
        self.queue = [dict(SONG), dict(SONG_B), {**SONG, "run_id": "done", "song_name": "Old Hit", "status": "published"}]
        self.enterContext(mock.patch.object(local_art, "fetch_queue", lambda *a: [dict(s) for s in self.queue]))
        self.uploads = []

        def fake_upload(run_id, bg, thumb):
            self.uploads.append((run_id, bg.read_bytes()[:8], thumb.read_bytes()[:8], bg.name, thumb.name))
        self.enterContext(mock.patch.object(local_art, "upload_art", fake_upload))

        downloads = self.tmp / "My Downloads"
        downloads.mkdir()
        self.bg = downloads / "ChatGPT Image bg.webp"
        self.thumb = downloads / "ChatGPT Image thumb.jpg"
        Image.new("RGB", (1672, 941), "purple").save(self.bg, "WEBP")
        Image.new("RGB", (1672, 941), "red").save(self.thumb, "JPEG")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_manual(self, *answers, **kw):
        said = []
        code = local_art.manual_upload(**kw, ask=script_answers(answers), say=said.append)
        return code, "\n".join(str(s) for s in said)

    def test_path_cleaning(self):
        self.assertEqual(local_art.clean_path('  "C:\\a b\\x.png"  '), "C:\\a b\\x.png")
        self.assertEqual(local_art.clean_path("& 'C:\\a b\\x.png'"), "C:\\a b\\x.png")   # PowerShell drag-and-drop
        self.assertEqual(local_art.clean_path(""), "")

    def test_interactive_pick_drag_both_files_confirm(self):
        code, said = self.run_manual("2", f'"{self.bg}"', f"& '{self.thumb}'", "y")
        self.assertEqual(code, 0)
        run_id, bg_head, thumb_head, bg_name, thumb_name = self.uploads[0]
        self.assertEqual(run_id, "run-b")
        self.assertEqual((bg_name, thumb_name), ("run-b_bg.png", "run-b_thumbnail.png"))
        self.assertEqual(bg_head, b"\x89PNG\r\n\x1a\n")                    # webp/jpg saved as real PNGs
        self.assertEqual(thumb_head, b"\x89PNG\r\n\x1a\n")
        self.assertIn("1672x941", said)
        self.assertEqual(list(self.shared.glob("*.png")), [])              # local copies cleaned up

    def test_flags_run_without_questions(self):
        code, _ = self.run_manual(choice="run-a", bg=str(self.bg), thumb=str(self.thumb), yes=True)
        self.assertEqual((code, self.uploads[0][0]), (0, "run-a"))

    def test_song_by_queue_number(self):
        self.run_manual(choice="1", bg=str(self.bg), thumb=str(self.thumb), yes=True)
        self.assertEqual(self.uploads[0][0], "run-a")

    def test_answering_no_uploads_nothing_and_cleans_up(self):
        code, said = self.run_manual("1", str(self.bg), str(self.thumb), "n")
        self.assertEqual(self.uploads, [])
        self.assertIn("Nothing was uploaded", said)
        self.assertEqual(list(self.shared.glob("*.png")), [])

    def test_bad_paths_and_non_images_are_asked_again(self):
        not_image = self.tmp / "notes.txt"
        not_image.write_text("hello")
        code, said = self.run_manual("1", "C:\\nope\\missing.png", str(not_image), str(self.bg), str(self.thumb), "y")
        self.assertIn("no such file", said)
        self.assertIn("isn't an image", said)
        self.assertEqual(len(self.uploads), 1)

    def test_a_bad_flag_path_falls_back_to_asking(self):
        code, said = self.run_manual(str(self.bg), choice="1", bg="C:\\nope.png", thumb=str(self.thumb), yes=True)
        self.assertEqual(len(self.uploads), 1)

    def test_blank_cancels_at_every_step(self):
        for answers in ([""], ["1", ""], ["1", str(self.bg), ""]):
            code, said = self.run_manual(*answers)
            self.assertEqual(code, 0)
            self.assertIn("Cancelled", said)
        self.assertEqual(self.uploads, [])
        self.assertEqual(list(self.shared.glob("*.png")), [])

    def test_warns_about_portrait_and_duplicate_images(self):
        from PIL import Image

        tall = self.tmp / "tall.png"
        Image.new("RGB", (941, 1672), "blue").save(tall)
        code, said = self.run_manual("1", str(tall), str(tall), "y")
        self.assertIn("not a wide 16:9", said)
        self.assertIn("same picture twice", said)
        self.assertEqual(len(self.uploads), 1)                             # warnings, not refusals

    def test_unknown_song_choice_falls_back_to_the_list(self):
        code, said = self.run_manual("2", str(self.bg), str(self.thumb), "y", choice="nonexistent")
        self.assertIn("No unpublished song 'nonexistent'", said)
        self.assertEqual(self.uploads[0][0], "run-b")

    def test_empty_queue(self):
        with mock.patch.object(local_art, "fetch_queue", lambda *a: []):
            code, said = self.run_manual()
        self.assertIn("No songs waiting to be published", said)

    def test_ready_song_is_offered_and_its_artwork_replaced(self):
        code, said = self.run_manual("2", str(self.bg), str(self.thumb), "y")
        self.assertEqual(self.uploads[0][0], "run-b")                      # SONG_B is already ready
        self.assertIn("this would REPLACE it", said)
        self.assertIn("REPLACE the artwork already uploaded", said)

    def test_published_songs_are_never_offered(self):
        code, said = self.run_manual("")
        self.assertIn("2 song(s) not yet published", said)
        self.assertNotIn("Old Hit", said)
        code, said = self.run_manual("", choice="done")
        self.assertIn("No unpublished song 'done'", said)
        self.assertEqual(self.uploads, [])

    def test_song_published_while_you_were_picking_files_is_not_uploaded(self):
        answers = iter(["1", str(self.bg), str(self.thumb), "y"])

        def ask(_prompt):
            answer = next(answers)
            if answer == "y":                                              # it gets published right at the last moment
                self.queue[0]["status"] = "published"
            return answer
        said = []
        code = local_art.manual_upload(ask=ask, say=said.append)
        self.assertEqual((code, self.uploads), (1, []))
        self.assertIn("published in the meantime", " ".join(said))
        self.assertEqual(list(self.shared.glob("*.png")), [])

    def test_main_dispatches_manual(self):
        with mock.patch.object(sys, "argv", ["local_art.py", "--manual", "--song", "1", "--bg", str(self.bg),
                                             "--thumb", str(self.thumb), "--yes"]), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(local_art.main(), 0)
        self.assertEqual(self.uploads[0][0], "run-a")


def script_answers(answers):
    answers = iter(answers)

    def ask(_prompt):
        try:
            return next(answers)
        except StopIteration:
            raise AssertionError("asked for more input than the test gave")
    return ask


if __name__ == "__main__":
    unittest.main()
