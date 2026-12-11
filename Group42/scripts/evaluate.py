"""Offline evaluation: intent accuracy and macro F1, verification precision and recall, latency.

Usage (from the project root):  .\\.venv\\Scripts\\python.exe scripts\\evaluate.py
Writes evidence/metrics.json and evidence/metrics.md. The data sets are small and synthetic, so the
numbers describe this prototype on these cases only.
"""
from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from pollinator_assistant.catalogue import Catalogue  # noqa: E402
from pollinator_assistant.config import get_settings  # noqa: E402
from pollinator_assistant.nlu import NLU  # noqa: E402
from pollinator_assistant.server import create_app  # noqa: E402
from pollinator_assistant.verification import VerificationEngine  # noqa: E402

DATA = ROOT / "tests" / "data"
EVIDENCE = ROOT / "evidence"
TODAY = date(2026, 12, 10)


def prf(gold: list[str], pred: list[str], label: str) -> dict:
    tp = sum(g == label and p == label for g, p in zip(gold, pred))
    fp = sum(g != label and p == label for g, p in zip(gold, pred))
    fn = sum(g == label and p != label for g, p in zip(gold, pred))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3), "support": tp + fn}


def evaluate_intents(cat: Catalogue) -> dict:
    nlu = NLU(cat, today=lambda: TODAY)
    cases = json.loads((DATA / "intent_eval.json").read_text(encoding="utf-8"))
    gold, pred, errors = [], [], []
    for c in cases:
        p = nlu.parse(c["text"], expecting=c.get("expecting")).intent
        gold.append(c["intent"])
        pred.append(p)
        if p != c["intent"]:
            errors.append({"text": c["text"], "gold": c["intent"], "predicted": p})
    labels = sorted(set(gold))
    per_class = {lab: prf(gold, pred, lab) for lab in labels}
    return {"n": len(cases), "classes": len(labels),
            "accuracy": round(sum(g == p for g, p in zip(gold, pred)) / len(cases), 3),
            "macro_f1": round(statistics.mean(v["f1"] for v in per_class.values()), 3),
            "per_class": per_class, "errors": errors}


def category(result) -> str:
    codes = {f.code for f in result.findings}
    if result.verdict == "LIKELY_DUPLICATE" or "POSSIBLE_DOUBLE_COUNT" in codes:
        return "duplicate"
    return {"IMPLAUSIBLE": "implausible", "NEEDS_REVIEW": "review"}.get(result.verdict, "plausible")


def evaluate_verification(cat: Catalogue) -> dict:
    engine = VerificationEngine(cat)
    cases = json.loads((DATA / "verification_eval.json").read_text(encoding="utf-8"))

    def located(rec: dict) -> dict:
        site = cat.sites[rec["site_id"]]
        return {**rec, "lat": site["lat"], "lon": site["lon"]}

    gold, pred, rows = [], [], []
    for c in cases:
        res = engine.verify(located(c["record"]), [located(e) for e in c.get("existing", [])])
        p = category(res)
        gold.append(c["gold"])
        pred.append(p)
        rows.append({"id": c["id"], "gold": c["gold"], "predicted": p, "verdict": res.verdict, "score": res.score,
                     "findings": [f.code for f in res.findings], "note": c["note"]})
    flag_gold = [g != "plausible" for g in gold]
    flag_pred = [p != "plausible" for p in pred]
    return {"n": len(cases),
            "category_accuracy": round(sum(g == p for g, p in zip(gold, pred)) / len(cases), 3),
            "flag_accuracy": round(sum(g == p for g, p in zip(flag_gold, flag_pred)) / len(cases), 3),
            "duplicate": prf(gold, pred, "duplicate"), "implausible": prf(gold, pred, "implausible"),
            "flagged": prf(["y" if f else "n" for f in flag_gold], ["y" if f else "n" for f in flag_pred], "y"),
            "cases": rows}


def evaluate_latency(turns: int = 200, repeats: int = 3) -> dict:
    """Replay a 14-message script for `turns` turns, `repeats` times, each run on a fresh database."""
    script = ["hi", "I saw 3 plain tigers at BLR-01 today at 10:30", "OBS-001", "yes", "check duplicates",
              "show flagged sightings", "when is the southern birdwing active?", "verify S-0004", "what's the weather",
              "report 2 lime butterflies at PUN-02 yesterday", "Meera", "no", "change count to 5", "cancel"]

    def summary(values: list[float]) -> dict:
        qs = statistics.quantiles(values, n=100)
        return {"p50": round(statistics.median(values), 1), "p95": round(qs[94], 1), "max": round(max(values), 1)}

    server_all, roundtrip_all, runs = [], [], []
    for run in range(repeats):
        with tempfile.TemporaryDirectory() as tmp:
            settings = get_settings(db_path=Path(tmp) / "latency.db", export_dir=Path(tmp) / "exports")
            server_ms, roundtrip_ms = [], []
            with TestClient(create_app(settings, today=lambda: TODAY)) as client:
                for i in range(turns):
                    session = f"lat-{i // len(script)}"
                    started = time.perf_counter()
                    body = client.post("/chat", json={"session_id": session, "message": script[i % len(script)]}).json()
                    roundtrip_ms.append((time.perf_counter() - started) * 1000)
                    server_ms.append(body["latency_ms"])
        runs.append({"run": run + 1, "server_ms": summary(server_ms), "roundtrip_ms": summary(roundtrip_ms)})
        server_all += server_ms
        roundtrip_all += roundtrip_ms

    return {"turns": turns, "repeats": repeats, "server_ms": summary(server_all),
            "roundtrip_ms": summary(roundtrip_all), "runs": runs,
            "note": "in-process HTTP (Starlette TestClient), SQLite on local disk, single user, batch size 1"}


