"""kr-shorts-kit — Korean Shorts & Reels video pipeline for Python.

The package is split into small modules that can be used on their own:

* :mod:`kr_shorts_kit.subtitle` — emoji-safe text, Korean word wrapping,
  overlay PNGs (1080x1920 / 1080x1350).
* :mod:`kr_shorts_kit.tts` — ``edge-tts`` Korean narration and ffmpeg
  silence trimming.
* :mod:`kr_shorts_kit.render` — per-clip fade in/out, concat, BGM mixing.
* :mod:`kr_shorts_kit.captions` — SRT / WebVTT export on the same timeline.
* :mod:`kr_shorts_kit.lint` — preflight check for ``script.json``.
* :mod:`kr_shorts_kit.preview` — still-frame previews with Pillow only.
* :mod:`kr_shorts_kit.cli` — the ``kr-shorts`` command line.

Quick start::

    from kr_shorts_kit import wrap_korean_lines, render_overlay

    wrap_korean_lines("12월에 놓치면 손해인 청년 혜택 세 가지입니다", 14)
    render_overlay("12월 청년 혜택 3가지", ratio="4:5").save("overlay.png")

    from kr_shorts_kit import build_cues, write_captions, load_script

    script = load_script("script.json")
    write_captions(build_cues(script.scenes), "script.srt")

    from kr_shorts_kit import lint_script

    report = lint_script("script.json")           # no ffmpeg, no network
    print(report.ok, [issue.code for issue in report.issues])

    from kr_shorts_kit import render_preview

    frame = render_preview(script.scenes[0], ratio=script.ratio)  # PIL image
"""

from __future__ import annotations

__version__ = "0.5.0"

from .captions import (  # noqa: E402
    CaptionScene,
    Cue,
    build_cues,
    resolve_caption_output,
    to_srt,
    to_webvtt,
    write_captions,
)
from .render import BuildResult, RenderScene, build_video, scene_duration  # noqa: E402
from .lint import Issue, LintReport, lint_script  # noqa: E402
from .preview import (  # noqa: E402
    PreviewError,
    fit_image,
    render_preview,
    save_preview,
)
from .script import Scene, Script, ScriptError, find_narration, load_script  # noqa: E402
from .subtitle import (  # noqa: E402
    RATIO_SIZES,
    SUBTITLE_POSITIONS,
    render_overlay,
    save_overlay,
    strip_unsupported_chars,
    wrap_korean_lines,
)
from .tts import synthesize, normalize_sentence_audio  # noqa: E402

__all__ = [
    "__version__",
    "RATIO_SIZES",
    "SUBTITLE_POSITIONS",
    "BuildResult",
    "CaptionScene",
    "Cue",
    "Issue",
    "LintReport",
    "PreviewError",
    "RenderScene",
    "Scene",
    "Script",
    "ScriptError",
    "build_cues",
    "build_video",
    "find_narration",
    "fit_image",
    "lint_script",
    "load_script",
    "normalize_sentence_audio",
    "render_overlay",
    "render_preview",
    "resolve_caption_output",
    "save_overlay",
    "save_preview",
    "scene_duration",
    "strip_unsupported_chars",
    "synthesize",
    "to_srt",
    "to_webvtt",
    "wrap_korean_lines",
    "write_captions",
]
