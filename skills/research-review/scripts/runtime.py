"""Shared version-matched environment location, never inside research data."""
from pathlib import Path
import os
import tomllib

ROOT = Path(__file__).resolve().parents[3]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
ENV = Path.home() / ".local" / "share" / "research-review" / "runtimes" / VERSION
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
