"""kr-shorts-kit — Korean Shorts & Reels video pipeline for Python.

The package is split into four small modules that can be used on their own:

* :mod:`kr_shorts_kit.subtitle` — emoji-safe text, Korean word wrapping,
  overlay PNGs (1080x1920 / 1080x1350).
* :mod:`kr_shorts_kit.tts` — ``edge-tts`` Korean narration and ffmpeg
  silence trimming.
* :mod:`kr_shorts_kit.render` — per-clip fade in/out, concat, BGM mixing.
* :mod:`kr_shorts_kit.cli` — the ``kr-shorts`` command line.

Quick start::

    from kr_shorts_kit import wrap_korean_lines, render_overlay

    wrap_korean_lines("12월에 놓치면 손해인 청년 혜택 세 가지입니다", 14)
    render_overlay("12월 청년 혜택 3가지", ratio="4:5").save("overlay.png")
"""

from __future__ import annotations

__version__ = "0.1.0"

from .render import BuildResult, RenderScene, build_video  # noqa: E402
from .script import Scene, Script, ScriptError, load_script  # noqa: E402
from .subtitle import (  # noqa: E402
    RATIO_SIZES,
    render_overlay,
    save_overlay,
    strip_unsupported_chars,
    wrap_korean_lines,
)
from .tts import synthesize, normalize_sentence_audio  # noqa: E402

__all__ = [
    "__version__",
    "RATIO_SIZES",
    "BuildResult",
    "RenderScene",
    "Scene",
    "Script",
    "ScriptError",
    "build_video",
    "load_script",
    "normalize_sentence_audio",
    "render_overlay",
    "save_overlay",
    "strip_unsupported_chars",
    "synthesize",
    "wrap_korean_lines",
]
