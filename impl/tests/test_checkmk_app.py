import configparser
import unittest

from apps_v2.checkmk import CheckmkScreen
from InputStatus import InputStatusEnum


class CheckmkAppTests(unittest.TestCase):
    def test_renders_landscape_and_portrait_canvas(self):
        config = configparser.ConfigParser()
        config["System"] = {"canvas_width": "64", "canvas_height": "32"}

        class CheckmkStub:
            def get_snapshot(self):
                return (
                    {
                        2: {"all": 1, "cloud": 1, "prem": 0, "colo": 0},
                        1: {"all": 2, "cloud": 0, "prem": 2, "colo": 0},
                        0: {"all": 15, "cloud": 4, "prem": 5, "colo": 6},
                    },
                    None,
                )

        screen = CheckmkScreen(config, {"checkmk": CheckmkStub()}, {})
        landscape = screen.generate(True, InputStatusEnum.NOTHING)
        portrait = screen.generate(False, InputStatusEnum.NOTHING)

        self.assertEqual(landscape.size, (64, 32))
        self.assertEqual(portrait.size, (32, 64))


if __name__ == "__main__":
    unittest.main()
