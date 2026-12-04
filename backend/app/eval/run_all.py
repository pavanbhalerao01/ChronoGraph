"""CLI: ``python -m app.eval.run_all --seeds 1 2 3 4 5 [--experiments main ablation ...]``.

Writes ``results/<experiment>.json`` (each stamped with timestamp, git commit and parameters) and
``results/index.json`` listing what was produced. Only numbers computed by this run are written.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from app.config import REPO_ROOT, get_settings
from app.eval.experiments import EXPERIMENTS


def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                             text=True, timeout=10)
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001 - git missing is not fatal
        return None


def _clean(x):
    """JSON-safe: NaN -> None, sets -> sorted lists, int keys -> str."""
    if isinstance(x, float) and math.isnan(x):
        return None
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted(_clean(v) for v in x)
    return x


def run(experiments: list[str], seeds: list[int], out_dir: str | Path, log=print) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    commit = git_commit()
    written = {}
    for name in experiments:
        t0 = time.perf_counter()
        log(f"[run_all] {name} ...")
        data = EXPERIMENTS[name](seeds)
        meta = {"experiment": name, "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
                "git_commit": commit, "seeds": seeds, "seconds": round(time.perf_counter() - t0, 2)}
        (out / f"{name}.json").write_text(json.dumps(_clean({"meta": meta, "data": data}), indent=1),
                                          encoding="utf-8")
        written[name] = meta
        log(f"[run_all] {name} done in {meta['seconds']} s")
    index_path = out / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    index.update(written)
    index_path.write_text(json.dumps(index, indent=1), encoding="utf-8")
    return written


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run ChronoGraph evaluation experiments")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    ap.add_argument("--experiments", nargs="+", default=list(EXPERIMENTS), choices=list(EXPERIMENTS))
    ap.add_argument("--out", default=get_settings().results_dir)
    a = ap.parse_args(argv)
    run(a.experiments, a.seeds, a.out)


if __name__ == "__main__":
    main()
