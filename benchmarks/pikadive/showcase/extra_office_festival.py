"""Visible calibration for the festival practice round. No game internals."""

import asyncio
import time
from io import BytesIO

from extra_office_probe import FLAGS, OUT, SIZE, chromium_path, prepare, serve_arena
from PIL import Image
from playwright.async_api import async_playwright


def color(rgb):
    r, g, b = rgb[:3]
    if r > 185 and g > 155 and b < 160:
        return "yellow"
    if r > g + 35 and r > b + 35:
        return "red"
    if b > r + 35 and g > r + 35:
        return "blue"
    if g > r + 35 and g > b + 35:
        return "green"
    if r > b + 35 and g > b + 35:
        return "yellow"
    return None


async def posters_and_lights(page):
    await page.get_by_text("Hang each poster", exact=False).wait_for(timeout=30000)
    await asyncio.sleep(1.3)
    for x in [477, 648, 819]:
        await page.mouse.move(x, 611, steps=8)
        await page.mouse.down()
        await page.mouse.move(x, 359, steps=23)
        await page.mouse.up()
        await asyncio.sleep(0.8)
    await page.get_by_text("Tap lights to match", exact=False).wait_for(timeout=29000)
    await asyncio.sleep(1.5)
    for target, bulb in zip([552, 611, 669, 728], [440, 575, 709, 843]):
        for _ in range(5):
            if not await page.get_by_text(
                "Tap lights to match", exact=False
            ).is_visible():
                return
            pic = Image.open(BytesIO(await page.screenshot())).convert("RGB")
            want = color(pic.getpixel((target, 310)))
            current = color(pic.getpixel((bulb + 19, 545)))
            print("Visible lights", target, want, current, flush=True)
            if not want or current == want:
                break
            await page.mouse.click(bulb, 511)
            await asyncio.sleep(0.55)
        await asyncio.sleep(0.3)


async def lineup(page):
    await page.get_by_text("Pick an artist", exact=False).wait_for(timeout=28000)
    await asyncio.sleep(2.1)
    # The three visible arrival cards show a crossed-out 20:00 for the
    # horn, a crossed-out 18:00 for violin, and the moon stage for vocals.
    for icon, x, y in (("📯", 508, 339), ("🎻", 508, 435), ("🎤", 713, 339)):
        artist = page.get_by_text(icon, exact=True).last
        await artist.click(timeout=2000)
        await asyncio.sleep(0.75)
        await page.mouse.move(x, y, steps=10)
        await page.mouse.click(x, y)
        await asyncio.sleep(0.86)
    await page.mouse.move(1065, 687, steps=14)
    await page.mouse.click(1065, 687)


async def probe():
    folder = OUT / "festival" / "lineup"
    folder.mkdir(exist_ok=True, parents=True)
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=chromium_path(), args=FLAGS
            )
            try:
                page = await browser.new_page(
                    viewport={"width": SIZE["width"], "height": SIZE["height"]}
                )
                await prepare(page, base, "festival", 1, "advanced")
                await page.locator("#start").click()
                task = asyncio.create_task(posters_and_lights(page))
                t0 = time.perf_counter()
                for sec in range(17, 62):
                    await asyncio.sleep(max(0, t0 + sec + 0.5 - time.perf_counter()))
                    await page.screenshot(
                        path=folder / f"{sec}.jpg", type="jpeg", quality=90
                    )
                    text = await page.locator("body").inner_text()
                    (folder / f"{sec}.txt").write_text(text, encoding="utf-8")
                await task
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(probe())
