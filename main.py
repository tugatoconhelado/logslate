#!/usr/bin/env python3
"""
main.py - Root convenience entry point to run LogViewerWidget as a standalone desktop application.

Usage:
    python main.py
    # or
    uv run main.py
"""

import sys
from pathlib import Path

# Ensure 'src' is on sys.path so 'import logview' works without package installation
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from logview.viewer import _run_standalone_application

if __name__ == "__main__":
    sys.exit(_run_standalone_application())
