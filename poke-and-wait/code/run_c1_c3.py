"""Concurrent runner for C1-C3 simulation conditions (c1_01..c3_08)."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional

try:
    from .actors import load_calibration_params, run_c1, run_c2, run_c3
    from .schema import (
        CAL_PARAMS_PATH,
        CONDITION_META,
        EVENTS_PATH,
        NUM_INBOUND_MESSAGES,
        load_events_jsonl,
    )
except ImportError:
    from actors import load_calibration_params, run_c1, run_c2, run_c3
    from schema import (
        CAL_PARAMS_PATH,
        CONDITION_META,
        EVENTS_PATH,
        NUM_INBOUND_MESSAGES,
        load_events_jsonl,
    )


def build_target_runs(conditions: tuple[str, ...] = ("C1", "C2", "C3")) -> list[tuple[str, str]]:
    """Return ordered list of (condition, run_id) pairs for C1-C3."""
    targets: list[tuple[str, str]] = []
    for cond in conditions:
        n_runs = int(CONDITION_META[cond]["target_runs"])
        prefix = cond.lower()
        for idx in range(1, n_runs + 1):
            targets.append((cond, f"{prefix}_{idx:02d}"))
    return targets


def is_full_run(condition: str, events: list[dict[str, Any]]) -> bool:
    """Return True if logged events represent a completed run for condition."""
    if not events:
        return False
    inbound_count = sum(1 for e in events if e.get("event_type") == "inbound")
    action_count = sum(1 for e in events if e.get("event_type") == "action")
    if inbound_count < NUM_INBOUND_MESSAGES or action_count < 1:
        return False
    if condition in {"C1", "C2"}:
        max_t = max(float(e.get("t_s", 0.0)) for e in events)
        if max_t < 120.0:
            return False
    return True


def run_all_c1_c3(
    *,
    events_path: Path = EVENTS_PATH,
    cal_params_path: Path = CAL_PARAMS_PATH,
    max_workers: int = 5,
    time_scale: float = 1.0,
    conditions: tuple[str, ...] = ("C1", "C2", "C3"),
) -> dict[str, Any]:
    """Run all missing C1-C3 runs concurrently with ThreadPoolExecutor."""
    existing_runs = load_events_jsonl(events_path)
    cal_params = load_calibration_params(cal_params_path)
    targets = build_target_runs(conditions)

    pending: list[tuple[str, str]] = []
    skipped: list[str] = []
    for cond, run_id in targets:
        if is_full_run(cond, existing_runs.get(run_id, [])):
            skipped.append(run_id)
        else:
            pending.append((cond, run_id))

    print(
        f"C1-C3 runner: total={len(targets)}, skipped={len(skipped)}, "
        f"pending={len(pending)}, max_workers={max_workers}, time_scale={time_scale}",
        flush=True,
    )
    if skipped:
        print(f"Skipping completed runs: {', '.join(skipped)}", flush=True)

    if not pending:
        return {"skipped": skipped, "completed": [], "failed": []}

    def _run_one(cond: str, run_id: str) -> tuple[str, int, int]:
        if cond == "C1":
            evs = run_c1(run_id, events_path=events_path, time_scale=time_scale)
        elif cond == "C2":
            evs = run_c2(run_id, cal_params=cal_params, events_path=events_path, time_scale=time_scale)
        elif cond == "C3":
            evs = run_c3(run_id, cal_params=cal_params, events_path=events_path, time_scale=time_scale)
        else:
            raise ValueError(f"Unsupported condition: {cond}")
        n_in = sum(1 for e in evs if e.get("event_type") == "inbound")
        n_act = sum(1 for e in evs if e.get("event_type") == "action")
        return run_id, n_in, n_act

    completed: list[str] = []
    failed: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(_run_one, cond, rid): (cond, rid) for cond, rid in pending}
        for fut in as_completed(future_map):
            cond, rid = future_map[fut]
            try:
                done_id, n_in, n_act = fut.result()
                completed.append(done_id)
                print(
                    f"[DONE] {done_id} ({cond}): inbound={n_in}, action={n_act}",
                    flush=True,
                )
            except Exception as exc:
                failed.append((rid, str(exc)))
                print(f"[FAIL] {rid} ({cond}): {exc}", flush=True)

    if failed:
        raise RuntimeError(f"{len(failed)} runs failed: {failed}")

    return {"skipped": skipped, "completed": sorted(completed), "failed": failed}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run C1-C3 simulation batch.")
    parser.add_argument("--events-path", type=Path, default=EVENTS_PATH)
    parser.add_argument("--cal-params-path", type=Path, default=CAL_PARAMS_PATH)
    parser.add_argument("--max-workers", type=int, default=5)
    parser.add_argument("--time-scale", type=float, default=1.0)
    parser.add_argument(
        "--conditions",
        nargs="+",
        choices=["C1", "C2", "C3"],
        default=["C1", "C2", "C3"],
    )
    args = parser.parse_args(argv)

    run_all_c1_c3(
        events_path=args.events_path,
        cal_params_path=args.cal_params_path,
        max_workers=args.max_workers,
        time_scale=args.time_scale,
        conditions=tuple(args.conditions),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
