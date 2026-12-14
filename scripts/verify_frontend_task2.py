"""Task 2 isolated browser acceptance; does not use or restore Git history."""

import os
import runpy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.environ["FLOWPAY_TEST_OUTPUT"] = os.environ.get(
    "FLOWPAY_TASK2_OUTPUT", str(root / "implementation/task2/after")
)
os.environ["FLOWPAY_BROWSER_TEST"] = "frontend/tests/task2.cjs"
os.environ["TASK2_PHASE"] = "after"
runpy.run_path(str(root / "scripts/verify_frontend_task1.py"), run_name="__main__")
