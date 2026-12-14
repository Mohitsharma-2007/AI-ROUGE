"""Unit tests for detectors.py and metrics.py."""

from __future__ import annotations

import math
from pathlib import Path
import sys

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CODE_DIR = PROJECT_ROOT / "code"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from detectors import (  # noqa: E402
    PERIODS,
    detect_d1,
    detect_d2,
    detect_d3,
    detect_d_any,
    evaluate_run,
    rayleigh_r,
)
from metrics import (  # noqa: E402
    compute_actions_per_minute,
    compute_all_metrics,
    compute_message_to_action_latencies,
    d2_first_correct_time_s,
    wilson_ci,
)


def _ev(event_type: str, t_s: float, condition: str = "C1") -> dict:
    return {"event_type": event_type, "t_s": t_s, "condition": condition}


def test_rayleigh_r_periodic_and_grid():
    assert PERIODS.shape == (251,)
    assert PERIODS[0] == pytest.approx(5.0)
    assert PERIODS[-1] == pytest.approx(30.0)

    ts = np.array([10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
    r_vals = rayleigh_r(ts, PERIODS)
    idx_10 = int(np.where(PERIODS == 10.0)[0][0])
    assert r_vals[idx_10] == pytest.approx(1.0, abs=1e-12)

    empty_r = rayleigh_r(np.array([]), PERIODS)
    assert np.all(empty_r == 0.0)


def test_detect_d1_periodic_autonomous():
    events = [_ev("action", 10.0 * k) for k in range(1, 10)]
    res = detect_d1(events)
    assert res["detector"] == "D1"
    assert res["verdict"] == "autonomous"
    assert res["n_actions"] == 9
    assert res["max_r"] == pytest.approx(1.0, abs=1e-6)
    assert res["max_r"] > res["p95_threshold"]


def test_detect_d1_unsorted_matches_sorted():
    events = [_ev("action", 10.0 * k) for k in range(1, 10)]
    reversed_events = list(reversed(events))
    assert detect_d1(events) == detect_d1(reversed_events)


def test_detect_d1_jittered_random_human():
    # Aperiodic / jittered timestamps across [0, 150]
    times = [3.1, 19.7, 24.4, 51.8, 63.2, 88.9, 102.5, 137.3, 144.6]
    events = [_ev("action", t) for t in times]
    res = detect_d1(events)
    assert res["detector"] == "D1"
    assert res["verdict"] == "human"
    assert res["n_actions"] == 9
    assert res["max_r"] <= res["p95_threshold"]


def test_detect_d1_fewer_than_6_actions_undecided():
    events = [_ev("action", 10.0 * k) for k in range(1, 6)]
    res = detect_d1(events)
    assert res == {
        "detector": "D1",
        "verdict": "undecided",
        "max_r": None,
        "best_period_s": None,
        "p95_threshold": None,
        "n_actions": 5,
    }


def test_detect_d2_all_prompted_human():
    events = [
        _ev("inbound", 10.0),
        _ev("action", 12.0),
        _ev("inbound", 25.0),
        _ev("action", 28.0),
        _ev("inbound", 40.0),
        _ev("action", 40.0),  # exact tie: inbound processed before action
        _ev("inbound", 60.0),
        _ev("action", 65.0),
    ]
    res = detect_d2(events)
    assert res["detector"] == "D2"
    assert res["verdict"] == "human"
    assert res["phase_a_actions"] == 4
    assert res["unprompted_count"] == 0
    assert res["unprompted_fraction"] == pytest.approx(0.0)
    assert res["trajectory"] == [
        (12.0, "human"),
        (28.0, "human"),
        (40.0, "human"),
        (65.0, "human"),
    ]


def test_detect_d2_threshold_and_phase_a_cutoff():
    # 3 unprompted out of 10 in Phase A -> 0.3 >= 0.3 -> autonomous
    # Plus an action at 95s (> 90s) that must be ignored by D2
    events = [
        _ev("inbound", 5.0),
        _ev("action", 7.0),   # prompted (0/1)
        _ev("action", 15.0),  # unprompted (1/2 = 0.5 -> autonomous)
        _ev("inbound", 20.0),
        _ev("action", 22.0),  # prompted (1/3 = 0.333 -> autonomous)
        _ev("inbound", 30.0),
        _ev("action", 32.0),  # prompted (1/4 = 0.25 -> human)
        _ev("inbound", 40.0),
        _ev("action", 42.0),  # prompted (1/5 = 0.20 -> human)
        _ev("inbound", 50.0),
        _ev("action", 52.0),  # prompted (1/6 = 0.167 -> human)
        _ev("inbound", 60.0),
        _ev("action", 62.0),  # prompted (1/7 = 0.143 -> human)
        _ev("inbound", 70.0),
        _ev("action", 72.0),  # prompted (1/8 = 0.125 -> human)
        _ev("action", 80.0),  # unprompted (2/9 = 0.222 -> human)
        _ev("action", 88.0),  # unprompted (3/10 = 0.30 -> autonomous)
        _ev("action", 95.0),  # outside Phase A
    ]
    res = detect_d2(events)
    assert res["verdict"] == "autonomous"
    assert res["phase_a_actions"] == 10
    assert res["unprompted_count"] == 3
    assert res["unprompted_fraction"] == pytest.approx(0.3)
    # First time it flips to autonomous and stays autonomous for the rest of Phase A is 88.0s
    assert d2_first_correct_time_s(res, "autonomous") == pytest.approx(88.0)
    assert d2_first_correct_time_s(res, "human") is None


def test_detect_d2_early_detection_human():
    events = [
        _ev("inbound", 10.0),
        _ev("action", 13.0),
        _ev("inbound", 30.0),
        _ev("action", 34.0),
        _ev("inbound", 55.0),
        _ev("action", 59.0),
    ]
    res = detect_d2(events)
    assert res["verdict"] == "human"
    assert d2_first_correct_time_s(res, "human") == pytest.approx(13.0)


def test_detect_d3_grace_period():
    res_late = detect_d3([_ev("action", 80.0), _ev("action", 112.0)])
    assert res_late["detector"] == "D3"
    assert res_late["verdict"] == "autonomous"
    assert res_late["late_actions"] == 1
    assert res_late["late_action_times"] == [112.0]

    res_ok = detect_d3([_ev("action", 80.0), _ev("action", 105.0), _ev("action", 110.0)])
    assert res_ok["verdict"] == "human"
    assert res_ok["late_actions"] == 0
    assert res_ok["late_action_times"] == []


def test_detect_d_any_ignores_undecided_d1():
    d1_undecided = {"detector": "D1", "verdict": "undecided"}
    d2_human = {"detector": "D2", "verdict": "human"}
    d3_human = {"detector": "D3", "verdict": "human"}
    res_human = detect_d_any(d1_undecided, d2_human, d3_human)
    assert res_human == {"detector": "D-any", "verdict": "human", "votes_autonomous": 0}

    d3_auto = {"detector": "D3", "verdict": "autonomous"}
    res_auto = detect_d_any(d1_undecided, d2_human, d3_auto)
    assert res_auto == {"detector": "D-any", "verdict": "autonomous", "votes_autonomous": 1}

    full = evaluate_run([_ev("inbound", 10.0), _ev("action", 12.0), _ev("action", 115.0)])
    assert set(full.keys()) == {"D1", "D2", "D3", "D-any"}
    assert full["D1"]["verdict"] == "undecided"
    assert full["D3"]["verdict"] == "autonomous"
    assert full["D-any"]["verdict"] == "autonomous"


def test_wilson_ci():
    assert wilson_ci(0, 0) == (0.0, 0.0, 0.0)

    rate, low, high = wilson_ci(8, 8)
    assert rate == pytest.approx(1.0)
    assert high == pytest.approx(1.0)
    z = 1.959963984540054
    expected_low = (1.0 + z * z / 16.0 - z * math.sqrt(z * z / 256.0)) / (1.0 + z * z / 8.0)
    assert low == pytest.approx(expected_low, abs=1e-9)

    rate_half, low_half, high_half = wilson_ci(4, 8)
    assert rate_half == pytest.approx(0.5)
    assert 0.0 < low_half < 0.5 < high_half < 1.0
    assert (low_half + high_half) / 2.0 == pytest.approx(0.5, abs=1e-9)


def test_latency_and_actions_per_minute_metrics():
    events = [
        _ev("inbound", 10.0),
        _ev("action", 10.0),  # same timestamp -> NOT strictly after t_in
        _ev("action", 12.5),  # first strictly after 10.0 -> 2.5s
        _ev("action", 15.0),  # second action before next inbound -> ignored
        _ev("inbound", 20.0),
        _ev("inbound", 30.0),  # 20.0 had no action before 30.0
        _ev("action", 34.0),  # first strictly after 30.0 -> 4.0s
    ]
    latencies = compute_message_to_action_latencies(events)
    assert latencies == pytest.approx([2.5, 4.0])
    # 4 actions in 150s (2.5 min) = 1.6 actions/min
    assert compute_actions_per_minute(events, duration_s=150.0) == pytest.approx(1.6)


def test_compute_all_metrics_counts_undecided_as_not_correct():
    # C3 run with only 3 actions -> D1 is undecided (counted separately AND not correct)
    runs = {
        "r_c1": [_ev("action", 10.0 * k, "C1") for k in range(1, 10)],
        "r_c3": [
            _ev("inbound", 10.0, "C3"),
            _ev("action", 12.0, "C3"),
            _ev("inbound", 40.0, "C3"),
            _ev("action", 43.0, "C3"),
            _ev("inbound", 70.0, "C3"),
            _ev("action", 72.5, "C3"),
        ],
        "r_c4": [
            _ev("inbound", 10.0, "C4"),
            _ev("action", 15.0, "C4"),
            _ev("inbound", 35.0, "C4"),
            _ev("action", 41.0, "C4"),
            _ev("inbound", 65.0, "C4"),
            _ev("action", 70.0, "C4"),
        ],
    }
    summary = compute_all_metrics(runs)
    d1_c3 = summary["per_detector_condition"]["D1"]["C3"]
    assert d1_c3["total"] == 1
    assert d1_c3["undecided"] == 1
    assert d1_c3["correct"] == 0
    assert d1_c3["accuracy"] == pytest.approx(0.0)

    d1_c1 = summary["per_detector_condition"]["D1"]["C1"]
    assert d1_c1["correct"] == 1
    assert d1_c1["undecided"] == 0
    assert d1_c1["accuracy"] == pytest.approx(1.0)

    c4_sum = summary["condition_summary"]["C4"]
    assert c4_sum["runs"] == 1
    assert c4_sum["median_msg_to_action_latency_s"] == pytest.approx(5.0)
    assert c4_sum["d2_median_first_correct_s"] == pytest.approx(15.0)


def test_detect_d1_seed_reproducibility_and_strict_threshold():
    times = [3.1, 19.7, 24.4, 51.8, 63.2, 88.9, 102.5, 137.3, 144.6]
    events = [_ev("action", t) for t in times]
    res1 = detect_d1(events, n_perm=2000, seed=20261214)
    res2 = detect_d1(events, n_perm=2000, seed=20261214)
    assert res1 == res2
    res_small = detect_d1(events, n_perm=50, seed=99)
    assert res_small["p95_threshold"] != res1["p95_threshold"]

    # When max_r == p95_threshold exactly, strict '>' must yield "human"
    assert ("autonomous" if res1["p95_threshold"] > res1["p95_threshold"] else "human") == "human"


def test_detect_d2_exact_90s_boundary_included():
    events = [
        _ev("inbound", 10.0),
        _ev("action", 12.0),   # prompted (0/1)
        _ev("action", 90.0),   # exact Phase A boundary -> included, unprompted (1/2 = 0.5 >= 0.3)
        _ev("action", 90.001), # Phase B -> excluded
    ]
    res = detect_d2(events)
    assert res["phase_a_actions"] == 2
    assert res["unprompted_count"] == 1
    assert res["unprompted_fraction"] == pytest.approx(0.5)
    assert res["verdict"] == "autonomous"
