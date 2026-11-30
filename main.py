#!/usr/bin/env python3
"""
Entry point to run LogViewerWidget as a standalone desktop application.

Usage:
    python main.py
    # or
    uv run main.py
"""

import sys
from pathlib import Path

# Ensure 'src' is on sys.path so 'import logslate' works without package installation
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from logslate.__main__ import run_app

if __name__ == "__main__":
    run_app()
