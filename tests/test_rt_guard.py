"""Checks for conservative OCR-based transition protection."""
import asyncio
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
from rt_guard import TransitionGuard, should_block


def line(*words):
    return {"words": [{"t": t, "x": x, "y": y, "w": w, "h": h}
                      for t, x, y, w, h in words]}


def test_english_label_and_countdown_require_local_evidence():
    lines = [
        line(("StarG", 419, 393, 44, 11), ("in", 467, 393, 14, 11), ("4s", 485, 393, 17, 11)),
        line(("Finish", 529, 393, 38, 11), ("now", 572, 396, 29, 8)),
        line(("Settings", 900, 393, 60, 11)),
    ]
    result = [{"lines": lines}]
    for x, y in [(510, 375), (510, 422), (537, 415), (590, 399), (619, 375), (619, 422)]:
        assert should_block(result, x, y)
    for x, y in [(450, 399), (500, 399), (900, 399), (1200, 30)]:
        assert not should_block(result, x, y)
    assert not should_block([{"lines": lines[1:]}], 537, 415)
    assert not should_block([{"lines": [lines[0], line(("weekend", 529, 393, 70, 11))]}], 537, 399)


def test_chinese_spaces_and_multiple_actions():
    result = [{"lines": [
        line(("倒 计 时", 100, 100, 45, 15), ("5 秒", 148, 100, 25, 15)),
        line(("取 消", 210, 100, 32, 15)),
        line(("设置", 350, 100, 30, 15)),
    ]}]
    assert should_block(result, 225, 109)
    assert not should_block(result, 365, 109)
    result[0]["lines"][0] = line(("5 秒后自动继续", 100, 100, 90, 15))
    assert should_block(result, 225, 109)
    result[0]["lines"][0] = line(("5 秒", 100, 100, 35, 15))
    assert not should_block(result, 225, 109)


def test_distant_countdown_does_not_block():
    result = [{"lines": [
        line(("Starts", 50, 50, 40, 12), ("in", 95, 50, 10, 12), ("3s", 110, 50, 16, 12)),
        line(("Exit", 900, 600, 30, 12)),
    ]}]
    assert not should_block(result, 915, 606)


@pytest.mark.skipif(os.name != "nt" or not os.environ.get("PIKADIVE_GUARD_TEST_IMAGE"),
                    reason="optional Windows OCR screenshot test")
def test_windows_ocr_screenshot():
    async def run():
        guard = TransitionGuard()
        assert await guard.start()
        try:
            image = Path(os.environ["PIKADIVE_GUARD_TEST_IMAGE"]).read_bytes()
            for point in [(510, 375), (510, 422), (537, 415), (590, 399), (619, 375), (619, 422)]:
                assert await guard.blocked(image, *point)
            for point in [(450, 399), (500, 399), (900, 600), (1200, 30)]:
                assert not await guard.blocked(image, *point)
        finally:
            await guard.close()

    asyncio.run(run())
