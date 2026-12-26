"""Recompute the Pikadive tables from per-example JSONL using only the standard library."""
from collections import defaultdict
from pathlib import Path
import csv
import json
import math
import random
import re
import statistics

HERE = Path(__file__).resolve().parent
RESULT = HERE / "results"


def read(name):
    return [json.loads(x) for x in (RESULT / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()]


def percentile(values, q):
    return sorted(values)[math.ceil(len(values) * q) - 1]


def wilson(hits, n):
    z, p = 1.9599639845, hits / n
    shift = p + z*z/(2*n)
    delta = z * math.sqrt((p*(1-p)+z*z/(4*n))/n)
    return [round(100 * (shift + sign * delta)/(1+z*z/n), 2) for sign in (-1, 1)]


def normalize_reply(reply):
    """Offline point scoring only. Never turn model text into a live action."""
    text = reply.strip()
    direct = re.fullmatch(r"click\s+(\d{1,4})\s+(\d{1,4})(?:\s+left)?", text, re.I)
    if direct:
        m, fmt = direct, "click"
    elif text.startswith("<points "):
        # Only a single explicit x1,y1 prediction. Ignore quoted alt text.
        m = re.match(r'<points\s+x1="(\d{1,4})"\s+y1="(\d{1,4})"(?=\s|>)', text)
        if "x2=" in text or text.count("x1=") != 1:
            return None, "rejected"
        fmt = "xml"
    else:
        if (text[:1], text[-1:]) in (("[", "]"), ("(", ")")):
            text = text[1:-1].strip()
        m = re.fullmatch(r"(\d{1,4})(?:\s*,\s*|\s+)(\d{1,4})", text)
        fmt = "pair"
    if not m or max(map(int, m.groups())) > 1000:
        return None, "rejected"
    return [int(n) for n in m.groups()], fmt


def normalized(rows):
    out = []
    for r in rows:
        pt, form = normalize_reply(r["reply"]) if "error" not in r else (None, "error")
        hit = False
        if pt is not None:
            x, y, w, h = r["bbox"]
            px, py = (a*b/1000 for a,b in zip(pt,r["size"]))
            hit = x <= px <= x+w and y <= py <= y+h
        out.append(dict(r, point=pt, hit=hit, format=form, strict_hit=r["hit"]))
    return out


def score(rows):
    n = len(rows)
    total = 0
    for r in rows:
        if r["point"] is None:
            assert not r["hit"]
            continue
        x, y, w, h = r["bbox"]
        px, py = r["point"]
        W, H = r["size"]
        ok = x*1000 <= px*W <= (x+w)*1000 and y*1000 <= py*H <= (y+h)*1000
        assert ok == r["hit"], r["id"]
        total += ok
    return dict(n=n, hits=total, pct=round(100*total/n, 2), wilson95=wilson(total, n),
                bad_output=sum(r["point"] is None for r in rows), errors=sum("error" in r for r in rows))


def groups(rows):
    grouped = defaultdict(list)
    for r in rows:
        keys = ["all", r["split"], r["category"], r["split"]+"-"+r["category"]]
        if r["source"] == "windows":
            keys += ["windows", "windows-"+r["category"]]
        x, y, w, h = r["bbox"]
        grouped["small" if min(w/r["size"][0], h/r["size"][1]) < .02 else "large"].append(r)
        for key in keys:
            grouped[key].append(r)
    return {k:score(v) for k,v in grouped.items()}


def timings(a):
    out = {}
    for key in ("ttft_ms", "tpot_ms", "e2e_ms"):
        vals = [x[key] for x in a]
        out[key] = dict(median=round(statistics.median(vals), 3),
                        p95=percentile(vals, .95), mean=round(statistics.mean(vals), 3),
                        std=round(statistics.stdev(vals), 3))
    out["decode_tps"] = round(1000/statistics.median(x["tpot_ms"] for x in a), 2)
    out["n"] = len(a)
    return out


def speed():
    runs = []
    for tp in (1, 2):
        raw = read("speed-tp"+str(tp))
        assert len(raw) == 28 and not any("error" in r or r["tokens"] != 32 for r in raw)
        runs.append([x for x in raw if not x["warmup"]])
    a, b = runs
    assert len(a) == len(b) == 24
    assert all(x["payload_sha256"] == y["payload_sha256"] and x["prompt"] == y["prompt"] for x,y in zip(a,b))
    paired = {}
    rng = random.Random(42)
    for key in ("ttft_ms","tpot_ms","e2e_ms"):
        diff = [y[key]-x[key] for x,y in zip(a,b)]
        boots = [statistics.median(rng.choices(diff, k=len(diff))) for _ in range(5000)]
        paired[key] = {"dual_faster":sum(x<0 for x in diff), "median_delta":round(statistics.median(diff),3),
                       "bootstrap95":[round(percentile(boots,p),3) for p in (.025,.975)]}
    return {"tp1":timings(a), "tp2":timings(b), "tp2_minus_tp1":paired}


def compare(left, right):
    l, r = ({x["id"]:x for x in a} for a in (left, right))
    assert set(l) == set(r) and len(l) == 159
    improved = sum(r[i]["hit"] and not l[i]["hit"] for i in l)
    regressed = sum(l[i]["hit"] and not r[i]["hit"] for i in l)
    n = improved + regressed
    p = min(1.0, 2*sum(math.comb(n,i) for i in range(min(improved, regressed)+1))/2**n)
    return dict(won=improved,lost=regressed,delta_pp=round((improved-regressed)*100/len(l),2),mcnemar_p=float(f"{p:.6g}"))


def sensitivity(rows):
    """Score unclosed XML as failures, retaining the full denominator."""
    incomplete = [r for r in rows if r["format"] == "xml" and not r["reply"].rstrip().endswith("</points>")]
    hits = sum(r["hit"] for r in rows) - sum(r["hit"] for r in incomplete)
    return dict(n=len(rows), unclosed_xml=len(incomplete), hits_excluding_unclosed=hits,
                pct_excluding_unclosed=round(100 * hits / len(rows), 2))


def cluster_interval(rows):
    # Questions about the same screenshot are correlated. Draw whole
    # screenshots with replacement and retain all questions per draw.
    image_ids = json.loads((RESULT / "image-groups.json").read_text(encoding="utf8"))
    assert set(image_ids) == {r["id"] for r in rows}
    grouped = defaultdict(list)
    for r in rows:
        grouped[image_ids[r["id"]]].append(r["hit"])
    pairs = [(sum(v),len(v)) for v in grouped.values()]
    rng = random.Random(42)
    ratios = []
    for _ in range(5000):
        hits, totals = zip(*rng.choices(pairs, k=len(pairs)))
        ratios.append(100*sum(hits)/sum(totals))
    return dict(images=len(pairs), bootstrap95=[round(percentile(ratios,p),2) for p in (.025,.975)])


def summarize():
    main = read("ground-tp2")
    assert len({r["id"] for r in main}) == len(main) == 1272
    for split, n in zip(("desktop","mobile","web"), (334,501,437)):
        assert {r["id"] for r in main if r["split"] == split} == {f"{split}-{i:03}" for i in range(n)}
    detail, agent = read("detail-tp2"), read("agent-tp2")
    strict = {k: groups(v) for k,v in [("ground",main),("detail",detail),("agent",agent)]}
    main, detail, agent = [normalized(rows) for rows in (main,detail,agent)]
    win = [r for r in main if r["source"] == "windows"]
    report = dict(speed=speed(), screenshots=cluster_interval(main), sensitivity=sensitivity(main),
                  strict=strict, grounding=groups(main), detail=groups(detail), agent=groups(agent),
                  win_matched={"detail":compare(win,detail),"agent":compare(win,agent)})
    (RESULT / "summary.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    with (RESULT / "examples.csv").open("w", encoding="utf-8-sig", newline="") as f:
        columns = ["test","id","source","category","strict_hit","format","hit","point","bbox","size","sent","jpeg","ttft_ms","e2e_ms","tokens","error"]
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sorted(main + agent + detail, key=lambda x: (x["test"],x["id"])))
    return report


if __name__ == "__main__":
    data = summarize()
    print(data["speed"],data["grounding"]["all"],data["win_matched"])
