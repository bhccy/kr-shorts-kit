"""``python -m kr_shorts_kit`` entry point (same CLI as ``kr-shorts``)."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
