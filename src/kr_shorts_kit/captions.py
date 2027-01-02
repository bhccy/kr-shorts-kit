"""Export SRT / WebVTT caption files that follow the rendered timeline.

The subtitles :mod:`kr_shorts_kit.render` burns into the video are baked into
pixels: viewers cannot switch them off, and no platform can translate or
re-style them. Korean auto-captions are still unreliable, and most editors
(CapCut, Premiere, DaVinci) as well as YouTube itself accept a caption file,
so the same script is exported here as a real subtitle file.

The timeline is the one ``kr-shorts build`` produces — one cue per scene, each
as long as its clip:

* an explicit ``duration`` in the script, else
* narration length + ``tail_pad`` when audio is already available
  (``--audio-dir``), else
* the 3 s default.

Cues therefore line up with the finished video without a second pass over the
media, which is what makes a burned subtitle and an uploaded caption agree.

WebVTT parses ``<...>`` as markup and ``&...;`` as a character reference, so a
literal ``3<5``, ``A&B`` or ``-->`` in a caption is escaped as ``3&lt;5``,
``A&amp;B`` and ``--&gt;`` when written as ``.vtt`` (:func:`escape_vtt_text`).
SubRip files keep the characters as written.

Example::

    from kr_shorts_kit import build_cues, write_captions, load_script

    script = load_script("script.json")
    cues = build_cues(script.scenes, tail_pad=script.tail_pad, wrap=16)
    write_captions(cues, "out/script.vtt")
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .render import (
    DEFAULT_SCENE_DURATION,
    DEFAULT_TAIL_PAD,
    scene_duration,
)
from .subtitle import wrap_korean_lines

__all__ = [
    "CUE_FORMATS",
    "DEFAULT_MIN_CUE",
    "Cue",
    "CaptionScene",
    "escape_vtt_text",
    "format_timestamp",
    "build_cues",
    "to_srt",
    "to_webvtt",
    "detect_cue_format",
    "resolve_caption_output",
    "write_captions",
]

#: Caption file formats this kit writes.
CUE_FORMATS = ("srt", "vtt")

#: Shortest cue kept on the timeline (seconds). Anything shorter flashes.
DEFAULT_MIN_CUE = 0.5

#: File suffixes that select a caption format.
_SUFFIX_FORMATS = {".srt": "srt", ".vtt": "vtt", ".webvtt": "vtt"}


@dataclass
class CaptionScene:
    """The parts of a scene the caption exporter needs.

    Build one from a :class:`~kr_shorts_kit.script.Scene` when the narration
    audio lives outside the script (``--audio-dir``), so cue lengths can come
    from the real audio files::

        CaptionScene(text=scene.text, duration=scene.duration, audio=mp3)
    """

    text: str
    duration: Optional[float] = None
    audio: Optional[Path] = None
    subtitle: bool = True
    label: str = ""

    def __post_init__(self) -> None:
        if self.audio is not None:
            self.audio = Path(self.audio)


@dataclass(frozen=True)
class Cue:
    """One timed subtitle line: ``index`` is the 1-based cue number."""

    index: int
    start: float
    end: float
    text: str

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)


def format_timestamp(seconds: float, *, vtt: bool = False) -> str:
    """Format ``seconds`` as ``HH:MM:SS,mmm`` (SRT) or ``HH:MM:SS.mmm`` (VTT).

    >>> format_timestamp(65.5)
    '00:01:05,500'
    >>> format_timestamp(65.5, vtt=True)
    '00:01:05.500'
    """
    if seconds < 0:
        raise ValueError("timestamp seconds must not be negative")
    total_ms = int(round(float(seconds) * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    whole, millis = divmod(rest, 1000)
    separator = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{whole:02d}{separator}{millis:03d}"


def escape_vtt_text(text: str) -> str:
    """Escape a WebVTT cue payload (``&``, ``<``, ``>``).

    WebVTT cue text treats ``<...>`` as markup (``<v Speaker>``, ``<c>``) and
    ``&...;`` as a character reference, so a caption that contains a literal
    ``3<5`` or ``A&B`` has to be written ``3&lt;5`` / ``A&amp;B`` or players
    drop the characters. Escaping ``>`` turns the timing arrow ``-->`` inside
    a caption into ``--&gt;``, which keeps it out of the payload.

    >>> escape_vtt_text("3<5 & A-->B")
    '3&lt;5 &amp; A--&gt;B'
    """
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _cue_text(text: str, wrap: Optional[int]) -> str:
    """Normalise one cue's text and optionally wrap it for readability.

    Blank lines are dropped in both modes: a blank line inside a cue ends the
    caption block in SRT/VTT, so a script paragraph break (``a\n\nb``) would
    otherwise cut the cue in half and make the rest read as a separate block.
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""
    if wrap:
        raw = wrap_korean_lines(raw, wrap)
    return "\n".join(line.strip() for line in raw.split("\n") if line.strip())


