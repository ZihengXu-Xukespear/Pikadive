"""Measure Pikadive's local SenseVoice recognizer on prepared spoken clips."""
import argparse
import asyncio
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import time
import unicodedata

from skydive_agent.audio.asr import LocalSenseVoiceASR
from skydive_agent.config import ASRConfig


def units(text, language):
    text = unicodedata.normalize("NFKC", text).casefold()
    if language == "zh":
        return [c for c in text if c.isalnum()]
    # Treat apostrophes within English words consistently.
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)
    return re.findall(r"[^\W_]+", text, flags=re.UNICODE)


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        next_row = [i]
        for j, y in enumerate(b, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = next_row
    return row[-1]


def percentile(values, p):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * p) - 1)] if values else None


def summarize(rows):
    valid = [r for r in rows if "error" not in r]
    total_ref = sum(r["reference_length"] for r in valid)
    errors = sum(r["edit_distance"] for r in valid)
    audio = sum(r["audio_seconds"] for r in valid)
    latency = [r["recognition_ms"] for r in valid]
    return {"samples": len(rows), "recognized": len(valid), "failures": len(rows) - len(valid),
            "reference_units": total_ref, "edit_distance": errors,
            "error_rate": errors / total_ref if total_ref else None,
            "exact_match_rate": sum(r["exact_match"] for r in valid) / len(valid) if valid else None,
            "audio_seconds": audio, "recognition_ms_total": sum(latency),
            "rtf": sum(latency) / (audio * 1000) if audio else None,
            "latency_ms_mean": statistics.mean(latency) if latency else None,
            "latency_ms_p50": percentile(latency, .5), "latency_ms_p95": percentile(latency, .95)}


async def run(args):
    data = json.loads((args.data / "manifest.json").read_text(encoding="utf-8"))
    if data["format"] != "s16le" or data["channels"] != 1:
        raise ValueError("Expected mono s16le PCM")
    rate = data["sample_rate"]
    pcm = (args.data / "audio.pcm").read_bytes()
    config = ASRConfig(local_model_dir=str(args.model_dir or ""), language="")
    asr = LocalSenseVoiceASR(config, auto_download=False)
    start = time.perf_counter()
    await asr.prewarm()
    warm_ms = (time.perf_counter() - start) * 1000
    args.output.parent.mkdir(parents=True, exist_ok=True)
    groups = defaultdict(list)
    rows = []
    try:
        with args.output.open("w", encoding="utf-8") as out:
            for clip in data["clips"]:
                begin = clip["offset"]
                chunk = pcm[begin:begin + clip["bytes"]]
                if len(chunk) != clip["bytes"] or hashlib.sha256(chunk).hexdigest() != clip["sha256"]:
                    raise ValueError(f"PCM checksum mismatch: {clip['id']}")
                lang = clip["language"]
                ref = units(clip["reference"], lang)
                row = {"id": clip["id"], "language": lang, "audio_seconds": len(chunk) / (2 * rate),
                       "reference_length": len(ref)}
                try:
                    result = await asr.transcribe(chunk, rate)
                    pred = units(result.text, lang)
                    d = distance(ref, pred)
                    row.update(edit_distance=d, normalized_edit_distance=d / len(ref) if ref else None,
                               exact_match=ref == pred, recognition_ms=result.elapsed_ms)
                except Exception as exc:
                    row.update(error=type(exc).__name__)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                rows.append(row)
                groups[lang].append(row)
    finally:
        await asr.aclose()
    summary = {"model": "LocalSenseVoiceASR", "sample_rate": rate, "prewarm_ms": warm_ms,
               "normalization": "NFKC, casefold, punctuation removal; zh characters, en words",
               "by_language": {lang: summarize(group) for lang, group in sorted(groups.items())}}
    target = args.output.with_suffix(".summary.json")
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="Extracted arena-spoken-24k archive directory")
    parser.add_argument("--model-dir", type=Path, required=True, help="SenseVoice directory containing model.int8.onnx and tokens.txt")
    parser.add_argument("--output", type=Path, default=Path("asr-results.jsonl"))
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
