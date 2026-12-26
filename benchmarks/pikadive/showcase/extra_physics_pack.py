"""Package the three visually checked practice takes with bilingual cue sheets."""

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / ".omx/showcase/extra"
# Source-in, result screen, source-out in seconds, measured on decoded video.
TAKES = {
    "foley": ("take2", 1.20, 35.96, 37.96),
    "mask": ("take2", 1.48, 36.00, 38.00),
    "robot": ("take1", 1.96, 41.64, 43.64),
}
LINES = {
    "foley": [
        (
            0.45,
            "给这段默片配音，先看倒计时。",
            "Watch the countdown. We're dubbing a silent film.",
        ),
        (4.48, "花盆开始摇了，等它落地。", "The pot is wobbling. Wait for impact."),
        (8.2, "先踩水，再接花盆碎裂。", "Splash first, then the pot breaks."),
        (11.62, "车铃一闪，按下四号键。", "Hit four as the bicycle bell rings."),
        (
            14.02,
            "花盆和车铃紧挨着，分两次按。",
            "The crash and bell need two quick presses.",
        ),
        (17.12, "小猫蹲下，起跳时按一。", "The cat crouches. Press one at takeoff."),
        (20.43, "这次起跳后，马上接车铃。", "This time the bell follows the jump."),
        (
            23.87,
            "盯住花盆落地的瞬间。",
            "Watch for the instant the pot hits the ground.",
        ),
        (26.65, "猫叫刚响，花盆又掉了。", "A meow, then another falling pot."),
        (30.20, "最后一次碎裂，收尾。", "One final crash to finish the scene."),
    ],
    "mask": [
        (
            1.92,
            "跟住绿色卡片，只盖住验证码。",
            "Follow the green card and cover just the code.",
        ),
        (
            8.64,
            "换到第二行，跟着电话号码移动。",
            "Switch to the second row and follow the phone number.",
        ),
        (
            15.74,
            "松开鼠标，让三行信息全部显示。",
            "Release the mouse to reveal all three fields.",
        ),
        (22.37, "这次要遮住底部的地址。", "Now mask the address on the bottom row."),
        (
            29.42,
            "回到顶行，跟住移动的验证码。",
            "Back to the top row. Track the moving code.",
        ),
    ],
    "robot": [
        (
            0.45,
            "红色放进 C 箱，蓝色放进 A 箱。",
            "Red goes in bin C. Blue goes in bin A.",
        ),
        (
            3.66,
            "先移到方块前方，等它靠近。",
            "Move ahead of the block and let it approach.",
        ),
        (
            6.35,
            "准星转绿，夹住方块再抬起。",
            "The crosshair turns green. Grip the block and lift.",
        ),
        (
            10.34,
            "对准 C 箱，降低夹爪再松开。",
            "Line up with C, lower the gripper and release.",
        ),
        (
            14.75,
            "第二件是圆柱，颜色还是红色。",
            "The next item is a cylinder, still red.",
        ),
        (
            18.63,
            "从腕部视角确认对齐，再合爪。",
            "Check alignment in the wrist camera before gripping.",
        ),
        (
            22.48,
            "抬过传送带，送到同一个箱子。",
            "Lift it clear of the belt and return to the same bin.",
        ),
        (
            27.54,
            "蓝色方块来了，这次目标是 A 箱。",
            "Here comes a blue block. The target is now bin A.",
        ),
        (
            31.58,
            "等方块进入夹爪，再提起来。",
            "Wait until the block is between the jaws, then lift.",
        ),
        (
            35.88,
            "移到左边的 A 箱，放下方块。",
            "Move left to bin A and set the block down.",
        ),
    ],
}


def main():
    for game, (take, start, result, end) in TAKES.items():
        out = ROOT / game
        src = out / take
        meta = json.loads((src / "meta.json").read_text(encoding="utf-8"))
        report = meta["round"]
        assert report == json.loads((src / "arena.json").read_text(encoding="utf-8"))
        assert report["pass"] and not report["voided"] and report["id"] == game
        assert report["mode"] == "single" and report["seed"] == "live-01"
        assert 0 < start < result < end <= meta["duration_s"]
        voices = []
        for event in report["events"]:
            if event["type"] == "voice":
                voice = event["data"]
                voices.append(
                    {
                        "s": event["ms"] / 1000,
                        "clip": voice["clip"],
                        "duration_s": voice["durationMs"] / 1000,
                    }
                )
        meta.update(
            video="raw.webm",
            start_s=start,
            result_s=result,
            end_s=end,
            speech=voices,
            fps=25,
            game=game,
            level=report["level"],
        )
        narration = [{"s": s, "zh": zh, "en": en} for s, zh, en in LINES[game]]
        assert all(s + 2.7 < result - start for s, _, _ in LINES[game])
        for voice in voices:
            assert all(
                s + 3.5 < voice["s"] or s > voice["s"] + voice["duration_s"]
                for s, _, _ in LINES[game]
            )
        for name in ("arena.json", "result.png", "raw.webm"):
            shutil.copy2(src / name, out / name)
        for name, obj in (("meta.json", meta), ("narration.json", narration)):
            (out / name).write_text(
                json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(game, report["score"], len(voices), len(narration), start, result, end)


if __name__ == "__main__":
    main()
