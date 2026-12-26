"""Offline action allowlist tests. No browser, model or host input required."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from arena_run import execute, point


class ArenaActions(unittest.TestCase):
    def setUp(self):
        self.page = MagicMock()
        self.page.mouse.move = AsyncMock()
        self.page.mouse.click = AsyncMock()
        self.page.mouse.down = AsyncMock()
        self.page.mouse.up = AsyncMock()
        self.page.keyboard.press = AsyncMock()

    def act(self, line):
        asyncio.run(execute(self.page, line))

    def test_bounds_and_navigation(self):
        for line in ("click -1 40", "click 1280 10", "click 8 800",
                     'open_url "https://example.org"', 'open_app "notepad"',
                     "press alt+f4", 'type "anything"'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.act(line)
        self.page.mouse.click.assert_not_awaited()
        self.page.keyboard.press.assert_not_awaited()
        self.assertEqual(point(1279, 799), (1279, 799))

    def test_page_only_actions(self):
        self.act("click 320 200")
        self.page.mouse.click.assert_awaited_once_with(320, 200, button="left", click_count=1)
        self.act("press space")
        self.page.keyboard.press.assert_awaited_once_with("Space")
        self.act("drag 10 20 40 50")
        self.page.mouse.down.assert_awaited_once()
        self.page.mouse.up.assert_awaited_once()

    def test_extended_stroke(self):
        self.act('{"verb":"stroke","points":[[10,20],[30,40],[50,60]]}')
        self.page.mouse.down.assert_awaited_once()
        self.page.mouse.up.assert_awaited_once()
        self.assertEqual(self.page.mouse.move.await_count, 3)
        with self.assertRaises(ValueError):
            self.act('{"verb":"stroke","points":[[0,0],[2000,3]]}')


if __name__ == "__main__":
    unittest.main()
