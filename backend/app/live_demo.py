"""Live-mode demo: four short news-style paragraphs about a fictional company, end to end.

Needs a running backend in live mode (CHRONO_MODE=live, Neo4j up, an LLM key):
    uv run python -m app.live_demo [--api http://localhost:8000]

Each paragraph is posted as free text to /api/episodes. Graphiti extracts the facts with the real
LLM, ChronoGraph decides; the script prints what Graphiti extracted, how ChronoGraph classified it,
how many LLM calls each step used, and then compares the answers of all three systems.
Nothing here is pre-computed: every line printed comes from the running system.
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

SOURCES = [
    {"id": "official_0", "type": "official", "prior": 0.9, "name": "Nimbus Robotics press office"},
    {"id": "news_0", "type": "news", "prior": 0.7, "name": "Deccan Tech Daily"},
    {"id": "news_1", "type": "news", "prior": 0.7, "name": "Startup Ledger"},
    {"id": "forum_0", "type": "forum", "prior": 0.4, "name": "RoboForum user post"},
]

EPISODES = [
    ("official_0", "2024-02-10",
     "Nimbus Robotics has appointed Meera Iyer as chief executive officer, effective 1 February 2024. "
     "Before joining Nimbus Robotics, Iyer worked at Orion Systems from 2017 until 2023. "
     "Nimbus Robotics is headquartered in Bengaluru."),
    ("news_0", "2025-04-20",
     "Nimbus Robotics reported revenue of 40 Cr for fiscal year 2024, CEO Meera Iyer told shareholders. "
     "Anil Kapoor and Sara Thomas sit on the board of Nimbus Robotics."),
    ("official_0", "2025-10-05",
     "Correction: Nimbus Robotics has restated its fiscal year 2024 revenue to 36 Cr after an audit "
     "found that one contract had been booked twice."),
    ("forum_0", "2026-08-12",
     "Rumour on the forum: Daniel Roy is reportedly the new CEO of Nimbus Robotics."),
]

QUESTIONS = [
    "Who is Nimbus Robotics's CEO now?",
    "What was Nimbus Robotics's 2024 revenue?",
    "Where did Nimbus Robotics's 2024 CEO work before joining?",
    "Who sits on Nimbus Robotics's board?",
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", default="http://localhost:8000")
    a = ap.parse_args(argv)
    c = httpx.Client(base_url=a.api, timeout=None)  # live LLM calls can be slow; never cut a request
    h = c.get("/api/health").json()
    print(f"mode={h['mode']} neo4j={h['neo4j']} llm={h.get('llm')}")
    if h["mode"] != "live" or h.get("live_problem"):
        print(f"live mode not ready: {h.get('live_problem') or 'CHRONO_MODE is not live'}")
        return 2
    c.post("/api/workspace/reset", json={})
    for s in SOURCES:
        c.post("/api/sources", json=s)
    for i, (src, ref, text) in enumerate(EPISODES, start=1):
        t0 = time.perf_counter()
        r = c.post("/api/episodes", json={"source_id": src, "reference_time": ref, "text": text})
        r.raise_for_status()
        d = r.json()["detail"]
        print(f"\n[{i}] {src} {ref} ({time.perf_counter() - t0:.1f}s, LLM calls: {d['llm_calls']})")
        for f in d["graphiti_facts"]:
            got = f["claim"]
            arrow = (f"-> {got['s']} {got['p']} {got['o']} from {got['valid_from']} cue={got['cue']} "
                     f"conf={got['confidence']}" if got else f"-> skipped: {f['skipped']}")
            print(f"    graphiti: {f['name']}: {f['fact']!r} valid_at={f['valid_at']} invalid_at={f['invalid_at']}")
            print(f"      {arrow}")
        log = {"done": False}
        for _ in range(600):  # trace events are paced for the UI; wait until the batch is complete
            log = c.get(f"/api/trace/{r.json()['batch_id']}").json()
            if log["done"]:
                break
            time.sleep(0.1)
        for e in log.get("events", []):
            if e["stage"] in ("F3", "F2"):
                print(f"    {e['stage']}: {e['title']} ({e.get('decided_by')})")
    print("\nAnswers:")
    rows = c.post("/api/compare", json={"questions": QUESTIONS}).json()["rows"]
    for r in rows:
        print(f"  Q: {r['question']}")
        if r.get("error"):
            print(f"     error: {r['error']}")
            continue
        print(f"     ChronoGraph: {r['chronograph']['values']}  -- {r['chronograph']['text']}")
        for name, b in r["baselines"].items():
            print(f"     {name}: {b['values']}")
    print(f"\nworkspace: {c.get('/api/health').json()['workspace']['llm_calls']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
