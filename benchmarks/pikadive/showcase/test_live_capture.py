"""Regression checks for strictly model-driven single-level capture."""

from __future__ import annotations

import io

import numpy as np
from live_capture import validated
from live_fast import decode_action, decode_batch
from live_grid import cell_commands
from live_gripper import command
from live_memory import OnsetMemory
from PIL import Image


def test_capture_rejects_invalid_practice():
    result = {
        "id": "desk",
        "level": 1,
        "role": "agent",
        "lang": "en",
        "seed": "live-01",
        "mode": "single",
        "pass": True,
        "voided": False,
    }
    assert validated("desk", 1, result)
    for field, value in (
        ("role", "human"),
        ("mode", "ladder"),
        ("pass", False),
        ("voided", True),
        ("level", 2),
        ("id", "other"),
    ):
        assert not validated("desk", 1, {**result, field: value})


def test_command_bounded():
    assert decode_action("click 1000 500") == "click 1279 400"
    assert decode_action("drag 1 -5 20 30") == ""
    assert decode_batch("fill 500 375 247") == [
        "click 640 300",
        "type 247",
        "press enter",
    ]
    assert not decode_batch("run whoami")
    assert not decode_batch("click 1002 35")


def test_hold_snapshot():
    p = OnsetMemory()
    img = Image.new("RGB", (1280, 800), (211, 202, 11))
    f = io.BytesIO()
    img.save(f, format="JPEG")
    jpeg = f.getvalue()
    assert p.view(jpeg) == jpeg
    assert not p.feed(bytes(1024), 1)
    assert p.feed(np.full(1024, 1200, dtype=np.int16).tobytes(), 2)
    assert not p.feed(np.full(1024, 1200, dtype=np.int16).tobytes(), 2.2)
    assert p.view(jpeg) != jpeg
    assert cell_commands("cell C3 200", jpeg) == []


def test_gripper_commands_require_model_input():
    geom = {
        "objects": [{"center": [300, 244], "color": "green"}],
        "containers": [{"center": [100, 200]}],
    }
    assert command("1", geom) == ["follow_object 300 244 green"]
    assert command("A", geom) == ["aim 100 200"]
    assert command("G", geom) == ["press space"]
    assert command("X", geom) == []
    assert command("", geom) == []