def build_cues(
    scenes: Iterable[object],
    *,
    tail_pad: float = DEFAULT_TAIL_PAD,
    default_duration: float = DEFAULT_SCENE_DURATION,
    min_duration: float = DEFAULT_MIN_CUE,
    wrap: Optional[int] = None,
    include_hidden: bool = False,
) -> list[Cue]:
    """Turn scenes into a cue list on the same timeline ``build_video`` renders.

    ``scenes`` may be :class:`kr_shorts_kit.script.Scene` objects (as loaded
    from ``script.json``) or anything else with ``text``, ``duration``,
    ``audio`` and ``subtitle`` attributes; only ``text`` is required.

    Scenes with ``subtitle: false`` are skipped because they carry no burned
    subtitle either, unless ``include_hidden`` is set. Empty text is skipped,
    but its time still passes so later cues stay in sync with the video.
    """
    cues: list[Cue] = []
    clock = 0.0
    for scene in scenes:
        # Clamp before advancing so a very short clip cannot overlap the next one.
        duration = max(
            min_duration,
            scene_duration(scene, tail_pad=tail_pad, default=default_duration),
        )
        start = round(clock, 3)
        end = round(clock + duration, 3)
        clock = end

        if not include_hidden and not getattr(scene, "subtitle", True):
            continue
        text = _cue_text(getattr(scene, "text", ""), wrap)
        if not text:
            continue
        cues.append(Cue(index=len(cues) + 1, start=start, end=end, text=text))
    return cues


def to_srt(cues: Sequence[Cue]) -> str:
    """Serialise cues as SubRip (``.srt``), renumbering from 1."""
    blocks: list[str] = []
    for cue in cues:
        if not cue.text.strip():
            continue
        blocks.append(
            f"{len(blocks) + 1}\n"
            f"{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}\n"
            f"{cue.text}\n"
        )
    if not blocks:
        return ""
    return "\n".join(blocks)


def to_webvtt(cues: Sequence[Cue]) -> str:
    """Serialise cues as WebVTT (``.vtt``) with the required ``WEBVTT`` header.

    Cue text is escaped with :func:`escape_vtt_text` so ``<``, ``>`` and ``&``
    are shown as written instead of being read as WebVTT markup.
    """
    blocks: list[str] = []
    for cue in cues:
        if not cue.text.strip():
            continue
        blocks.append(
            f"{format_timestamp(cue.start, vtt=True)} --> "
            f"{format_timestamp(cue.end, vtt=True)}\n{escape_vtt_text(cue.text)}\n"
        )
    return "WEBVTT\n\n" + "\n".join(blocks)


def detect_cue_format(path: str | Path) -> Optional[str]:
    """Return ``"srt"``/``"vtt"`` for a file name, or ``None`` when unknown."""
    return _SUFFIX_FORMATS.get(Path(path).suffix.lower())


def resolve_caption_output(
    path: str | Path,
    slug: str = "kr-shorts",
    *,
    format: Optional[str] = None,
) -> tuple[Path, str]:
    """Pick the caption file path and format for ``kr-shorts build --captions``.

    * a folder (``out/captions`` or a name without a suffix) keeps
      ``<slug>.<format>`` inside it;
    * a ``.srt`` / ``.vtt`` / ``.webvtt`` suffix selects the format;
    * ``format`` wins over the suffix and rewrites it;
    * any other suffix raises :class:`ValueError` instead of guessing, so a
      typo such as ``out/cap.txt`` does not silently become an SRT file.

    Returns ``(path, format)`` with the format one of :data:`CUE_FORMATS`.
    """
    path = Path(path)
    chosen = (format or "").strip().lower() or None
    if chosen is not None and chosen not in CUE_FORMATS:
        raise ValueError(
            f"unknown caption format {format!r}; use one of {', '.join(CUE_FORMATS)}"
        )
    if path.is_dir() or not path.suffix:
        chosen = chosen or "srt"
        return path / f"{slug}.{chosen}", chosen

    suffix_format = detect_cue_format(path)
    if suffix_format is None and chosen is None:
        raise ValueError(
            f"cannot tell the caption format of {path}: use a .srt/.vtt suffix "
            "or --captions-format"
        )
    chosen = chosen or str(suffix_format)
    if path.suffix.lower() != f".{chosen}":
        path = path.with_suffix(f".{chosen}")
    return path, chosen


def write_captions(
    cues: Sequence[Cue],
    path: str | Path,
    *,
    format: Optional[str] = None,
) -> Path:
    """Write cues to ``path`` and return it.

    The format comes from ``format`` when given, otherwise from the file
    suffix (``.srt``, ``.vtt``, ``.webvtt``). Unknown suffixes raise
    :class:`ValueError` instead of guessing.
    """
    path = Path(path)
    chosen = (format or detect_cue_format(path) or "").lower()
    if chosen not in CUE_FORMATS:
        raise ValueError(
            f"cannot tell the caption format of {path}: pass format='srt' or 'vtt'"
        )
    body = to_srt(cues) if chosen == "srt" else to_webvtt(cues)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path
