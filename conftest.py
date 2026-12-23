"""Test-session setup: import ``kr_shorts_kit`` from this checkout's ``src/``.

Without this, a clone that was not installed in editable mode (or a machine
where another copy is installed) would run the tests against the installed
copy instead of the code in this repository.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
