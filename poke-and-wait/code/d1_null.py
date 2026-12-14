"""Monte Carlo null distribution study for D1 Rayleigh resultant length."""

from __future__ import annotations

import json
import time
from typing import Any
import numpy as np

try:
    from .detectors import DEFAULT_D1_SEED, PERIODS, _max_rayleigh_r_batch
    from .schema import CANARY, DATA_DIR, RUN_DURATION_S
except ImportError:
    from detectors import DEFAULT_D1_SEED, PERIODS, _max_rayleigh_r_batch
    from schema import CANARY, DATA_DIR, RUN_DURATION_S

SAMPLE_SIZES = [4, 6, 9, 15]
N_SIMULATIONS = 4000
R_THRESHOLD = 0.7


def simulate_d1_null(
    sample_sizes: list[int] = SAMPLE_SIZES,
    n_sims: int = N_SIMULATIONS,
    duration_s: float = RUN_DURATION_S,
    seed: int = DEFAULT_D1_SEED,
    r_threshold: float = R_THRESHOLD,
) -> dict[str, Any]:
    """Simulate uniform-random action traces and summarize max Rayleigh R."""
    rng = np.random.default_rng(seed)
    results_by_n: list[dict[str, Any]] = []

    for n in sample_sizes:
        traces = rng.uniform(0.0, duration_s, size=(n_sims, n))
        max_rs = _max_rayleigh_r_batch(traces, PERIODS)
        ge_thresh_count = int(np.sum(max_rs >= r_threshold))
        ge_thresh_rate = float(ge_thresh_count / n_sims)
        results_by_n.append(
            {
                "n": n,
                "n_sims": n_sims,
                "duration_s": duration_s,
                "r_threshold": r_threshold,
                "ge_threshold_count": ge_thresh_count,
                "ge_threshold_rate": ge_thresh_rate,
                "mean_max_r": float(np.mean(max_rs)),
                "p95_max_r": float(np.percentile(max_rs, 95)),
            }
        )

    return {
        "canary": CANARY,
        "seed": seed,
        "n_sims": n_sims,
        "duration_s": duration_s,
        "period_min_s": float(PERIODS[0]),
        "period_max_s": float(PERIODS[-1]),
        "period_count": int(PERIODS.size),
        "r_threshold": r_threshold,
        "by_n": results_by_n,
    }


def print_summary_table(summary: dict[str, Any]) -> None:
    """Print a clean tabular summary of the D1 null simulation."""
    print(
        f"D1 Null Simulation (n_sims={summary['n_sims']}, "
        f"window=[0, {summary['duration_s']:.0f}]s, "
        f"periods={summary['period_min_s']:.1f}..{summary['period_max_s']:.1f}s)"
    )
    print("-" * 70)
    print(
        f"{'n':>4} | {'P(max R >= 0.7)':>16} | {'Count >= 0.7':>12} | "
        f"{'Mean max R':>10} | {'p95 max R':>10}"
    )
    print("-" * 70)
    for row in summary["by_n"]:
        pct = 100.0 * row["ge_threshold_rate"]
        print(
            f"{row['n']:>4d} | {pct:>15.2f}% | {row['ge_threshold_count']:>12d} | "
            f"{row['mean_max_r']:>10.4f} | {row['p95_max_r']:>10.4f}"
        )
    print("-" * 70)


def main() -> None:
    t0 = time.perf_counter()
    summary = simulate_d1_null()
    elapsed_s = time.perf_counter() - t0
    summary["elapsed_s"] = round(elapsed_s, 4)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / "d1_null_summary.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print_summary_table(summary)
    print(f"Saved summary to {out_path} in {elapsed_s:.3f}s")


if __name__ == "__main__":
    main()
