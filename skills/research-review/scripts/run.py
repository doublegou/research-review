"""Invoke installed version without loading plugin source via cwd/PYTHONPATH."""
import os
import subprocess
import sys
from runtime import VERSION, PYTHON

if not PYTHON.exists():
    raise SystemExit("SETUP_REQUIRED: run this plugin's scripts/bootstrap.py")
probe = subprocess.run([str(PYTHON), "-I", "-c", "import importlib.metadata; print(importlib.metadata.version('research-review-agent'))"], capture_output=True, text=True)
if probe.returncode or probe.stdout.strip() != VERSION:
    raise SystemExit("VERSION_MISMATCH: rerun bootstrap.py")
env = dict(os.environ)
env.pop("PYTHONPATH", None)
raise SystemExit(subprocess.call([str(PYTHON), "-I", "-m", "research_review_agent", *sys.argv[1:]], env=env))
