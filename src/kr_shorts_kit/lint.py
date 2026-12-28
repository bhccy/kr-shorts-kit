"""Preflight checks for ``script.json`` — the problems a render hides.

``kr-shorts build`` stops on a broken script, but several mistakes stay quiet
until the video is finished:

* emoji and rare symbols are dropped from a subtitle without telling anyone,
  so the burned caption (and the exported SRT) reads differently from the
  script the creator wrote;
* a duplicate scene ``id`` makes ``--audio-dir`` hand two scenes the same
  narration file, so one scene plays another's voice;
* a ``duration`` shorter than the renderer's minimum is silently clamped, so
  the scene is longer on screen than the script says;
* an explicit ``duration`` shorter than the narration cuts the sentence off
  mid-word (``--audio-dir`` tells lint how long the voice really is);
* a narration file that exists but cannot be opened stops the build later
  (``unreadable-narration``);
* a misspelled key such as ``durtion`` is silently ignored by the loader, so
  the scene falls back to the 3 s default (``unknown-key``);
* text that wraps to four lines on a 9:16 canvas covers the image;
* a missing ``overlay``/``bgm`` file only surfaces when ffmpeg gets there.

:func:`lint_script` reads the same file ``build`` reads and reports all of it
without calling edge-tts, writing any file or rendering anything. ffmpeg only
runs to measure narration files that ``audio_dir`` already points at, because
that is how ``build`` gets the same lengths.

Example::

    from kr_shorts_kit import lint_script

    report = lint_script("script.json")
    print(report.ok, len(report.errors), len(report.warnings))
    for issue in report.issues:
        print(issue.format())
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Optional

from .captions import build_cues
from .render import MIN_SCENE_DURATION, RenderError, probe_duration, scene_duration
from .script import (
    SCENE_KEYS,
    TOP_LEVEL_KEYS,
    Script,
    ScriptError,
    find_narration,
    load_script,
)
from .subtitle import find_unsupported_chars, wrap_korean_lines

__all__ = [
    "DEFAULT_CAPTION_WIDTH",
    "DEFAULT_MAX_CAPTION_LINES",
    "Issue",
    "LintReport",
    "lint_script",
]

#: Caption line width (Hangul characters; a space counts as 0.32) at which a
#: cue is still comfortable to read on a phone. Beyond this a caption needs
#: wrapping, which is what ``kr-shorts subtitles --wrap`` does.
DEFAULT_CAPTION_WIDTH = 20

#: How many wrapped lines a shorts subtitle may take before it starts to cover
#: the image. Three lines on 9:16 is already a lot at a readable font size.
DEFAULT_MAX_CAPTION_LINES = 2

#: Levels an :class:`Issue` can carry.
LEVELS = ("error", "warning")


@dataclass(frozen=True)
class Issue:
    """One finding: an ``error`` fails a build, a ``warning`` is a judgement call."""

    level: str
    code: str
    message: str
    scene: Optional[int] = None
    scene_id: str = ""

    def __post_init__(self) -> None:
        if self.level not in LEVELS:
            raise ValueError(f"issue level must be one of {', '.join(LEVELS)}, not {self.level!r}")

    def format(self) -> str:
        """One log line: ``scene 02 (02): <message> [code]``."""
        where = ""
        if self.scene is not None:
            where = f"scene {self.scene}"
            if self.scene_id:
                where += f" ({self.scene_id})"
            where += ": "
        return f"[{self.level}] {where}{self.message} [{self.code}]"

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "code": self.code,
            "message": self.message,
            "scene": self.scene,
            "scene_id": self.scene_id,
        }


@dataclass
class LintReport:
    """What :func:`lint_script` found, plus the numbers a plan would show."""

    path: Path
    title: str = ""
    ratio: str = ""
    scene_count: int = 0
    cue_count: int = 0
    estimated_duration: float = 0.0
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        """True when nothing in this script would fail a build."""
        return not self.errors

    def as_dict(self) -> dict:
        return {
            "path": str(self.path),
            "title": self.title,
            "ratio": self.ratio,
            "scene_count": self.scene_count,
            "cue_count": self.cue_count,
            "estimated_duration": self.estimated_duration,
            "ok": self.ok,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "issues": [issue.as_dict() for issue in self.issues],
        }


def _raw_data(path: Path) -> dict:
    """The JSON object the script came from, before the loader cleaned it.

    :func:`~kr_shorts_kit.script.load_script` trims ids and texts on the way
    in; the lint needs the raw object to name dropped characters and to report
    keys the loader silently ignored (for example a ``durtion`` typo).
    """
    try:
        # utf-8-sig: a BOM saved by Windows Notepad must not hide the scenes.
        data: Any = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):  # pragma: no cover - load_script ran first
        return {}
    return data if isinstance(data, dict) else {}


def _unknown_key_message(kind: str, key: str, allowed: tuple[str, ...]) -> str:
    matches = get_close_matches(key, allowed, n=1, cutoff=0.6)
    hint = f" (did you mean '{matches[0]}'?)" if matches else ""
    return f"unknown {kind} '{key}'{hint}; it is ignored"


def _unique(chars: list[str]) -> list[str]:
    seen: list[str] = []
    for ch in chars:
        if ch not in seen:
            seen.append(ch)
    return seen


def _quote(text: str, limit: int = 60) -> str:
    flat = " ".join(text.split())
    if len(flat) > limit:
        flat = flat[: limit - 1] + "…"
    return f'"{flat}"'


def _audio_seconds(audio: Path) -> Optional[float]:
    """Real length of a narration file, or ``None`` when ffmpeg cannot read it."""
    try:
        return probe_duration(audio)
    except RenderError:
        return None


def _scene_seconds(
    scene, audio_seconds: Optional[float], *, tail_pad: float
) -> float:
    """Length of one scene on the build timeline.

    With ``--audio-dir`` the narration exists, so its real length is read the
    way ``build`` reads it (an ffmpeg probe). Without it the narration has not
    been synthesised yet and a scene without ``duration`` counts as the 3 s
    default, exactly as ``build --dry-run`` reports it.
    """
    if audio_seconds is None:
        return scene_duration(scene, tail_pad=tail_pad)
    if scene.duration is not None:
        return max(MIN_SCENE_DURATION, round(float(scene.duration), 3))
    return max(MIN_SCENE_DURATION, round(audio_seconds + tail_pad, 3))


def _check_characters(index: int, scene_id: str, raw: dict, cleaned: str) -> list[Issue]:
    dropped: list[str] = []
    fields: list[str] = []
    for name in ("text", "narration", "badge"):
        value = raw.get(name)
        if not isinstance(value, str):
            continue
        found = find_unsupported_chars(value)
        if found:
            fields.append(name)
            dropped.extend(found)
    if not dropped:
        return []
    chars = _unique(dropped)
    shown = " ".join(chars[:6]) + (" …" if len(chars) > 6 else "")
    noun = "character" if len(chars) == 1 else "characters"
    message = (
        f"{'/'.join(fields)} loses {len(chars)} {noun} a Korean font may not draw ({shown})"
    )
    if "text" in fields and cleaned:
        message += f"; the subtitle will read {_quote(cleaned)}"
    return [Issue("warning", "unsupported-chars", message, scene=index, scene_id=scene_id)]


def lint_script(
    path: str | Path,
    *,
    check_files: bool = True,
    audio_dir: Optional[str | Path] = None,
    caption_width: float = DEFAULT_CAPTION_WIDTH,
    max_caption_lines: int = DEFAULT_MAX_CAPTION_LINES,
) -> LintReport:
    """Check one ``script.json`` and return every issue found.

    Parameters
    ----------
    path:
        The script to check. Structural errors (bad JSON, no scenes, a bad
        ratio) raise :class:`~kr_shorts_kit.script.ScriptError`, exactly as
        ``build`` reports them; everything the build would let through is
        returned as an :class:`Issue`.
    check_files:
        Check that ``image``, ``overlay`` and ``bgm`` files exist. ``False``
        lints a script before its media is rendered. ``audio_dir`` is checked
        either way, because passing it is an explicit request.
    audio_dir:
        Folder the narration is taken from with ``--audio-dir``; every scene
        then needs ``<id>.mp3/.wav/.m4a`` there.
    caption_width, max_caption_lines:
        A subtitle whose text wraps to more than ``max_caption_lines`` lines
        at ``caption_width`` Hangul characters per line is reported as too
        long for the canvas.

    Returns
    -------
    LintReport
        With ``issues`` (errors and warnings), ``cue_count`` and
        ``estimated_duration`` on the same timeline ``build`` would use.
    """
    if caption_width <= 0:
        raise ValueError("caption_width must be positive")
    if max_caption_lines < 1:
        raise ValueError("max_caption_lines must be at least 1")

    path = Path(path)
    script: Script = load_script(path)  # ScriptError propagates: nothing to lint
    raw_data = _raw_data(path)
    raw_scene_list = raw_data.get("scenes")
    raw_scenes = (
        [scene if isinstance(scene, dict) else {} for scene in raw_scene_list]
        if isinstance(raw_scene_list, list)
        else []
    )

    report = LintReport(
        path=script.path,
        title=script.title,
        ratio=script.ratio,
        scene_count=len(script.scenes),
    )
    issues = report.issues

    for key in raw_data:
        if key not in TOP_LEVEL_KEYS:
            issues.append(
                Issue(
                    "warning",
                    "unknown-key",
                    _unknown_key_message("top-level key", key, TOP_LEVEL_KEYS),
                )
            )

    seen_ids: dict[str, int] = {}
    audio_root = Path(audio_dir) if audio_dir is not None else None
    probed: dict[Path, Optional[float]] = {}
    total = 0.0
    #: How far narration may run past an explicit duration before it is cut.
    truncation_tolerance = 0.05

    for index, scene in enumerate(script.scenes, start=1):
        raw = raw_scenes[index - 1] if index - 1 < len(raw_scenes) else {}
        for key in raw:
            if key not in SCENE_KEYS:
                issues.append(
                    Issue(
                        "warning",
                        "unknown-key",
                        _unknown_key_message("key", key, SCENE_KEYS),
                        scene=index,
                        scene_id=scene.id,
                    )
                )
        audio = find_narration(scene.id, audio_root) if audio_root is not None else None
        audio_length: Optional[float] = None
        if audio is not None:
            if audio not in probed:
                probed[audio] = _audio_seconds(audio)
            audio_length = probed[audio]
        total += _scene_seconds(scene, audio_length, tail_pad=script.tail_pad)

        if audio is not None and audio_length is None:
            issues.append(
                Issue(
                    "error",
                    "unreadable-narration",
                    f"could not read narration audio: {audio} (ffmpeg cannot open it; "
                    "the build will fail on this file, so replace or re-export it)",
                    scene=index,
                    scene_id=scene.id,
                )
            )

        if scene.id in seen_ids:
            issues.append(
                Issue(
                    "error",
                    "duplicate-id",
                    f"id {scene.id!r} is already used by scene {seen_ids[scene.id]}; "
                    "a scene id names its narration file, so --audio-dir would give "
                    "both scenes the same voice",
                    scene=index,
                    scene_id=scene.id,
                )
            )
        else:
            seen_ids[scene.id] = index

        issues.extend(_check_characters(index, scene.id, raw, scene.text))

        if scene.duration is not None and scene.duration < MIN_SCENE_DURATION:
            issues.append(
                Issue(
                    "warning",
                    "clamped-duration",
                    f"duration {scene.duration:g}s is below the {MIN_SCENE_DURATION:g}s "
                    f"minimum; it will render as {MIN_SCENE_DURATION:g}s",
                    scene=index,
                    scene_id=scene.id,
                )
            )

        if audio_length is not None and scene.duration is not None:
            # The renderer clamps a duration below MIN_SCENE_DURATION up to the
            # minimum, so narration that fits the clamped clip is not cut. A
            # duration of 0.3s used to warn "0.2s cut off" for a 0.5s voice
            # even though the clip renders at 0.6s.
            effective_duration = max(MIN_SCENE_DURATION, scene.duration)
            if audio_length > effective_duration + truncation_tolerance:
                # pad_audio() trims narration to the scene duration, so an
                # explicit duration shorter than the voice cuts the sentence
                # off mid-word.
                cut = audio_length - effective_duration
                issues.append(
                    Issue(
                        "warning",
                        "narration-truncated",
                        f"narration is {audio_length:.2f}s but duration is {scene.duration:g}s; "
                        f"the last {cut:.2f}s of speech is cut off (set duration to at least "
                        f"{audio_length:.2f}s or shorten the narration)",
                        scene=index,
                        scene_id=scene.id,
                    )
                )

        if scene.subtitle and scene.text:
            lines = len(wrap_korean_lines(scene.text, caption_width).split("\n"))
            if lines > max_caption_lines:
                issues.append(
                    Issue(
                        "warning",
                        "caption-overflow",
                        f"subtitle wraps to {lines} lines at {caption_width:g} characters "
                        f"(limit {max_caption_lines}) and will cover the image; split the "
                        "scene or shorten the text",
                        scene=index,
                        scene_id=scene.id,
                    )
                )

        if check_files:
            if not scene.image.exists():
                issues.append(
                    Issue(
                        "error",
                        "missing-image",
                        f"image not found: {scene.image}",
                        scene=index,
                        scene_id=scene.id,
                    )
                )
            if scene.overlay is not None and not scene.overlay.exists():
                issues.append(
                    Issue(
                        "warning",
                        "missing-overlay",
                        f"overlay not found: {scene.overlay} (it is skipped silently; "
                        "the burned subtitle is used instead)",
                        scene=index,
                        scene_id=scene.id,
                    )
                )

    if audio_root is not None:
        # --audio-dir is an explicit request, so it is checked even with
        # check_files=False: a scene without narration stops the build.
        for index, scene in enumerate(script.scenes, start=1):
            if find_narration(scene.id, audio_root) is not None:
                continue
            issues.append(
                Issue(
                    "error",
                    "missing-narration",
                    f"--audio-dir has no {scene.id}.mp3/.wav/.m4a in {audio_root}; "
                    "the build stops on this scene",
                    scene=index,
                    scene_id=scene.id,
                )
            )

    if check_files and script.bgm is not None and not script.bgm.exists():
        issues.append(Issue("error", "missing-bgm", f"bgm not found: {script.bgm}"))

    report.cue_count = len(build_cues(script.scenes, tail_pad=script.tail_pad))
    report.estimated_duration = round(total, 3)
    return report
