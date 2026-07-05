"""Verify required packages before running CLI commands."""
from __future__ import annotations

import sys
from pathlib import Path

REQUIRED = [
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("sklearn", "scikit-learn"),
    ("matplotlib", "matplotlib"),
    ("requests", "requests"),
]


def ensure_deps() -> None:
    missing = []
    for import_name, pip_name in REQUIRED:
        try:
            __import__(import_name)
        except ImportError:
            missing.append(pip_name)

    if not missing:
        return

    root = Path(__file__).parent
    venv = root / ".venv"
    print("Missing Python packages:", ", ".join(missing))
    print()
    if venv.is_dir():
        print("This project includes a virtualenv. Activate it, then install:")
        print(f"  source {venv}/bin/activate")
        print("  pip install -r requirements.txt")
        print()
        print("Or run commands with the venv Python directly:")
        print(f"  {venv}/bin/python3 run.py discover --days 10")
    else:
        print("Install dependencies with:")
        print("  pip install -r requirements.txt")
    sys.exit(1)
