"""Final presentation acceptance using fresh isolated services, never hardware."""
import os
import runpy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.environ["FLOWPAY_TEST_OUTPUT"] = str(root / "implementation/final/targeted")
os.environ["FLOWPAY_BROWSER_TEST"] = "frontend/tests/final.cjs"
os.environ["FLOWPAY_INVESTIGATE_SIMULATOR"] = "1"
runpy.run_path(str(root / "scripts/verify_frontend_task1.py"), run_name="__main__")
