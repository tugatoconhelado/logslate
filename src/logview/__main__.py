"""
__main__.py - Entry point for executing the logview package as a standalone application.

Usage:
    python -m logview
"""

from __future__ import annotations

import sys

try:
    from .viewer import _run_standalone_application
except ImportError:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from logview.viewer import _run_standalone_application

if __name__ == "__main__":
    sys.exit(_run_standalone_application())
