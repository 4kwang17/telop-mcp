"""Precision / recall of the default emphasis rules and SFX cues on the held-out labelled sentences.

    uv run python scripts/bench_rules.py                          # current tree, dev and test splits
    uv run python scripts/bench_rules.py --baseline-rev f90e6d2   # before (that commit) vs after (this tree)
    uv run python scripts/bench_rules.py --split dev --misses     # list the dev errors (never tune on test)

Each sentence of tests/fixtures/rules_heldout_{ko,ja}.tsv goes through ``make_plan(script=...)`` with the default
preset, exactly what a caller gets without hints. Scored per caption unit:

- emphasis: a unit's predicted category (after the per-sentence density limit) against its label; precision,
  recall and F1 per category, plus micro-averaged precision / recall over all categories;
- SFX cues: a cue lands on the unit that starts at its time. It is a true positive when that unit is labelled
  "SFX wanted" and a false positive otherwise. Sentence SFX recall = sentences with a wanted SFX that got at least
  one cue on a wanted word.

``--baseline-rev`` exports the revision with ``git archive`` into .cache/bench-rules/<rev> (gitignored) and runs this
same script against it in a subprocess with PYTHONPATH=<export>/src, so both sides use the same fixtures and scorer.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {"ko": ROOT / "tests/fixtures/rules_heldout_ko.tsv", "ja": ROOT / "tests/fixtures/rules_heldout_ja.tsv"}
CATEGORIES = ["twist", "exclaim", "number", "failure", "success", "laugh", "elongation", "question", "shout"]


def load(lang: str) -> list[dict]:
    rows = []
    lines = [ln.rstrip("\n") for ln in FIXTURES[lang].read_text(encoding="utf-8").splitlines()]
    lines = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    head = lines[0].split("\t")
    for ln in lines[1:]:
        r = dict(zip(head, ln.split("\t")))
        spans = []
        if r["labels"] != "-":
            for item in r["labels"].split(" | "):
                span, cat = item.rsplit("=", 1)
                a = r["text"].index(span)
                spans.append((a, a + len(span), cat.rstrip("!"), cat.endswith("!")))
        r["spans"] = spans
        r["lang"] = lang
        rows.append(r)
    return rows


MECHANICAL = ("question", "shout")  # the guide gives these to the last unit of the sentence only


def gold_for(a: int, b: int, spans: list, last_of_span: dict) -> tuple[str | None, bool]:
    best, best_ov = (None, False), 0
    for k, (sa, sb, cat, sfx) in enumerate(spans):
        if cat in MECHANICAL and last_of_span.get(k) != (a, b):
            continue
        ov = min(b, sb) - max(a, sa)
        if ov > best_ov:
            best, best_ov = (cat, sfx), ov
    return best


def score_sentence(row: dict) -> dict:
    from telop_mcp.plan import make_plan

    text = row["text"]
    plan = make_plan(script=text, language=row["lang"])
    found, cur = [], 0
    for c in plan["cards"]:
        if c.get("kind", "speech") != "speech":
            continue
        for line in c["lines"]:
            for t in line:
                a = text.index(t["text"], cur)
                cur = a + len(t["text"])
                found.append((a, cur, t))
    last_of_span = {}
    for k, (sa, sb, _, _) in enumerate(row["spans"]):
        over = [(a, b) for a, b, _ in found if min(b, sb) > max(a, sa)]
        if over:
            last_of_span[k] = over[-1]
    toks = []
    for a, b, t in found:
        cat, sfx = gold_for(a, b, row["spans"], last_of_span)
        e = t.get("emphasis")
        toks.append({"text": t["text"], "start": t["start"], "pred": e["category"] if e else None,
                     "gold": cat, "gold_sfx": sfx})
    cues = []
    for q in plan["sfx_cues"]:
        hit = next((t for t in toks if abs(t["start"] - q["time"]) < 1e-6), None)
        cues.append({"sfx": q["sfx"], "word": hit["text"] if hit else None, "ok": bool(hit and hit["gold_sfx"])})
    return {"id": row["id"], "split": row["split"], "trap": row["trap"], "text": text, "tokens": toks, "cues": cues}


def measure(rows: list[dict]) -> dict:
    tp, fp, fn = Counter(), Counter(), Counter()
    cue_tp = cue_fp = 0
    sent_want = sent_hit = 0
    trap_bad = defaultdict(lambda: [0, 0])  # trap kind -> [sentences with a false emphasis or false cue, total]
    for r in rows:
        bad = False
        for t in r["tokens"]:
            p, g = t["pred"], t["gold"]
            if p and p == g:
                tp[p] += 1
            else:
                if p:
                    fp[p] += 1
                    bad = True
                if g:
                    fn[g] += 1
        for q in r["cues"]:
            if q["ok"]:
                cue_tp += 1
            else:
                cue_fp += 1
                bad = True
        if any(t["gold_sfx"] for t in r["tokens"]):
            sent_want += 1
            sent_hit += any(q["ok"] for q in r["cues"])
        if r["trap"]:
            trap_bad[r["trap"]][0] += bad
            trap_bad[r["trap"]][1] += 1

    def prf(t, f, n):
        p = t / (t + f) if t + f else None
        rc = t / (t + n) if t + n else None
        f1 = 2 * p * rc / (p + rc) if p and rc else (0.0 if p is not None and rc is not None else None)
        return {"tp": t, "fp": f, "fn": n, "precision": p, "recall": rc, "f1": f1}

    per = {c: prf(tp[c], fp[c], fn[c]) for c in CATEGORIES}
    T, F, N = sum(tp.values()), sum(fp.values()), sum(fn.values())
    return {"sentences": len(rows), "per_category": per, "micro": prf(T, F, N),
            "sfx": {"cues": cue_tp + cue_fp, "tp": cue_tp, "fp": cue_fp,
                    "precision": cue_tp / (cue_tp + cue_fp) if cue_tp + cue_fp else None,
                    "sentences_wanting_sfx": sent_want, "sentence_recall": sent_hit / sent_want if sent_want else None},
            "trap_sentences_with_false_output": {k: v for k, v in sorted(trap_bad.items())}}


def run_all(splits: list[str]) -> dict:
    import telop_mcp

    out = {"telop_mcp": str(Path(telop_mcp.__file__).resolve().parent), "results": {}}
    scored = {lang: [score_sentence(r) for r in load(lang)] for lang in ("ko", "ja")}
    for sp in splits:
        for lang in ("ko", "ja", "all"):
            rows = [s for lg in (("ko", "ja") if lang == "all" else (lang,)) for s in scored[lg]
                    if sp == "all" or s["split"] == sp]
            out["results"][f"{sp}/{lang}"] = measure(rows)
    out["scored"] = scored
    return out


def baseline(rev: str, splits: list[str]) -> dict:
    dest = ROOT / ".cache" / "bench-rules" / rev
    if not (dest / "src" / "telop_mcp").exists():
        dest.mkdir(parents=True, exist_ok=True)
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", rev, "src"], capture_output=True, check=True)
        subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)
    js = dest / "bench.json"
    env = {**os.environ, "PYTHONPATH": str(dest / "src")}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--split", *splits, "--json", str(js)],
                   env=env, check=True, stdout=subprocess.DEVNULL)
    return json.loads(js.read_text(encoding="utf-8"))


def fmt(x) -> str:
    return "  -  " if x is None else f"{100 * x:5.1f}"


def table(name: str, res: dict, before: dict | None) -> str:
    rows = [f"== {name}  ({res['sentences']} sentences)"]
    hdr = f"{'category':<11} {'P':>5} {'R':>5} {'F1':>5}  {'tp':>3} {'fp':>3} {'fn':>3}"
    rows.append(hdr + (f"   | before: {'P':>5} {'R':>5} {'F1':>5}  {'tp':>3} {'fp':>3} {'fn':>3}" if before else ""))

    def line(label, m, b):
        s = (f"{label:<11} {fmt(m['precision'])} {fmt(m['recall'])} {fmt(m['f1'])}  "
             f"{m['tp']:>3} {m['fp']:>3} {m['fn']:>3}")
        if b:
            s += (f"   |         {fmt(b['precision'])} {fmt(b['recall'])} {fmt(b['f1'])}  {b['tp']:>3} {b['fp']:>3} "
                  f"{b['fn']:>3}")
        return s

    for c in CATEGORIES:
        m = res["per_category"][c]
        if m["tp"] + m["fp"] + m["fn"] or (before and sum(before["per_category"][c][k] for k in ("tp", "fp", "fn"))):
            rows.append(line(c, m, before["per_category"][c] if before else None))
    rows.append(line("MICRO", res["micro"], before["micro"] if before else None))
    s, b = res["sfx"], (before or {}).get("sfx")
    rows.append(f"SFX cues    precision {fmt(s['precision'])}  ({s['tp']} ok / {s['cues']} cues), sentence recall "
                f"{fmt(s['sentence_recall'])} of {s['sentences_wanting_sfx']}"
                + (f"   | before: precision {fmt(b['precision'])} ({b['tp']} ok / {b['cues']} cues), sentence recall "
                   f"{fmt(b['sentence_recall'])}" if b else ""))
    traps = res["trap_sentences_with_false_output"]
    if traps:
        bt = (before or {}).get("trap_sentences_with_false_output", {})
        rows.append("trap sentences with a false emphasis or false cue: " + ", ".join(
            f"{k} {v[0]}/{v[1]}" + (f" (before {bt[k][0]})" if k in bt else "") for k, v in traps.items()))
    return "\n".join(rows)


def misses(scored: dict, split: str) -> str:
    out = []
    for lang in ("ko", "ja"):
        for s in scored[lang]:
            if split != "all" and s["split"] != split:
                continue
            errs = [f"{t['text']}:{t['pred'] or '-'}≠{t['gold'] or '-'}" for t in s["tokens"] if t["pred"] != t["gold"]]
            errs += [f"cue {q['sfx']}@{q['word']}" for q in s["cues"] if not q["ok"]]
            if errs:
                out.append(f"{s['id']} [{s['trap'] or ''}] {s['text']}  ->  " + "; ".join(errs))
    return "\n".join(out)


def bootstrap(after: dict, before: dict, split: str, n: int, seed: int = 0) -> str:
    """Paired bootstrap over sentences (units of one sentence are not independent): 95% interval of the
    after - before difference in emphasis micro-precision and SFX precision."""
    import random

    def counts(s: dict) -> tuple[int, int, int, int]:
        tp = sum(1 for t in s["tokens"] if t["pred"] and t["pred"] == t["gold"])
        pred = sum(1 for t in s["tokens"] if t["pred"])
        return tp, pred, sum(q["ok"] for q in s["cues"]), len(s["cues"])

    rows = []
    for lang in ("ko", "ja"):
        b = {s["id"]: s for s in before["scored"][lang]}
        rows += [(counts(s), counts(b[s["id"]])) for s in after["scored"][lang] if split == "all" or s["split"] == split]
    rng = random.Random(seed)
    diffs: dict[str, list[float]] = {"emphasis micro-precision": [], "SFX precision": []}
    for _ in range(n):
        smp = [rows[rng.randrange(len(rows))] for _ in rows]
        tot = [sum(x[side][k] for x in smp) for side in (0, 1) for k in range(4)]
        if tot[1] and tot[5]:
            diffs["emphasis micro-precision"].append(tot[0] / tot[1] - tot[4] / tot[5])
        if tot[3] and tot[7]:
            diffs["SFX precision"].append(tot[2] / tot[3] - tot[6] / tot[7])
    out = []
    for name, d in diffs.items():
        d.sort()
        lo, hi = d[int(0.025 * len(d))], d[min(len(d) - 1, int(0.975 * len(d)))]
        out.append(f"{name} after - before: 95% interval [{100 * lo:+.1f}, {100 * hi:+.1f}] points")
    return f"paired bootstrap, {split} split, {len(rows)} sentences, {n} resamples: " + "; ".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", nargs="+", default=["dev", "test"], choices=["dev", "test", "all"])
    ap.add_argument("--baseline-rev", help="git revision to compare against (e.g. f90e6d2)")
    ap.add_argument("--json", help="write the full results (incl. per-sentence scoring) to this file")
    ap.add_argument("--misses", action="store_true", help="list sentences with errors (in the chosen splits)")
    ap.add_argument("--bootstrap", type=int, default=0, metavar="N",
                    help="with --baseline-rev: paired bootstrap (N resamples) of the precision differences")
    a = ap.parse_args()
    res = run_all(a.split)
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    before = baseline(a.baseline_rev, a.split) if a.baseline_rev else None
    print(f"after:  telop_mcp from {res['telop_mcp']}")
    if before:
        print(f"before: telop_mcp from {before['telop_mcp']} ({a.baseline_rev})")
    for key, r in res["results"].items():
        print()
        print(table(key, r, before["results"][key] if before else None))
    if before and a.bootstrap:
        print()
        for sp in a.split:
            print(bootstrap(res, before, sp, a.bootstrap))
    if a.misses:
        for sp in a.split:
            print(f"\n-- errors on {sp}")
            print(misses(res["scored"], sp))


if __name__ == "__main__":
    main()
