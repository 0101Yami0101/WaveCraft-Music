import ast
import re
import unittest
from pathlib import Path

import bot

ROOT = Path(__file__).resolve().parents[1]


def menu_names() -> set:
    tree = ast.parse((ROOT / "modal_app.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "BOT_COMMANDS" for t in node.targets):
            return {name for name, _ in ast.literal_eval(node.value)}
    raise AssertionError("BOT_COMMANDS not found")


class Menu(unittest.TestCase):
    def test_every_command_in_help_is_in_the_telegram_menu(self):
        """Owner, 2026-12-10: /fix existed but wasn't in Telegram's "/" menu. Every command /help lists at the start
        of a line must be in BOT_COMMANDS (except the few that only make sense with an argument)."""
        listed = set(re.findall(r"^/([a-z]+)", bot.HELP, re.M))
        extras = {"set", "start"}                     # "/set <name> <value>" is reached through /settings
        self.assertEqual(sorted(listed - menu_names() - extras), [])


if __name__ == "__main__":
    unittest.main()
