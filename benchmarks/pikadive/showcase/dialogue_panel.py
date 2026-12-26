"""Voice-panel composite for Arena. All visual events are timed to the browser tape."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from render_reel import FONT, ROOT, stamp

sys.path.insert(0, str(ROOT / "windows"))
from ui_theme import render_icon, resting_mascot


def panel(out: Path) -> None:
    # The floating Windows controls remain static. Only audio level and text update.
    surface = Image.new("RGBA", (1280, 1080), (0, 0, 0, 0))
    p = ImageDraw.Draw(surface)
    brown = "#2b2019"
    yellow = "#ffda3d"

    def label(x, y, txt, size, color, font="msyhbd.ttc"):
        ft = ImageFont.truetype(str(FONT / font), size)
        p.text((x, y), txt, font=ft, fill=color, anchor="lm")

    p.rounded_rectangle(
        (17, 859, 1262, 1067), radius=39, fill=brown, outline=yellow, width=4
    )
    p.rounded_rectangle((37, 899, 125, 1026), radius=40, fill=yellow)
    surface.alpha_composite(render_icon("waveform", 51, "#291c17"), (55, 934))
    art = resting_mascot(126)
    surface.alpha_composite(art, (37, 864 - round(art.height * 0.846)))
    label(151, 893, "Pikadive", 32, "#fff3cb", "segoeuib.ttf")
    p.ellipse((306, 888, 320, 902), fill="#73edb4")
    p.rounded_rectangle((1037, 874, 1179, 917), radius=20, fill=yellow)
    surface.alpha_composite(render_icon("gear", 24, "#312016"), (1058, 884))
    label(1093, 894, "工具", 21, brown)
    surface.alpha_composite(render_icon("close", 30, "#f8efd2"), (1201, 880))
    p.rounded_rectangle((144, 929, 1238, 1048), radius=20, fill="#1e1613")
    surface.save(out / "panel.png")


def text_track(out, lines, duration):
    # Match the live panel's two states to the actual source of each utterance.
    a = (out / "captions.ass").read_text(encoding="utf-8-sig").split("[Events]")[0]
    a = (
        a.replace("PlayResY: 960", "PlayResY: 1080")
        .replace("YaHei,33,", "YaHei,53,")
        .replace("UI,28,", "UI,40,")
    )
    a += """Style: State,Microsoft YaHei,29,&H00B4ED73,&H00B4ED73,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,10,10,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""

    def event(t, u, style, x, y, txt, fontsize=None):
        if u - t < 0.025:
            return ""
        size = rf"\fs{fontsize}" if fontsize else ""
        return (
            f"Dialogue: 0,{stamp(t, True)},{stamp(u, True)},{style},,0,0,0,,"
            + rf"{{\pos({x},{y}){size}\fad(35,40)}}"
            + txt
            + "\n"
        )

    neutral = "等待语音   Listening"
    prev = 0
    for i, c in enumerate(lines):
        begin = c["s"]
        until = lines[i + 1]["s"] if i + 1 < len(lines) else duration
        if begin - prev > 0.43:
            a += event(prev, begin, "State", 335, 895, neutral)
        state = (
            "指令配音   Request"
            if c.get("role") == "request"
            else "语音指令   Voice cue"
            if "clip" in c
            else "同步解说   Narration"
        )
        a += event(begin, c["end"], "State", 335, 895, state)
        # Keep a readable transcript available during the following response.
        end = min(until, max(c["end"], min(c["end"] + 1.75, begin + 4.9)))
        for lang, style, y, size, font in (
            ("zh", "CN", 960, 53, "msyhbd.ttc"),
            ("en", "EN", 1018, 40, "segoeui.ttf"),
        ):
            text = c[lang].replace("\n", " ")
            px = ImageFont.truetype(str(FONT / font), size).getlength(text)
            font_size = min(size, round(size * 1035 / max(1, px)))
            a += event(begin, end, style, 691, y, text, font_size)
        prev = c["end"]
    a += event(prev, duration, "State", 335, 895, neutral)
    (out / "captions.ass").write_text(a, encoding="utf-8-sig")


def composite(length):
    # A real PCM waveform from the Mandarin track. No synthetic microphone signal.
    return (
        f"[0:v]trim=duration={length},setpts=PTS-STARTPTS,fps=30,"
        "scale=1280:800:flags=lanczos:out_range=tv,setparams=range=limited,setsar=1,"
        "pad=1280:1080:0:56:color=0x101624[v];"
        "[v][1:v]overlay=0:0:eof_action=repeat[head];"
        "[head][4:v]overlay=0:0:eof_action=repeat[frame];"
        "[2:a]aformat=channel_layouts=mono,showwaves=s=326x36:mode=cline:rate=30:"
        "colors=0xffda3d:scale=sqrt:draw=full,format=rgba[wave];"
        "[frame][wave]overlay=655:877:eof_action=pass,ass=captions.ass[subs];"
        f"color=c=0xFFDB59:s=1280x4:r=30:d={length}[line];"
        f"[subs][line]overlay=x='-1280+1280*t/{length}':y=1076:shortest=1,format=yuv420p[out]"
    )
