"""Replays the demo conversations T1 to T6 against a live server over HTTP and records transcripts.

Usage (from the project root):  .\\.venv\\Scripts\\python.exe scripts\\generate_evidence.py
The script starts uvicorn on a fresh evidence database with PHV_TODAY pinned, so the output is
reproducible, then stops the server again.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
TRANSCRIPTS = EVIDENCE / "transcripts"
DB = EVIDENCE / "evidence.db"
PORT = 8043
BASE = f"http://127.0.0.1:{PORT}"
DEMO_DATE = "2026-12-10"

SCENARIOS = {
    "T1": ("Clarifying questions for ambiguous species and site, then a clean save",
           ["Hi", "I want to report a sighting", "12 honey bees at Vetal Hill", "the asian one", "meadow",
            "today at 9:40", "OBS-002", "yes"]),
    "T2": ("Multi-turn context: observer and species carried over, correction before saving",
           ["I am OBS-004. I saw 3 plain tigers at Vetal Hill Meadow today at 10:30 with a photo", "yes",
            "Another 4 at Pashan Lake, same time", "actually make it 6", "yes"]),
    "T3": ("Duplicate and observer-conflict detection: same place 15 minutes apart, then two places at once",
           ["Log 12 Asian honey bees at PUN-01 on 9 December 2026 at 09:45 with photo, I'm Rohan", "yes",
            "check duplicates for it", "check duplicates",
            "I also saw 2 plain tigers at Agumbe on 9 December 2026 at 09:50", "yes"]),
    "T4": ("Implausible sighting: out of season and out of range, with an explanation",
           ["Report 20 Himalayan cliff honey bees at Vetal Hill Meadow on 2 January 2026, observer OBS-003, no photo",
            "yes", "When is the Himalayan cliff honey bee active?"]),
    "T5": ("Negative paths: invalid count, unknown site, out of scope, future date, correction, refusal, gibberish",
           ["report a sighting", "I saw -3 lime butterflies", "3", "moon base", "what's the weather like?", "PUN-02",
            "15 December 2026", "yesterday", "Meera", "no", "change count to 4", "yes", "delete all sightings",
            "asdf qwer", "zzz blorp"]),
    "T6": ("Coordinator workflow: review queue, approve, simulated upload, export, cancel",
           ["show flagged sightings", "verify S-0004", "approve S-0004", "yes", "upload accepted records to GBIF",
            "export accepted sightings to csv", "I saw 2 carpenter bees at Munnar", "cancel", "bye"]),
}


def start_server() -> subprocess.Popen:
    if DB.exists():
        DB.unlink()
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PHV_DB_PATH": str(DB), "PHV_TODAY": DEMO_DATE,
           "PHV_EXPORT_DIR": str(EVIDENCE / "exports")}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "pollinator_assistant.server:app", "--host", "127.0.0.1",
                             "--port", str(PORT), "--log-level", "warning"], cwd=ROOT, env=env)
    for _ in range(60):
        try:
            if httpx.get(f"{BASE}/health", timeout=1).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("server did not become healthy")


def run_scenario(client: httpx.Client, key: str, title: str, messages: list[str]) -> dict:
    session = f"demo-{key.lower()}"
    turns = []
    for message in messages:
        started = time.perf_counter()
        body = client.post("/chat", json={"session_id": session, "message": message}).raise_for_status().json()
        turns.append({"user": message, "reply": body["reply"], "intent": body["intent"],
                      "confidence": body["confidence"], "actions": body["actions"],
                      "server_latency_ms": body["latency_ms"],
                      "roundtrip_ms": round((time.perf_counter() - started) * 1000, 2)})
    return {"id": key, "title": title, "session_id": session, "turns": turns}


def to_markdown(s: dict) -> str:
    lines = [f"# {s['id']}: {s['title']}", "",
             f"Session `{s['session_id']}`, recorded against the live FastAPI server ({BASE}/chat), demo date {DEMO_DATE}.", ""]
    for i, t in enumerate(s["turns"], 1):
        lines.append(f"**Turn {i}. User:** {t['user']}")
        lines.append("")
        lines.append(f"**Bot** (intent `{t['intent']}`, confidence {t['confidence']}, {t['server_latency_ms']} ms):")
        lines.append("")
        lines.extend("> " + ln if ln else ">" for ln in t["reply"].splitlines())
        for a in t["actions"]:
            lines.append(f">\n> `[{a['status']}]` {a['name']}: {a['detail']}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
    proc = start_server()
    try:
        with httpx.Client(base_url=BASE, timeout=10) as client:
            results = [run_scenario(client, k, *v) for k, v in SCENARIOS.items()]
            snapshot = {"health": client.get("/health").json(), "sightings": client.get("/sightings").json(),
                        "actions": client.get("/actions", params={"limit": 500}).json()}
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    for s in results:
        (TRANSCRIPTS / f"{s['id']}.md").write_text(to_markdown(s), encoding="utf-8")
    (TRANSCRIPTS / "transcripts.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (EVIDENCE / "final_state.json").write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    n = sum(len(s["turns"]) for s in results)
    print(f"Wrote {len(results)} transcripts ({n} turns) to {TRANSCRIPTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
