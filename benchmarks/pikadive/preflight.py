"""Check Arena's visible setup UI without starting a game or a model session."""
import asyncio
import hashlib
import json
from pathlib import Path

from arena_games import GAMES, setup
from arena_run import WIDTH, HEIGHT, chromium_path, serve_arena


async def main():
    from playwright.async_api import async_playwright
    status = {}
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=chromium_path(), headless=True, args=["--mute-audio"])
            try:
                for name, game in GAMES.items():
                    page = await browser.new_page(viewport={"width":WIDTH,"height":HEIGHT}, device_scale_factor=1)
                    try:
                        prompt, _ = await setup(page, base, name)
                        if not prompt.strip() or await page.evaluate("document.hidden"):
                            raise ValueError(f"{name} is not visible or has no agent prompt")
                        status[name] = dict(code=game.code, instruction_chars=len(prompt),
                                            sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                                            visible=True, started=False)
                        print(game.code, name, "setup OK", flush=True)
                    finally:
                        await page.close()
            finally:
                await browser.close()
    (Path(__file__).parent/"round2"/"preflight.json").write_text(json.dumps(status,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    asyncio.run(main())
