"""
scripts/run_all.py
Single reproducible entrypoint for the entire Zippto Night Owl pipeline.
Runs Phase 1 -> Phase 2 -> Phase 3/4 -> Export Parquet -> Upgrades -> Bonus -> PDFs -> Verification.
"""

from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
STEPS = [
    "notebooks/run_phase1.py",
    "notebooks/run_phase2.py",
    "notebooks/run_phase3.py",
    "notebooks/run_phase3_fixes_and_phase4.py",
    "notebooks/run_phase4_addons.py",
    "notebooks/export_app_data.py",
    "scripts/upgrade_dq_ue_q.py",
    "scripts/upgrade_exp_and_bonus.py",
    "notebooks/export_pdfs.py",
    "scripts/verify_submission.py",
]


def main() -> None:
    for script in STEPS:
        path = ROOT / script
        print(f"\n>>> Running {script} ...")
        res = subprocess.run([sys.executable, str(path)], cwd=str(ROOT))
        if res.returncode != 0:
            raise SystemExit(f"Step failed: {script} (exit {res.returncode})")
        # Keep waterfall mirror synced right after export
        if script == "notebooks/export_app_data.py":
            shutil.copy2(ROOT / "docs" / "m1_cleaning_waterfall.csv", ROOT / "app" / "data" / "m1_cleaning_waterfall.csv")
    print("\n[ALL DONE] Full pipeline & verification completed cleanly.")


if __name__ == "__main__":
    main()