def evaluate_transcripts() -> dict | None:
    path = EVIDENCE / "transcripts" / "transcripts.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    statuses = Counter(a["status"] for s in data for t in s["turns"] for a in t["actions"])
    saves = sum(1 for s in data for t in s["turns"] for a in t["actions"]
                if a["name"] == "save_sighting" and a["status"] == "SUCCESS")
    return {"scenarios": len(data), "turns": sum(len(s["turns"]) for s in data), "reports_saved": saves,
            "action_status_counts": dict(statuses),
            "intent_counts": dict(Counter(t["intent"] for s in data for t in s["turns"]))}


def to_markdown(m: dict) -> str:
    i, v, lat = m["intent"], m["verification"], m["latency"]
    out = ["# PolliCheck evaluation results", "",
           "All data sets are small and synthetic (written by the team), so these figures describe the prototype on",
           "these cases only and are not a general accuracy claim.", "",
           "## Intent recognition", "",
           f"{i['n']} held-out utterances over {i['classes']} intents: accuracy **{i['accuracy']}**, macro F1 **{i['macro_f1']}**.", "",
           "| Intent | Precision | Recall | F1 | Support |", "|---|---|---|---|---|"]
    out += [f"| {k} | {x['precision']} | {x['recall']} | {x['f1']} | {x['support']} |" for k, x in i["per_class"].items()]
    out += ["", "Misclassified utterances:", ""]
    out += [f"* \"{e['text']}\": expected {e['gold']}, got {e['predicted']}" for e in i["errors"]] or ["* none"]
    out += ["", "## Verification", "",
            f"{v['n']} labelled cases: category accuracy **{v['category_accuracy']}**, flag accuracy **{v['flag_accuracy']}**.", "",
            "| Target | Precision | Recall | F1 | Support |", "|---|---|---|---|---|"]
    for key in ("duplicate", "implausible", "flagged"):
        x = v[key]
        out.append(f"| {key} | {x['precision']} | {x['recall']} | {x['f1']} | {x['support']} |")
    out += ["", "| Case | Gold | Predicted | Verdict | Score | Note |", "|---|---|---|---|---|---|"]
    out += [f"| {r['id']} | {r['gold']} | {r['predicted']} | {r['verdict']} | {r['score']} | {r['note']} |" for r in v["cases"]]
    out += ["", "## Latency", "",
            f"{lat['repeats']} runs of {lat['turns']} chat turns each, fresh database per run ({lat['note']}).", "",
            "| Measure | p50 ms | p95 ms | max ms |", "|---|---|---|---|",
            f"| Server processing, all runs | {lat['server_ms']['p50']} | {lat['server_ms']['p95']} | {lat['server_ms']['max']} |",
            f"| HTTP round trip, all runs | {lat['roundtrip_ms']['p50']} | {lat['roundtrip_ms']['p95']} | {lat['roundtrip_ms']['max']} |"]
    out += [f"| Server processing, run {r['run']} | {r['server_ms']['p50']} | {r['server_ms']['p95']} | {r['server_ms']['max']} |"
            for r in lat["runs"]]
    if m.get("transcripts"):
        t = m["transcripts"]
        out += ["", "## Demo transcripts", "",
                f"{t['scenarios']} scenarios, {t['turns']} turns, {t['reports_saved']} reports saved. "
                f"Action labels: {', '.join(f'{k} {n}' for k, n in sorted(t['action_status_counts'].items()))}."]
    return "\n".join(out) + "\n"


def main() -> int:
    cat = Catalogue.load()
    metrics = {"intent": evaluate_intents(cat), "verification": evaluate_verification(cat),
               "latency": evaluate_latency(), "transcripts": evaluate_transcripts()}
    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (EVIDENCE / "metrics.md").write_text(to_markdown(metrics), encoding="utf-8")
    i, v, lat = metrics["intent"], metrics["verification"], metrics["latency"]
    print(f"intent accuracy {i['accuracy']} macro F1 {i['macro_f1']} errors {len(i['errors'])}")
    print(f"verification category acc {v['category_accuracy']} dup {v['duplicate']} impl {v['implausible']}")
    print(f"latency server p50 {lat['server_ms']['p50']} p95 {lat['server_ms']['p95']} ms")
    for e in i["errors"]:
        print("  intent miss:", e)
    for r in v["cases"]:
        if r["gold"] != r["predicted"]:
            print("  verification miss:", r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
