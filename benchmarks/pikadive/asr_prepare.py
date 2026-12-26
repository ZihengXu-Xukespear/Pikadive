"""Extract the Arena's spoken clips, verify their hashes and package them.

Run with Python and ffmpeg on PATH. The archive contains only PCM and references
needed for scoring. No audio is synthesized or played.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

RATE = 24000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[2]
    parser.add_argument("--voice", type=Path, default=root / "skydive-arena" / "voice")
    parser.add_argument("--out", type=Path, default=root.parent / ".omx" / "asr")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    manifest = json.loads((args.voice / "manifest.json").read_text(encoding="utf-8"))["clips"]
    records, chunks, offset = [], [], 0
    for lang in ("en", "zh"):
        js = (args.voice / f"{lang}.js").read_text(encoding="utf-8")
        clips = json.loads(js.split(f"ArenaClips.{lang}=", 1)[1].strip().removesuffix(";"))
        for key, encoded in clips.items():
            # The chorus cue accompanies the melody task. Exclude it entirely.
            if key.startswith("chorus"):
                continue
            ident = f"{lang}.{key}"
            meta = manifest[ident]
            pcm = base64.b64decode(encoded, validate=True)
            digest = hashlib.sha256(pcm).hexdigest()
            if digest != meta["pcm_sha256"] or len(pcm) % 2:
                raise ValueError(f"Invalid PCM for {ident}")
            records.append({"id": ident, "language": lang, "reference": meta["text"],
                            "offset": offset, "bytes": len(pcm), "sha256": digest})
            chunks.append(pcm)
            offset += len(pcm)
    raw = b"".join(chunks)
    # One conversion for the full stream. Preserve sample boundaries and hashes.
    proc = subprocess.run([args.ffmpeg, "-v", "error", "-f", "s16le", "-ar", str(RATE),
                           "-ac", "1", "-i", "pipe:0", "-f", "s16le", "-ar", str(RATE),
                           "-ac", "1", "pipe:1"], input=raw, capture_output=True, check=True)
    if proc.stdout != raw:
        raise ValueError("ffmpeg changed PCM samples; offsets cannot be reused")
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / "arena-spoken-24k.zip"
    meta = {"format": "s16le", "sample_rate": RATE, "channels": 1, "clips": records}
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("manifest.json", json.dumps(meta, ensure_ascii=False))
        z.writestr("audio.pcm", proc.stdout)
    print(f"{len(records)} spoken clips, {offset / (RATE * 2):.2f}s -> {archive}")


if __name__ == "__main__":
    main()
