"""Run Task 3 browser checks on isolated local Django/PostgreSQL services."""
import os
import runpy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.environ["FLOWPAY_TEST_OUTPUT"] = os.environ.get(
    "FLOWPAY_TASK3_OUTPUT", str(root / "implementation/task3/results")
)
os.environ["FLOWPAY_BROWSER_TEST"] = "frontend/tests/task3.cjs"
runpy.run_path(str(root / "scripts/verify_frontend_task1.py"), run_name="__main__")
