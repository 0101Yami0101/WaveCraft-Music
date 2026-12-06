"""
How the crawler types a prompt into ChatGPT's box. No browser: a fake
element records the keys it is sent.

    python -m unittest tests.test_crawler_typing -v
"""
import unittest
from unittest import mock

from selenium.webdriver.common.keys import Keys

from chatgpt import crawler
from chatgpt.crawler import ChatGPTCrawler, build_prompts


class FakeBox:
    def __init__(self):
        self.sent = []

    def click(self):
        pass

    def send_keys(self, *keys):
        self.sent.append(keys)


class CoveredBox(FakeBox):
    """A box with ChatGPT's button row over its middle: a real click is refused."""

    def click(self):
        from selenium.common.exceptions import ElementClickInterceptedException
        raise ElementClickInterceptedException("element click intercepted")


def type_it(text: str, box=None) -> list:
    box = box or FakeBox()
    fake_self = mock.Mock(_get_composer=lambda: box)
    with mock.patch.object(crawler.time, "sleep"), mock.patch.object(crawler, "_jitter"):
        ChatGPTCrawler._type_into_composer(fake_self, text)
    return box.sent


def typed_text(sent: list) -> str:
    """What ends up in the box: Shift+Enter is a new line there."""
    return "".join("\n" if keys == (Keys.SHIFT, Keys.ENTER) else keys[0] for keys in sent)


class Typing(unittest.TestCase):
    def test_line_breaks_are_shift_enter_never_a_bare_enter(self):
        sent = type_it("line one\nline two\n\nline four")
        self.assertNotIn(("\n",), sent)                    # a bare newline is Enter, which sends the message
        self.assertNotIn((Keys.ENTER,), sent)
        self.assertEqual(sent.count((Keys.SHIFT, Keys.ENTER)), 3)
        self.assertEqual(typed_text(sent), "line one\nline two\n\nline four")

    def test_windows_line_endings_from_notepad_dont_double_up(self):
        sent = type_it("a\r\nb\rc")
        self.assertEqual(typed_text(sent), "a\nb\nc")
        self.assertNotIn(("\r",), sent)

    def test_the_real_thumbnail_prompt_goes_in_as_one_message(self):
        _, thumb = build_prompts("A scene.", "Featherless Flight")
        self.assertIn("\n", thumb)                         # it does have line breaks: the case that broke
        sent = type_it(thumb)
        self.assertFalse([k for k in sent if k in (("\n",), ("\r",), (Keys.ENTER,))])
        self.assertEqual(typed_text(sent), thumb)          # every character arrives, in order

    def test_single_paragraph_prompt_is_typed_as_before(self):
        bg, _ = build_prompts("A scene.", "Featherless Flight")
        sent = type_it(bg)
        self.assertEqual("".join(k[0] for k in sent), bg)
        self.assertTrue(all(len(k) == 1 for k in sent))

    def test_box_covered_by_buttons_is_focused_and_still_typed_into(self):
        box = CoveredBox()
        driver = mock.Mock()
        with mock.patch.object(crawler.time, "sleep"), mock.patch.object(crawler, "_jitter"):
            ChatGPTCrawler._type_into_composer(mock.Mock(_get_composer=lambda: box, driver=driver), "hi")
        script, target = driver.execute_script.call_args.args
        self.assertIn("focus()", script)
        self.assertIs(target, box)
        self.assertEqual(typed_text(box.sent), "hi")

    def test_uncovered_box_is_just_clicked(self):
        box, driver = FakeBox(), mock.Mock()
        crawler._focus_box(driver, box)
        driver.execute_script.assert_not_called()


if __name__ == "__main__":
    unittest.main()
