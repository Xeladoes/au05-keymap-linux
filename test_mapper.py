"""Test mappings with simulated events only: /usr/bin/python3 -B test_mapper.py"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import au05
from evdev import InputEvent
from au05 import DEFAULT, Mapper, e, parse


class Output:
    def __init__(self):
        self.events = []

    def write(self, kind, code, value):
        self.events.append((code, value))

    def syn(self):
        pass


class TestMapper(unittest.TestCase):
    def setUp(self):
        self.keyboard, self.wheel = Output(), Output()
        self.mapper = Mapper(DEFAULT, lambda *_: None, self.keyboard, self.wheel)

    def test_saved_profile(self):
        with TemporaryDirectory() as folder, patch.object(
            au05, "CONFIG", Path(folder) / "keymap.json"
        ):
            profile = dict(DEFAULT, voice="RightAlt")
            au05.save_config(profile)
            self.assertEqual(au05.load_config(), profile)
            with self.assertRaises(ValueError):
                au05.save_config(dict(profile, speed=9))
            self.assertEqual(au05.load_config(), profile)

    def test_shared_modifier(self):
        mapper = Mapper(dict(DEFAULT, confirm="Ctrl+Z"), lambda *_: None, self.keyboard, self.wheel)
        for key, val in [(e.KEY_H, 1), (e.KEY_ENTER, 1), (e.KEY_H, 0), (e.KEY_ENTER, 0)]:
            mapper.event(InputEvent(0, 0, e.EV_KEY, key, val))
        self.assertEqual([v for k, v in self.keyboard.events if k == e.KEY_LEFTCTRL], [1, 0])
        self.assertEqual(self.keyboard.events[-1], (e.KEY_LEFTCTRL, 0))

    def test_modifiers(self):
        self.assertEqual(parse("RightAlt"), (e.KEY_RIGHTALT,))
        self.assertEqual(parse("Ctrl+Shift+F9"), (29, 42, 67))
        with self.assertRaises(ValueError):
            parse("Ctrl+Ctrl+A")

    def test_push_to_talk(self):
        for value in (1, 2, 0):
            self.mapper.event(InputEvent(0, 0, e.EV_KEY, e.KEY_H, value))
        self.assertEqual(
            self.keyboard.events, [(29, 1), (56, 1), (57, 1), (57, 0), (56, 0), (29, 0)]
        )

    def test_wheel(self):
        for code, amount in [(e.REL_WHEEL, 1), (e.REL_WHEEL_HI_RES, 120)]:
            self.mapper.event(InputEvent(0, 0, e.EV_REL, code, amount))
        self.assertEqual(self.wheel.events, [(e.REL_WHEEL, 2), (e.REL_WHEEL_HI_RES, 240)])

    def test_reset(self):
        self.mapper.event(InputEvent(0, 0, e.EV_KEY, e.KEY_H, 1))
        self.mapper.reset()
        self.assertFalse(self.mapper.down)
        self.assertFalse(any(self.mapper.refs.values()))


if __name__ == "__main__":
    unittest.main()
