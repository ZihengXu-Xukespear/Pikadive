"""Pikadive evaluation. Model input is the public image + instruction only."""
import argparse
import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import sys
import time
import zipfile

import httpx
from PIL import Image

MODEL = "Qwen3.6-35B-A3B"
HOST = "http://127.0.0.1:18182/v1"
SPLITS = ("desktop", "mobile", "web")
HASHES = {
    "desktop.json": "96f494e0b28eead9187c67794b02bde63350b9cb753acc5fc0384fa77c7182a4",
    "mobile.json": "fdd1595b64179e31407eed5929fa12e80adc6ba2ee372a3802d36da379ea1825",
    "web.json": "3e89e245d69f56a8e8f430917dc02f95b6fc36f8c8f2836c2cafe4dad10e823d",
    "images.zip": "750555b8b06e3898634c610cd904600feb7ec7ca530e625a00c1416a73d829ee",
}
GROUND = ("You are a GUI grounding assistant. Locate the element specified in the screenshot. "
          "Return only click X Y where (X,Y) is the center of the target in normalized "
          "integer coordinates 0 to 1000 for each axis, with origin at top left.")


def cases():
    for name, digest in HASHES.items():
        with open(name, "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise RuntimeError(f"Checksum mismatch for {name}")
    samples = []
    for split in SPLITS:
        for i, row in enumerate(json.loads(Path(split + ".json").read_bytes())):
            samples.append(dict(row, sample=f"{split}-{i:03}", split=split))
    by_image = {r["sample"]: hashlib.sha256(r["img_filename"].encode()).hexdigest()[:16] for r in samples}
    Path("image-groups.json").write_text(json.dumps(by_image, indent=1), encoding="utf8")
    if len(samples) != 1272:
        raise RuntimeError("Unexpected release")
    return samples


def prepare(archive, item, edge, quality):
    name = "screenspotv2_image/" + item["img_filename"]
    with Image.open(io.BytesIO(archive.read(name))) as src:
        w, h = src.size
        src.thumbnail((edge, edge), Image.Resampling.BILINEAR)
        out = io.BytesIO()
        src.convert("RGB").save(out, format="JPEG", quality=quality)
        jpeg = base64.b64encode(out.getvalue()).decode()
        return [w, h], list(src.size), jpeg


def point(reply):
    m = re.match(r"^\s*click\s+(\d{1,4})\s+(\d{1,4})(?:\s|$)", reply, re.I)
    if m and max(map(int, m.groups())) <= 1000:
        return [int(x) for x in m.groups()]
    return None


def score(box, predicted, size):
    if predicted is None:
        return False
    x, y, width, height = box
    px, py = [a*b/1000 for a, b in zip(predicted, size)]
    return x <= px <= x+width and y <= py <= y+height


def production_prompt():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from skydive_agent.agent.prompts import build_system_prompt
    return build_system_prompt("windows", coord_space="normalized")


async def request(client, row, args, archive, system):
    kind = args.test
    speed = kind == "speed"
    pixels = kind == "agent" and getattr(args, "upstream_pixels", False)
    edge, quality = (1920, 90) if kind == "detail" else (1280, 58)
    size, sent, img = await asyncio.to_thread(prepare, archive, row, edge, quality)
    goal = row["instruction"]
    if speed:
        goal = f"Describe the interface in 80 words and say how to perform this task: {goal}"
    elif kind == "agent":
        goal = (f"[MODE: FAST_ACTION]\nUser request (text): Click the following target once: {goal}\n"
                f"Initial screenshot {sent[0]}x{sent[1]}. Coordinates normalized to 0..1000. Step: 1/36\n"
                "Output the first click command only.")
    if pixels:
        goal = goal.replace("Coordinates normalized to 0..1000.", "Coordinates in screenshot pixels.")
    body = dict(model=getattr(args, "model", MODEL), temperature=0, seed=42, max_tokens=32,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": [
                              {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img}},
                              {"type": "text", "text": goal}]}],
                stream=True, stream_options={"include_usage": True},
                chat_template_kwargs={"enable_thinking": False})
    if speed:
        body["ignore_eos"] = True
    result = dict(test=kind, tp=args.tp, id=row["sample"], split=row["split"], source=row["data_source"],
                  category=row["data_type"], size=size, sent=sent, jpeg=quality,
                  payload_sha256=hashlib.sha256(json.dumps(body).encode()).hexdigest())
    start = time.perf_counter()
    first, last, reply, usage = None, None, "", {}
    try:
        async with client.stream("POST", "/chat/completions", json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                data = json.loads(line[6:])
                if data.get("usage"):
                    usage = data["usage"]
                if data.get("choices"):
                    delta = data["choices"][0]["delta"].get("content")
                    if delta:
                        last = time.perf_counter()
                        if first is None:
                            first = last
                        reply += delta
        n = usage["completion_tokens"]
        if first is None or last is None or (speed and n != 32):
            raise ValueError("Unexpected output length")
        result.update(ttft_ms=round(1000*(first-start), 2), prompt=usage["prompt_tokens"], tokens=n,
                      tpot_ms=round(1000*(last-first)/(n-1), 3) if n > 1 else None)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        result["error"] = str(exc)[:200]
    result["e2e_ms"] = round(1000*(time.perf_counter()-start), 2)
    if not speed:
        pred = point(reply) if "error" not in result else None
        hit = score(row["bbox"], pred, size)
        if pixels:
            match = re.match(r"^\s*click\s+(\d+)\s+(\d+)(?:\s|$)",reply,re.I)
            pred = list(map(int,match.groups())) if match and "error" not in result else None
            hit = score(row["bbox"], [v*1000/d for v,d in zip(pred,sent)] if pred else None, size)
            result["coord_space"] = "pixel"
        result.update(reply=reply[:160], point=pred, bbox=row["bbox"], hit=hit)
    return result


async def run(args):
    rows = cases()
    system = GROUND
    if args.test == "speed":
        system = "You describe computer interfaces accurately."
        unique = list({r["img_filename"]: r for r in rows if r["split"] == "desktop"}.values())
        rows = random.Random(42).sample(unique, 28)
    elif args.test in ("detail", "agent"):
        rows = [r for r in rows if r["split"] == "desktop" and r["data_source"] == "windows"]
        if args.test == "agent":
            system = getattr(args, "agent_prompt", None) or production_prompt()
    label = getattr(args, "label", args.test)
    path = Path(f"{label}-tp{args.tp}.jsonl")
    if args.limit:
        rows, path = rows[:args.limit], Path("pilot-" + path.name)
    done = set()
    if path.exists():
        if not args.resume:
            raise RuntimeError(f"{path} exists. Use a new directory or --resume.")
        done = {json.loads(line)["id"] for line in path.read_text().splitlines()}
    print(args.test, args.tp, "N", len(rows), "resuming", len(done), flush=True)
    pending = [(i, r) for i, r in enumerate(rows) if r["sample"] not in done]
    start = time.perf_counter()
    workers = 1 if args.test == "speed" else 4
    headers = {"Authorization": "Bearer " + os.environ["VLLM_API_KEY"]}
    async with httpx.AsyncClient(base_url=getattr(args, "host", HOST), headers=headers, timeout=90, trust_env=False) as client:
        with zipfile.ZipFile("images.zip") as archive, path.open("a", encoding="utf8") as out:
            queue = iter(pending)
            count, errors = len(done), 0

            async def worker():
                nonlocal count, errors
                for i, row in queue:
                    res = await request(client, row, args, archive, system)
                    res["warmup"] = args.test == "speed" and i < 4
                    out.write(json.dumps(res, ensure_ascii=False) + "\n")
                    out.flush()
                    count += 1
                    if "error" in res:
                        errors += 1
                        print("ERROR", res["error"], flush=True)
                        if errors >= 4:
                            raise RuntimeError("Too many request failures")
                    if count <= 2 or count % 50 == 0 or count == len(rows):
                        print(count, "of", len(rows), "elapsed", round(time.perf_counter()-start, 2),
                              "s", "latest", res.get("ttft_ms"), res.get("e2e_ms"), flush=True)

            await asyncio.gather(*(worker() for _ in range(workers)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("test", choices=["speed", "ground", "detail", "agent"])
    parser.add_argument("--tp", type=int, choices=(1, 2), required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int)
    asyncio.run(run(parser.parse_args()))
