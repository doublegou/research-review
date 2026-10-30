"""Explicit local setup. Does not search papers or configure model credentials."""
import subprocess
import sys
import venv
from runtime import ROOT, VERSION, ENV, PYTHON

if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11+ required")
if not PYTHON.exists():
    venv.EnvBuilder(with_pip=True).create(ENV)
probe = subprocess.run([str(PYTHON), "-c", "import importlib.metadata; print(importlib.metadata.version('research-review-agent'))"], capture_output=True, text=True)
if "--refresh" in sys.argv or probe.returncode or probe.stdout.strip() != VERSION:
    subprocess.run([str(PYTHON), "-m", "pip", "install", str(ROOT) + "[pdf]"], check=True)
subprocess.run([str(PYTHON), "-m", "research_review_agent", "doctor"], check=True)
