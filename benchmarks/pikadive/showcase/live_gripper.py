"""Opt-in gripper action primitives. No sort rules, color choices or motion sequences."""

from __future__ import annotations

from io import BytesIO

from live_objects import objects
from PIL import Image


def analyze(jpeg):
    data = objects(jpeg)
    if len(data["containers"]) != 3:
        return None
    data["objects"].sort(key=lambda obj: -obj["center"][0])
    return data


def feedback(jpeg):
    panel = Image.open(BytesIO(jpeg)).crop((910, 586, 1250, 700)).resize((816, 274))
    buf = BytesIO()
    panel.save(buf, format="JPEG", quality=93)
    return buf.getvalue()


def robot_state(data, last):
    opts = "; ".join(
        str(i + 1) + " = aim at " + item["color"] + " block at " + str(item["center"])
        for i, item in enumerate(data["objects"])
    )
    return (
        "Controls: "
        + (opts or "no detected blocks")
        + "; S = lower; G = toggle grip; W = raise; A/B/C = move above bin A/B/C; X = wait. "
        "The gripper height and open/held status are printed in the image. "
        "For an open empty gripper, first aim at a moving block by choosing its number. Then S to lower toward it, then G to close. If holding a block, W lifts the block then move to its assigned bin by letter. Lower into the bin and G releases. W raises before aiming again. Read the correct color rules in the image. "
        "Recent commands oldest first: "
        + str(last[-9:])
        + ". Respond with ONE command character only."
    )


def command(answer, data):
    code = answer.strip().upper()
    if code in ("S", "W", "G"):
        return ["press " + {"S": "s", "W": "w", "G": "space"}[code]]
    if code in ("A", "B", "C"):
        x, y = data["containers"][ord(code) - 65]["center"]
        return [f"aim {x} {y}"]
    if code in ("1", "2", "3") and len(data["objects"]) >= int(code):
        x, y = data["objects"][int(code) - 1]["center"]
        return [f"follow_object {x} {y} " + data["objects"][int(code) - 1]["color"]]
    return []


def servo(g, jpeg, now):
    """Follow an object chosen by the model, coast through occlusion."""
    import numpy as np

    if not g["follow"]:
        return g["x"], g["y"]
    dt = max(0.0, now - g["t"])
    pred = g["x"] + g["speed"] * min(dt, 2.0)
    left = int(pred) - 24
    top = g["y"] - 13
    arr = np.asarray(
        Image.open(BytesIO(jpeg)).crop((left, top, left + 48, top + 27)), dtype=int
    )
    r, green, b = arr.transpose(2, 0, 1)
    if g["color"] == "red":
        keep = (r > 145) & (r > green * 1.5) & (r > b * 1.4)
    elif g["color"] == "blue":
        keep = (b > 130) & (b > r * 1.5) & (b > green * 1.24)
    else:
        keep = green > 200
    _yy, xx = np.where(keep)
    if len(xx) >= 16:
        pos = float(np.median(xx)) + left
        if dt > 0.16:
            vel = max(0, min(20, (pos - g["x"]) / dt))
            g.update(speed=0.45 * g["speed"] + 0.55 * vel, x=pos, t=now)
        pred = pos
    return round(pred + 0.32 * g["speed"]), int(g["y"])
