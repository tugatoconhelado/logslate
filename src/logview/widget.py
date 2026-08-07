"""
widget.py - Compatibility module re-exporting LogViewerWidget and standalone demo runner.

If executed directly (`python src/logview/widget.py` or `python -m logview.widget`),
it wraps LogViewerWidget inside a QMainWindow and loads mock logging simulation data
to act as a standalone application.
"""

from __future__ import annotations

import sys

try:
    from .viewer import LogViewerWidget, _run_standalone_application
except ImportError:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from logview.viewer import LogViewerWidget, _run_standalone_application

__all__ = ["LogViewerWidget"]

if __name__ == "__main__":
    sys.exit(_run_standalone_application())
