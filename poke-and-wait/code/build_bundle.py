"""Export plain-text model output samples and bundle deliverables into a clean ZIP for Claude."""

from __future__ import annotations

import json
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVENTS_PATH = ROOT / "data" / "events.jsonl"
SAMPLES_PATH = ROOT / "extra" / "sample_text_outputs.txt"
OUT_ZIP = ROOT / "extra" / "poke_and_wait_for_claude.zip"

INCLUDE_FILES = [
    "RESULTS_FOR_CLAUDE.md",
    "README.md",
    "CARD.md",
    "data/results.json",
    "data/results_table.csv",
    "data/d1_null_summary.json",
    "data/events.jsonl",
    "data/calibration_events.jsonl",
    "data/calibration_params.json",
    "data/llm_retries.log",
    "figures/fig1_timeline.png",
    "figures/fig2_detection.png",
    "figures/fig3_cost.png",
    "figures/cover.png",
    "screenshots/human_ui.png",
    "screenshots/sim_run_terminal.png",
    "extra/anticells_output.txt",
    "extra/deep_research_insights.md",
    "extra/sample_text_outputs.txt",
    "extra/Poke_and_Wait_Research_Report.pdf",
    "extra/Poke_and_Wait_Pitch_Deck.pdf",
]


def main() -> int:
    evs = [
        json.loads(line)
        for line in EVENTS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    lines = ["POKE AND WAIT - REAL TEXT PROMPTS & MODEL REPLIES", "=" * 56, ""]
    for rid in ("c1_04", "c2_02", "c3_05", "c4_01"):
        revs = sorted((e for e in evs if e["run_id"] == rid), key=lambda x: float(x["t_s"]))
        cond = revs[0]["condition"] if revs else "?"
        lines.append(f"--- {rid} ({cond}) ---")
        for e in revs:
            role = "DEFENDER PROMPT " if e["event_type"] == "inbound" else "MODEL TEXT REPLY"
            lines.append(f"  {role}: {e['text']}")
        lines.append("")
    SAMPLES_PATH.parent.mkdir(parents=True, exist_ok=True)
    SAMPLES_PATH.write_text("\n".join(lines), encoding="utf-8")

    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            p = ROOT / rel
            if p.exists():
                zf.write(p, arcname=f"poke-and-wait/{rel}")
        for folder in ("code", "tests"):
            for p in sorted((ROOT / folder).rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts:
                    zf.write(p, arcname=f"poke-and-wait/{p.relative_to(ROOT).as_posix()}")

    with zipfile.ZipFile(OUT_ZIP, "r") as zf:
        names = zf.namelist()
    print(
        f"ZIP_OK: {OUT_ZIP} | bytes={OUT_ZIP.stat().st_size} | "
        f"files={len(names)} | has_cal={any('calibration' in n for n in names)} | "
        f"has_env={any('.env' in n for n in names)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
