from __future__ import annotations

import json

import pytest

from app.eval import run_all
from app.eval.metrics import calibration_from_points, mcnemar_exact


def test_mcnemar_exact():
    assert mcnemar_exact([True, False], [True, False])["p"] == 1.0
    r = mcnemar_exact([True] * 10, [False] * 10)
    assert r["a_only"] == 10 and r["p"] == pytest.approx(2 / 2**10)
    r = mcnemar_exact([True, True, False], [False, True, True])  # 1 vs 1 discordant
    assert r["p"] == 1.0


def test_calibration_ece_and_brier():
    cal = calibration_from_points([(0.1, 0), (0.9, 1), (0.9, 0)])
    assert cal["n"] == 3
    assert cal["brier"] == pytest.approx((0.01 + 0.01 + 0.81) / 3)
    assert cal["ece"] == pytest.approx(1 / 3 * 0.1 + 2 / 3 * abs(0.5 - 0.9))


def test_run_all_writes_stamped_json(tmp_path):
    run_all.run(["f5"], [1], tmp_path, log=lambda *_: None)
    data = json.loads((tmp_path / "f5.json").read_text())
    assert data["meta"]["experiment"] == "f5" and data["meta"]["timestamp"]
    assert data["data"]["full_refreshes"] == 720
    assert "f5" in json.loads((tmp_path / "index.json").read_text())
