"""Run the evaluation in the background and serve the latest results to the dashboard."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import new_id, spawn
from app.config import get_settings
from app.eval import run_all
from app.eval.experiments import EXPERIMENTS
from app.models.api import EvalRunIn

router = APIRouter(tags=["eval"])


def _dir(request: Request) -> Path:
    return Path(getattr(request.app.state, "results_dir", None) or get_settings().results_dir)


@router.post("/eval/run")
async def run_eval(request: Request, body: EvalRunIn | None = None) -> dict:
    body = body or EvalRunIn()
    exps = body.experiments or list(EXPERIMENTS)
    bad = [e for e in exps if e not in EXPERIMENTS]
    if bad:
        raise HTTPException(422, f"unknown experiments {bad}; choose from {list(EXPERIMENTS)}")
    jobs: dict = request.app.state.eval_jobs
    if any(j["status"] == "running" for j in jobs.values()):
        raise HTTPException(409, "an evaluation is already running")
    job_id = new_id("job")
    job = {"id": job_id, "status": "running", "experiments": exps, "seeds": body.seeds, "log": [], "error": None}
    jobs[job_id] = job
    out = _dir(request)

    async def work() -> None:
        try:
            await asyncio.to_thread(run_all.run, exps, body.seeds, out, job["log"].append)
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001
            job["status"], job["error"] = "error", f"{type(exc).__name__}: {exc}"

    spawn(request, work())
    return job


@router.get("/eval/jobs/{job_id}")
async def job_status(request: Request, job_id: str) -> dict:
    job = request.app.state.eval_jobs.get(job_id)
    if not job:
        raise HTTPException(404, f"unknown job {job_id}")
    return job


@router.get("/eval/results")
async def results(request: Request) -> dict:
    d = _dir(request)
    index_path = d / "index.json"
    if not index_path.exists():
        return {"available": False, "experiments": {}, "index": {}}
    index = json.loads(index_path.read_text(encoding="utf-8"))
    exps = {}
    for name in index:
        p = d / f"{name}.json"
        if p.exists():
            exps[name] = json.loads(p.read_text(encoding="utf-8"))
    return {"available": bool(exps), "index": index, "experiments": exps}
