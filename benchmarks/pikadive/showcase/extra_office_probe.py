"""Read visible practice screens to calibrate the isolated demonstration."""

import argparse
import asyncio
import time

from playwright.async_api import async_playwright
from record_studio import ROOT, SIZE, chromium_path, serve_arena

OUT = ROOT.parent / ".omx" / "showcase" / "extra"
LEVELS = {"courier": 3, "festival": 1, "desk": 1}
FLAGS = [
    "--mute-audio",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]


async def prepare(page, base, game, level, edition):
    await page.goto(base + "/index.html?lang=en#" + game)
    for selector in (
        "#choose",
        "#role [data-value=agent]",
        "#mode [data-value=single]",
        f"#level [data-value='{level}']",
        "#seedMode [data-value=official]",
        f"#edition [data-value={edition}]",
        "#save",
    ):
        await page.locator(selector).click(timeout=4000)
    await page.locator("#agentGuide").click()
    prompt = await page.locator("#prompt").input_value()
    await page.locator("#close").click()
    return prompt


async def probe(browser, base, game, level, edition, length):
    folder = OUT / game / f"screen-{edition}-{level}"
    folder.mkdir(parents=True, exist_ok=True)
    page = await browser.new_page(viewport=SIZE, device_scale_factor=1)
    prompt = await prepare(page, base, game, level, edition)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    await page.locator("#start").click()
    t0 = time.perf_counter()
    texts = []
    for sec in range(length):
        await asyncio.sleep(max(0, t0 + sec + 0.4 - time.perf_counter()))
        text = await page.locator("body").inner_text()
        if not texts or text != texts[-1][1]:
            texts.append((sec, text))
            (folder / "visible.txt").write_text(
                "\n".join(f"{s}: {t}" for s, t in texts), encoding="utf-8"
            )
        await page.screenshot(path=folder / f"{sec:02}.jpg", type="jpeg", quality=90)
        if await page.locator("#download").is_visible():
            break
    await page.close()


async def main(opts):
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=chromium_path(), args=FLAGS
            )
            try:
                await asyncio.gather(
                    *(
                        probe(
                            browser,
                            base,
                            game,
                            opts.level or LEVELS[game],
                            opts.edition,
                            opts.length,
                        )
                        for game in opts.games
                    )
                )
            finally:
                await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("games", nargs="+")
    parser.add_argument("--edition", default="advanced")
    parser.add_argument("--level", type=int)
    parser.add_argument("--length", type=int, default=43)
    asyncio.run(main(parser.parse_args()))
