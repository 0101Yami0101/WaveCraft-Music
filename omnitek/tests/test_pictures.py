import unittest

from script import pictures


class PicturesTest(unittest.TestCase):
    def test_a_near_repeat_is_caught_and_a_fresh_one_is_not(self):
        used = ["glowing puppet strings pull the robot from the screen"]
        shots = [{"picture": "puppet strings from the screen pull the robot", "shots": []},
                 {"picture": "a giant mouse cursor drags the robot", "shots": []}]
        self.assertEqual([i for i, _ in pictures.repeats(shots, used)], [1])

    def test_a_line_without_a_picture_falls_back_to_its_first_idea(self):
        shots = [{"shots": [{"idea": "the tower of crates leans more with every crate and falls over at last"}]}]
        self.assertEqual(pictures.of_film(shots), ["the tower of crates leans more with every crate"])


if __name__ == "__main__":
    unittest.main()
