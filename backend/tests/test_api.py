"""API tests (offline mode) via FastAPI's httpx-based TestClient, including the SSE stream."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.synth.demo_acme import DEMO_QUESTIONS


@pytest.fixture
def client(tmp_path):
    app = create_app()
    app.state.workspace.delay_ms = 0
    app.state.results_dir = str(tmp_path)
    with TestClient(app) as c:
        yield c


def wait_done(c, batch_id, timeout=10.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = c.get(f"/api/trace/{batch_id}").json()
        if r["done"]:
            return r
        time.sleep(0.02)
    raise AssertionError("batch did not finish")


def sse_frames(c, batch_id, headers=None):
    frames, cur = [], {}
    with c.stream("GET", f"/api/trace/{batch_id}/stream", headers=headers or {}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if not line:
                if cur:
                    frames.append(cur)
                    if cur.get("event") == "done":
                        break
                cur = {}
                continue
            k, _, v = line.partition(": ")
            cur[k] = v
    return frames


def run_questions(c, questions, **kw):
    b = c.post("/api/questions/batch", json={"questions": questions, **kw}).json()["batch_id"]
    wait_done(c, b)
    return b, c.get(f"/api/answers/{b}").json()["answers"]


def test_health_and_error_format(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["mode"] == "offline" and h["neo4j"] == "not_used"
    r = client.get("/api/trace/nope")
    assert r.status_code == 404 and set(r.json()) == {"error", "detail"}


def test_demo_flow_end_to_end(client):
    r = client.post("/api/workspace/load-demo").json()
    assert r["counts"]["n_claims"] == 15 and r["batch_id"]
    load = wait_done(client, r["batch_id"])
    stages = {e["stage"] for e in load["events"]}
    assert {"INGEST", "F1", "F3", "F2", "CORROBORATE", "F5"} <= stages

    batch_id, ans = run_questions(client, DEMO_QUESTIONS)
    assert [a["chronograph"]["correct"] for a in ans] == [True, True, True, True]
    by_q = {a["question"]: a for a in ans}
    assert by_q["Who is Acme's CEO now?"]["chronograph"]["values"] == ["Rahul Mehta"]
    assert by_q["Who is Acme's CEO now?"]["baselines"]["NewestWins"]["values"] == ["Vikram Das"]
    assert by_q["Who is Acme's CEO now?"]["baselines"]["NewestWins"]["correct"] is False
    assert by_q["Where did Acme's 2025 CEO work before joining?"]["chronograph"]["values"] == ["Zenith Labs"]
    assert by_q["Where did Acme's 2025 CEO work before joining?"]["baselines"]["NewestWins"]["correct"] is False
    assert by_q["What was Acme's 2024 revenue?"]["chronograph"]["values"] == ["12 Cr"]
    assert len(by_q["Who sits on Acme's board?"]["chronograph"]["values"]) == 4
    assert by_q["Who sits on Acme's board?"]["baselines"]["LatestDocument"]["correct"] is False

    frames = sse_frames(client, batch_id)
    assert frames[-1]["event"] == "done"
    evts = [json.loads(f["data"]) for f in frames if f.get("event") == "trace"]
    assert {"PLAN", "F4", "ANSWER", "BASELINE"} <= {e["stage"] for e in evts}
    # reconnect: resume after a given seq
    resumed = sse_frames(client, batch_id, headers={"Last-Event-ID": str(evts[2]["seq"])})
    assert len([f for f in resumed if f.get("event") == "trace"]) == len(evts) - 3
    with client.stream("GET", f"/api/trace/{batch_id}/stream?after={evts[-2]['seq']}") as r:
        body = "".join(r.iter_text())
    assert body.count("event: trace") == 1 and "event: done" in body

    src = {s["id"]: s for s in client.get("/api/sources").json()}
    assert src["forum_0"]["reliability"] < 0.4 < src["official_0"]["reliability"]
    assert len(src["forum_0"]["history"]) >= 2


def test_attack_then_rerun(client):
    wait_done(client, client.post("/api/workspace/load-demo").json()["batch_id"])
    r = client.post("/api/attack", json={"source_id": "forum_7", "object": "Mallory Shah",
                                         "valid_from": "2026-11-20"}).json()
    ev = wait_done(client, r["batch_id"])["events"]
    assert any(e["stage"] == "F2" for e in ev)
    _, ans = run_questions(client, ["Who is Acme's CEO now?"])
    a = ans[0]
    assert a["chronograph"]["values"] == ["Rahul Mehta"] and a["chronograph"]["correct"]
    assert a["baselines"]["NewestWins"]["values"] == ["Mallory Shah"]
    assert any(s["id"] == "forum_7" for s in client.get("/api/sources").json())


def test_compare_with_ablation_flags(client):
    wait_done(client, client.post("/api/workspace/load-demo").json()["batch_id"])
    full = client.post("/api/compare", json={"questions": DEMO_QUESTIONS}).json()["rows"]
    assert all(r["chronograph"]["correct"] for r in full)
    no_f2 = client.post("/api/compare", json={"questions": DEMO_QUESTIONS[:1], "flags": {"f2": False}}).json()
    assert no_f2["rows"][0]["chronograph"]["values"] == ["Vikram Das"]
    no_f4 = client.post("/api/compare", json={"questions": [DEMO_QUESTIONS[2]], "flags": {"f4": False}}).json()
    assert no_f4["rows"][0]["chronograph"]["correct"] is False
    no_f1 = client.post("/api/compare", json={"questions": [DEMO_QUESTIONS[3]], "flags": {"f1": False}}).json()
    assert no_f1["rows"][0]["chronograph"]["correct"] is False


def test_timeline_registry_summaries(client):
    wait_done(client, client.post("/api/workspace/load-demo").json()["batch_id"])
    tl = client.get("/api/timeline/acme", params={"relation": "CEO_OF"}).json()
    assert tl["entity"] == "Acme"
    assert {e["o"]: e["state"] for e in tl["edges"]} == {"Rahul Mehta": "SUPPORTED", "Vikram Das": "REJECTED"}
    assert any(e["o"] == "Vikram Das" and e["invalid_at"] is None for e in tl["newest_wins_edges"])
    rev = client.get("/api/timeline/Acme", params={"relation": "REVENUE"}).json()["edges"]
    assert {e["o"]: e["state"] for e in rev}["14 Cr"] == "RETRACTED"

    reg = {r["relation"]: r for r in client.get("/api/registry").json()}
    assert reg["BOARD_MEMBER"]["cardinality"] == "multi" and reg["BOARD_MEMBER"]["origin"] == "seed"
    put = client.put("/api/registry/acquired by", json={"cardinality": "functional"}).json()
    assert put["relation"] == "ACQUIRED_BY" and put["origin"] == "manual"

    s = client.get("/api/summaries/Acme").json()
    assert s["versions"] and not any(v["dirty"] for v in s["versions"])
    client.post("/api/attack", json={"object": "Mallory Shah"})
    s = client.get("/api/summaries/Acme").json()
    assert any(v["dirty"] for v in s["versions"])
    assert client.post("/api/summaries/refresh").json()["refreshed"] >= 1


def test_episodes_offline_and_text_rejected(client):
    r = client.post("/api/episodes", json={"source_id": "news_0", "claims": [
        {"s": "Globex", "p": "ceo of", "o": "Asha", "valid_from": "2024-01-01", "cue": "update"}]}).json()
    assert r["detail"]["claims"] == 1 and r["counts"]["n_claims"] == 1
    tl = client.get("/api/timeline/Globex").json()
    assert tl["edges"][0]["p"] == "CEO_OF"
    bad = client.post("/api/episodes", json={"source_id": "news_0", "text": "Asha became CEO."})
    assert bad.status_code == 400 and "offline" in bad.json()["detail"]


def test_unsupported_question_reports_error(client):
    _, ans = run_questions(client, ["What is the meaning of life?"])
    assert ans[0]["error"] == "unsupported question in offline mode"


def test_synthetic_workspace_has_ground_truth(client):
    r = client.post("/api/workspace/load-synthetic", json={"seed": 7}).json()
    assert r["counts"]["claims"] == 2263
    _, ans = run_questions(client, ["Who is C00's CEO now?", "What was C00's 2023 revenue?"])
    assert all(a["truth"] is not None for a in ans)


def test_eval_results_empty_then_run(client):
    assert client.get("/api/eval/results").json()["available"] is False
    job = client.post("/api/eval/run", json={"experiments": ["f5"], "seeds": [1]}).json()
    t0 = time.time()
    while client.get(f"/api/eval/jobs/{job['id']}").json()["status"] == "running" and time.time() - t0 < 30:
        time.sleep(0.05)
    res = client.get("/api/eval/results").json()
    assert res["available"] and res["experiments"]["f5"]["data"]["full_refreshes"] == 720


def test_suggest_questions_from_stored_facts():
    from app.services.workspace import Workspace

    w = Workspace()
    w.load_demo()
    qs = w.suggest_from_graph(limit=20)
    assert "Who is Acme's CEO now?" in qs and "Who sits on Acme's board?" in qs
    assert "What was Acme's 2024 revenue?" in qs and "Where did Acme's 2023 CEO work before joining?" in qs
    from app.engine.planner import offline_plan
    for q in qs:  # every suggestion must be answerable by the template planner
        offline_plan(q, w.t_now)
