"""Opt-in MiniSkydive protocol smoke test. Captures only its own Tk window."""
import argparse
import asyncio
import ctypes
from ctypes import wintypes
import io
import json
from pathlib import Path
import sys
import time
import tkinter as tk

from PIL import Image
import websockets
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.actions.windows_executor import (
    WindowsExecutor, enable_windows_dpi_awareness, get_windows_primary_bounds,
)
from miniskydive_win import _FramePublisher
from skydive_agent.types import ScreenFrame

WIDTH, HEIGHT = 640, 400
BUTTON = (328, 105, 600, 213)
CONFIRM = (44, 207, 276, 301)


def allowed_click(line, bounds=BUTTON):
    """Only a single left click strictly inside the test button is allowed."""
    cmd = parse_action_line(line)
    if not cmd or cmd.verb != "click" or cmd.args.get("button", "left") != "left":
        return None
    x, y = cmd.args.get("x"), cmd.args.get("y")
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        if bounds[0] + 8 < x < bounds[2] - 8 and bounds[1] + 8 < y < bounds[3] - 8:
            return int(x), int(y)
    return None


class Target:
    def __init__(self, two_step=False):
        self.two_step = two_step
        self.bounds = BUTTON
        self.hits = 0
        self.root = tk.Tk()
        self.root.title("Pikadive smoke test")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(self.root, width=WIDTH, height=HEIGHT, bg="#2B2019", highlightthickness=0)
        self.canvas.pack()
        self.logo = tk.PhotoImage(file=str(Path(__file__).resolve().parents[1] / "assets" / "pikadive.png")).subsample(5)
        self.canvas.create_image(182, 55, image=self.logo)
        self.canvas.create_text(345, 55, text="Pikadive test", fill="#FFDF65", font=("Segoe UI", 24, "bold"))
        self.button = self.canvas.create_rectangle(*BUTTON, fill="#00c58a", outline="")
        self.title = self.canvas.create_text(464, 159, text="CLICK TEST", fill="#102030", font=("Segoe UI", 17, "bold"))
        self.status = self.canvas.create_text(320, 345, text="Waiting", fill="white", font=("Segoe UI", 16))
        self.clicked = False
        self.initial_pointer = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(self.initial_pointer))
        self.canvas.bind("<ButtonRelease-1>", self.on_click)
        self.root.lift()
        self.root.focus_force()
        self.root.update()
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        for dll, name, args, result in [
            (self.user, "GetDC", [wintypes.HWND], wintypes.HDC),
            (self.user, "ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int),
            (self.user, "PrintWindow", [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL),
            (self.user, "GetAncestor", [wintypes.HWND, wintypes.UINT], wintypes.HWND),
            (self.user, "WindowFromPoint", [wintypes.POINT], wintypes.HWND),
            (self.gdi, "CreateCompatibleDC", [wintypes.HDC], wintypes.HDC),
            (self.gdi, "CreateCompatibleBitmap", [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP),
            (self.gdi, "SelectObject", [wintypes.HDC, wintypes.HANDLE], wintypes.HANDLE),
            (self.gdi, "GetDIBits", [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
            (self.gdi, "DeleteObject", [wintypes.HANDLE], wintypes.BOOL),
            (self.gdi, "DeleteDC", [wintypes.HDC], wintypes.BOOL),
        ]:
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result
        self.hwnd = self.canvas.winfo_id()
        self.top = self.user.GetAncestor(self.hwnd, 2)

    def on_click(self, event):
        left, top, right, bottom = self.bounds
        if not self.clicked and left < event.x < right and top < event.y < bottom:
            self.hits += 1
            if self.two_step and self.hits == 1:
                self.bounds = CONFIRM
                self.canvas.coords(self.button, *CONFIRM)
                self.canvas.coords(self.title, 160, 254)
                self.canvas.itemconfigure(self.button, fill="#FFD12C")
                self.canvas.itemconfigure(self.title, text="CONFIRM")
                self.canvas.itemconfigure(self.status, text="Step 1 complete")
                return
            self.clicked = True
            self.canvas.itemconfigure(self.status, text="Click received")

    def capture(self):
        # PrintWindow renders this HWND only, including when other apps are visible.
        dc = self.user.GetDC(self.hwnd)
        mem = self.gdi.CreateCompatibleDC(dc)
        bmp = self.gdi.CreateCompatibleBitmap(dc, WIDTH, HEIGHT)
        old = self.gdi.SelectObject(mem, bmp)
        try:
            if not dc or not mem or not bmp or not self.user.PrintWindow(self.hwnd, mem, 3):
                raise RuntimeError("Window capture failed")
            self.gdi.SelectObject(mem, old)
            old = None
            # BITMAPINFOHEADER, top-down 32-bit BI_RGB.
            import struct
            info = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, WIDTH, -HEIGHT, 1, 32, 0, 0, 0, 0, 0, 0))
            pixels = ctypes.create_string_buffer(WIDTH * HEIGHT * 4)
            if self.gdi.GetDIBits(mem, bmp, 0, HEIGHT, pixels, info, 0) != HEIGHT:
                raise RuntimeError("GetDIBits failed")
            im = Image.frombytes("RGB", (WIDTH, HEIGHT), pixels.raw, "raw", "BGRX")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=90)
            return ScreenFrame(out.getvalue(), WIDTH, HEIGHT)
        finally:
            if old:
                self.gdi.SelectObject(mem, old)
            if bmp:
                self.gdi.DeleteObject(bmp)
            if mem:
                self.gdi.DeleteDC(mem)
            if dc:
                self.user.ReleaseDC(self.hwnd, dc)

    async def click(self, line):
        before = self.hits
        point = allowed_click(line, self.bounds)
        if not point or self.clicked:
            return False
        x, y = point
        if self.canvas.winfo_id() != self.hwnd or self.user.GetAncestor(self.hwnd, 2) != self.top:
            return False
        # Only translate clicks on the visible test widget. Do not capture any
        # portion of the rest of the desktop, or execute arbitrary model text.
        x += self.canvas.winfo_rootx()
        y += self.canvas.winfo_rooty()
        _, _, width, height = get_windows_primary_bounds()
        if not (0 <= x < width and 0 <= y < height):
            return False
        if self.user.WindowFromPoint(wintypes.POINT(x, y)) != self.hwnd:
            raise RuntimeError("Test canvas covered. Refusing to click.")
        result = await WindowsExecutor(coord_space="pixel").execute(
            parse_action_line(f"click {x} {y}"), ScreenFrame(b"", width, height),
        )
        if not result.ok:
            raise RuntimeError(result.error)
        for _ in range(10):
            self.root.update()
            if self.hits > before:
                break
            await asyncio.sleep(0.02)
        return self.hits > before


async def run(target, url, timeout):
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme != "ws" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.path != "/v1/session":
        raise ValueError("Use a loopback ws:// URL ending in /v1/session")
    async with websockets.connect(url, max_size=24 * 1024 * 1024) as ws:
        async def send(kind, data):
            await ws.send(json.dumps({"type": kind, "data": data, "ts": 0}))
        await send("session.create", {
            "client": "Pikadive-Windows-Smoke", "mode": "drive", "modes": ["drive"],
            "drive_consent": True, "live": False, "capabilities": ["fresh_frame", "windows_executor"],
            "displays": [{"id": 1, "width_pt": WIDTH, "height_pt": HEIGHT, "scale": 1.0, "origin": [0, 0]}],
        })
        await send("live.stop", {})
        frames = _FramePublisher(ws, time.monotonic())
        await frames.publish(target.capture(), "media.frame.meta", display=1, width=WIDTH, height=HEIGHT, change_ratio=0)
        started = time.monotonic()
        task = ("请先点击一次绿色 CLICK TEST 按钮。等待画面变化，然后点击新出现的黄色 CONFIRM 按钮。"
                "看到 Click received 后结束，不要做其他操作。" if target.two_step else
                "请点击一次绿色 CLICK TEST 按钮的中心。看到 Click received 后直接结束，不要做其他操作。")
        await send("input.text.append", {"text": task})
        async with asyncio.timeout(timeout):
            while True:
                # Pump Tk on this same thread while waiting for network messages.
                target.root.update()
                try:
                    raw = await asyncio.wait_for(ws.recv(), 0.05)
                except TimeoutError:
                    continue
                if not isinstance(raw, str):
                    continue
                event = json.loads(raw)
                data = event.get("data") or {}
                if event.get("type") == "media.frame.request":
                    await frames.publish(target.capture(), "media.frame.result", request_id=data.get("request_id"), ok=True)
                elif event.get("type") == "computer.commands":
                    results = []
                    for item in data.get("cmds") or []:
                        line = str(item.get("line", ""))
                        ok = (target.clicked and line.startswith("done")) or await target.click(line)
                        print(f"+{time.monotonic()-started:.2f}s  Test action {line!r}, accepted={ok}", flush=True)
                        target.root.update()
                        results.append({"cmd_id": item.get("cmd_id"), "ok": ok, "error": None if ok else "Outside test click guard"})
                    await send("computer.command.results", {"results": results})
                elif event.get("type") == "error":
                    raise RuntimeError(str(data.get("message", "Backend error")))
                elif event.get("type") == "task.updated" and data.get("state") in ("done", "stopped"):
                    if data.get("state") != "done" or not target.clicked:
                        raise RuntimeError(f"Task did not complete with a verified click: {data}")
                    print(f"PASS: model click received and task completed in {time.monotonic()-started:.2f}s", flush=True)
                    break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:8790/v1/session")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--two-step", action="store_true", help="Require a second click after the button moves")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows is required")
    enable_windows_dpi_awareness()
    target = Target(args.two_step)
    try:
        asyncio.run(run(target, args.url, args.timeout))
    finally:
        pointer = wintypes.POINT()
        target.user.GetCursorPos(ctypes.byref(pointer))
        if target.hits and target.user.WindowFromPoint(pointer) == target.hwnd:
            target.user.SetCursorPos(target.initial_pointer.x, target.initial_pointer.y)
        target.root.destroy()


if __name__ == "__main__":
    main()
