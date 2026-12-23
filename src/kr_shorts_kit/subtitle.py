"""Korean subtitle helpers: character filtering, line wrapping and overlay PNGs.

The helpers in this module solve the three problems that break most Korean
shorts pipelines:

1. Emoji and rare symbols render as empty boxes (``□``) in Korean fonts, so
   :func:`strip_unsupported_chars` drops or normalises everything a Korean
   font cannot be trusted to draw.
2. Naive character-count wrapping leaves one-character orphan lines
   (*"외톨이 줄"*) or splits an 어절 in the middle, so
   :func:`wrap_korean_lines` wraps by word with an orphan guard.
3. Subtitles have to sit on a 9:16 / 4:5 canvas with a readable scrim, so
   :func:`render_overlay` draws a transparent PNG (1080x1920 or 1080x1350)
   that ffmpeg can overlay on any clip.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

__all__ = [
    "RATIO_SIZES",
    "SUBTITLE_POSITIONS",
    "SUBTITLE_ALIGNS",
    "strip_unsupported_chars",
    "find_unsupported_chars",
    "has_unsupported_chars",
    "measure_text_width",
    "wrap_korean_lines",
    "find_korean_font",
    "load_font",
    "render_overlay",
    "save_overlay",
]

#: Canvas width x height for the two presets this kit supports.
RATIO_SIZES = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
}

DEFAULT_RATIO = "9:16"

#: Where the subtitle block sits on the canvas. ``top`` keeps the caption out
#: of the Shorts/Reels UI strip at the bottom of the screen.
SUBTITLE_POSITIONS = ("top", "center", "bottom")

#: Text alignment accepted by :func:`render_overlay`.
SUBTITLE_ALIGNS = ("left", "center", "right")

#: Badge font size relative to the subtitle font size, and the smallest it may
#: shrink to before the badge text is cut with an ellipsis.
BADGE_FONT_RATIO = 0.52
BADGE_MIN_FONT_RATIO = 0.30

#: Symbols that Korean fonts (NanumGothic, Noto Sans KR, Apple SD Gothic Neo,
#: Malgun Gothic) practically always contain. Everything else outside the
#: Hangul / ASCII / Latin-1 letter ranges is dropped.
_ALLOWED_SYMBOLS = set(
    "·…–—‘’“”«»〈〉《》※★☆○●•→←↑↓▶◀₩°±×÷′″"
)

_HANGUL_RANGES = (
    (0x1100, 0x11FF),  # Hangul Jamo
    (0x3130, 0x318F),  # Hangul Compatibility Jamo
    (0xAC00, 0xD7A3),  # Hangul Syllables
    (0xA960, 0xA97F),  # Hangul Jamo Extended-A
    (0xD7B0, 0xD7FF),  # Hangul Jamo Extended-B
)

_WHITESPACE_RE = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]+")


def _is_allowed_char(ch: str) -> bool:
    """Return True when a Korean font can be expected to draw ``ch``."""
    if ch in _ALLOWED_SYMBOLS:
        return True
    code = ord(ch)
    if 0x20 <= code <= 0x7E:  # printable ASCII
        return True
    for start, end in _HANGUL_RANGES:
        if start <= code <= end:
            return True
    # Latin-1 supplement / Latin extended letters (é, ü, ñ ...). Their
    # punctuation block is handled by the NFKC pass or dropped.
    if 0x00C0 <= code <= 0x024F and ch.isalpha():
        return True
    return False


def strip_unsupported_chars(text: str, *, replacement: str = "") -> str:
    """Remove emoji and characters that break in Korean subtitle fonts.

    Full-width forms (``！``, ``１２３``, ``㎏``) are normalised to their
    half-width equivalents with NFKC, emoji (including ZWJ sequences,
    variation selectors and skin-tone modifiers) are dropped, and runs of
    whitespace are collapsed. ``replacement`` is inserted once per run of
    dropped characters, which is handy for turning ``"좋아요😍"`` into
    ``"좋아요"`` or ``"좋아요"`` + a chosen marker.

    >>> strip_unsupported_chars("오늘의 혜택 🔥 3가지!")
    '오늘의 혜택 3가지!'
    """
    if not text:
        return ""
    normalised = unicodedata.normalize("NFKC", text)
    out: list[str] = []
    dropped = False
    for ch in normalised:
        if ch == "\n":
            out.append("\n")
            dropped = False
        elif ch == "\t":
            out.append(" ")
            dropped = False
        elif _is_allowed_char(ch):
            out.append(ch)
            dropped = False
        else:
            if replacement and not dropped:
                out.append(replacement)
            dropped = True
    cleaned = "".join(out)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.split("\n"))
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def find_unsupported_chars(text: str) -> list[str]:
    """Return the distinct characters :func:`strip_unsupported_chars` drops."""
    seen: list[str] = []
    for ch in unicodedata.normalize("NFKC", text or ""):
        if ch in "\n\t ":
            continue
        if not _is_allowed_char(ch) and ch not in seen:
            seen.append(ch)
    return seen


def has_unsupported_chars(text: str) -> bool:
    """True when the text holds anything a Korean font may not draw."""
    return bool(find_unsupported_chars(text))


def _char_width(ch: str) -> float:
    if ch == " ":
        return 0.32
    if ord(ch) < 0x80:
        return 0.58 if ch.isalnum() else 0.36
    return 1.0


def measure_text_width(text: str) -> float:
    """Estimate text width in "Hangul character" units.

    One Hangul syllable counts as ``1.0``, an ASCII letter or digit as
    ``0.58`` and a space as ``0.32``. Use it as the default ``measure`` for
    :func:`wrap_korean_lines`, or pass
    ``lambda s: draw.textlength(s, font=font)`` for pixel-accurate wrapping.
    """
    return sum(_char_width(ch) for ch in text)


def _split_long_word(word: str, max_width: float, measure: Callable[[str], float]) -> list[str]:
    """Hard-split a word that is wider than one line (URLs, long hanja runs)."""
    pieces: list[str] = []
    current = ""
    for ch in word:
        candidate = current + ch
        if current and measure(candidate) > max_width:
            pieces.append(current)
            current = ch
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def _greedy_wrap(
    paragraph: str, max_width: float, measure: Callable[[str], float], *, split_long: bool = True
) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in paragraph.split():
        candidate = word if not current else f"{current} {word}"
        if not current:
            if split_long and measure(word) > max_width:
                pieces = _split_long_word(word, max_width, measure)
                lines.extend(pieces[:-1])
                current = pieces[-1]
            else:
                current = word
            continue
        if measure(candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            if split_long and measure(word) > max_width:
                pieces = _split_long_word(word, max_width, measure)
                lines.extend(pieces[:-1])
                current = pieces[-1]
            else:
                current = word
    if current:
        lines.append(current)
    return lines


def _core(line: str) -> str:
    return line.strip(" .,!?~…·:;\"'”’)]}>")


def _rebalance_orphan(
    paragraph: str, lines: list[str], max_width: float, measure: Callable[[str], float]
) -> list[str]:
    """Avoid a one-character last line (*외톨이 줄*).

    Two strategies, in order:

    1. Re-wrap a little narrower (95% -> 80%). A narrower line can absorb the
       trailing syllable back into the previous word without adding a line,
       which reads far better than a lone ``다.`` on its own line.
    2. Otherwise pull the last word of the previous line down.
    """
    if len(lines) < 2 or len(_core(lines[-1])) > 1:
        return lines
    for factor in (0.95, 0.9, 0.85, 0.8):
        candidate = _greedy_wrap(paragraph, max_width * factor, measure, split_long=False)
        if len(candidate) <= len(lines) and len(_core(candidate[-1])) > 1:
            return candidate
    previous_words = lines[-2].split()
    if len(previous_words) >= 2:
        moved = f"{previous_words[-1]} {lines[-1]}"
        if measure(moved) <= max_width * 1.02:
            lines[-2] = " ".join(previous_words[:-1])
            lines[-1] = moved
    return lines


def wrap_korean_lines(
    text: str,
    max_width: float,
    *,
    measure: Optional[Callable[[str], float]] = None,
    max_lines: Optional[int] = None,
    ellipsis: str = "…",
    orphan_guard: bool = True,
) -> str:
    """Wrap Korean text by word (어절) and avoid one-character orphan lines.

    Parameters
    ----------
    text:
        Text to wrap. Explicit newlines start a new paragraph and are kept.
    max_width:
        Line width in the unit of ``measure``. With the default measure that
        is "number of Hangul characters per line" (e.g. ``14``).
    measure:
        Width function; defaults to :func:`measure_text_width`. Pass
        ``lambda s: draw.textlength(s, font=font)`` to wrap in pixels.
    max_lines:
        Keep at most this many lines. Overflow is cut and the last line ends
        with ``ellipsis``.
    orphan_guard:
        When the last line would hold one or two characters, rebalance the
        break so the subtitle does not end in a lonely syllable.

    Returns
    -------
    str
        The wrapped text, lines joined with ``"\\n"``.
    """
    if max_width <= 0:
        raise ValueError("max_width must be positive")
    measure = measure or measure_text_width
    if not text or not text.strip():
        return ""

    paragraphs = text.split("\n")
    result: list[str] = []
    for paragraph in paragraphs:
        paragraph = _WHITESPACE_RE.sub(" ", paragraph).strip()
        if not paragraph:
            if result and result[-1] != "":
                result.append("")
            continue
        lines = _greedy_wrap(paragraph, max_width, measure)
        if orphan_guard:
            lines = _rebalance_orphan(paragraph, lines, max_width, measure)
        result.extend(lines)

    if max_lines is not None and max_lines > 0 and len(result) > max_lines:
        result = result[:max_lines]
        last = result[-1]
        while last and measure(last + ellipsis) > max_width:
            last = last[:-1]
        result[-1] = last.rstrip() + ellipsis

    return "\n".join(result)


# ---------------------------------------------------------------------------
# Font discovery and overlay rendering
# ---------------------------------------------------------------------------

_FONT_DIRS = (
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".fonts",
    Path.home() / ".local" / "share" / "fonts",
    Path("/System/Library/Fonts"),
    Path("/Library/Fonts"),
    Path.home() / "Library" / "Fonts",
    Path("C:/Windows/Fonts"),
)

#: Substrings of file names of fonts that cover Hangul.
_KOREAN_FONT_HINTS = (
    "nanumgothic",
    "nanummyeongjo",
    "notosanskr",
    "notosanscjk",
    "notoserifkr",
    "sourcehansans",
    "pretendard",
    "applesdgothic",
    "applegothic",
    "malgun",
    "gulim",
    "dotum",
    "batang",
    "hygothic",
)


@lru_cache(maxsize=8)
def find_korean_font(require_bold: bool = False) -> Optional[Path]:
    """Return the path of an installed Hangul-capable font, or ``None``.

    Searches the usual font directories of Linux, macOS and Windows. On a
    bare Linux container install ``fonts-nanum`` or ``fonts-noto-cjk``
    (``sudo apt-get install fonts-nanum``) to get one.
    """
    candidates: list[tuple[float, Path]] = []
    for directory in _FONT_DIRS:
        if not directory.is_dir():
            continue
        for pattern in ("*.ttf", "*.otf", "*.ttc"):
            try:
                paths: Iterable[Path] = directory.rglob(pattern)
            except OSError:  # pragma: no cover - unreadable font dir
                continue
            for path in paths:
                name = path.name.lower()
                if not any(hint in name for hint in _KOREAN_FONT_HINTS):
                    continue
                score = 0.0
                for hint in _KOREAN_FONT_HINTS:
                    if hint in name:
                        score += 2.0
                        break
                if "bold" in name:
                    score += 2.0 if require_bold else 0.0
                elif require_bold:
                    score -= 1.0
                if name.endswith(".ttc"):
                    score -= 0.5
                candidates.append((score, path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], len(str(item[1]))))
    return candidates[0][1]


def load_font(size: int, font_path: Optional[str | Path] = None, *, bold: bool = False):
    """Load a Pillow font at ``size`` px, falling back to the bundled bitmap font.

    Falls back to Pillow's default font when no Hangul font is installed, so
    PNG generation never crashes in CI. Korean glyphs then draw as boxes,
    which is exactly what ``kr-shorts check-font`` warns about.
    """
    from PIL import ImageFont

    candidates: list[Path] = []
    if font_path:
        candidates.append(Path(font_path))
    found = find_korean_font(require_bold=bold)
    if found:
        candidates.append(found)
    for candidate in candidates:
        try:
            return ImageFont.truetype(str(candidate), size=size)
        except (OSError, ValueError):
            continue
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:  # pragma: no cover - Pillow < 10.1
        return ImageFont.load_default()


def _scrim_gradient(width: int, height: int, start_ratio: float, max_alpha: int, color=(0, 0, 0)):
    from PIL import Image

    gradient = Image.new("RGBA", (1, height), (0, 0, 0, 0))
    pixels = gradient.load()
    start = int(height * start_ratio)
    span = max(1, height - start)
    for y in range(height):
        if y < start:
            alpha = 0
        else:
            alpha = int(max_alpha * (y - start) / span)
        pixels[0, y] = (color[0], color[1], color[2], alpha)
    return gradient.resize((width, height))


def _badge_metrics(draw, text: str, font, size: int) -> tuple[int, int]:
    """Pill width and height for ``text`` at badge ``size`` px."""
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=0)
    pad_x = max(2, int(round(size * 0.80)))
    pad_y = max(1, int(round(size * 0.38)))
    return (bbox[2] - bbox[0]) + 2 * pad_x, (bbox[3] - bbox[1]) + 2 * pad_y


def _fit_badge(
    draw,
    text: str,
    *,
    font_path: Optional[str | Path],
    font_size: int,
    max_width: int,
):
    """Shrink (then trim) a badge so its pill stays inside the canvas margins.

    A long badge used to be drawn wider than the 1080 px canvas and clipped at
    both edges. The font size steps down from :data:`BADGE_FONT_RATIO` of the
    subtitle size to :data:`BADGE_MIN_FONT_RATIO`; if the text is still wider
    than ``max_width`` it is cut and ends with ``…``.

    Returns ``(font, text, pill_width, pill_height)``.
    """
    limit = max(1, int(max_width))
    size = max(10, int(round(font_size * BADGE_FONT_RATIO)))
    min_size = max(8, int(round(font_size * BADGE_MIN_FONT_RATIO)))
    font = load_font(size, font_path, bold=True)
    box_w, box_h = _badge_metrics(draw, text, font, size)
    while box_w > limit and size > min_size:
        size -= 1
        font = load_font(size, font_path, bold=True)
        box_w, box_h = _badge_metrics(draw, text, font, size)
    while box_w > limit and len(text) > 1:
        text = (text[:-2].rstrip() if len(text) > 2 else "") + "…"
        box_w, box_h = _badge_metrics(draw, text, font, size)
    return font, text, box_w, box_h


def render_overlay(
    text: str,
    *,
    ratio: str = DEFAULT_RATIO,
    size: Optional[Sequence[int]] = None,
    font_path: Optional[str | Path] = None,
    font_size: Optional[int] = None,
    position: str = "bottom",
    margin: Optional[int] = None,
    max_width: Optional[float] = None,
    max_lines: Optional[int] = None,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    stroke_width: Optional[int] = None,
    stroke_fill: tuple[int, int, int, int] = (0, 0, 0, 220),
    line_spacing: Optional[int] = None,
    badge: Optional[str] = None,
    badge_fill: tuple[int, int, int, int] = (255, 199, 0, 240),
    badge_text_fill: tuple[int, int, int, int] = (24, 24, 24, 255),
    scrim: bool = True,
    scrim_alpha: int = 130,
    align: str = "center",
) -> "object":
    """Render a transparent subtitle/badge overlay PNG for a shorts canvas.

    Returns a Pillow ``RGBA`` image sized 1080x1920 (``ratio="9:16"``) or
    1080x1350 (``ratio="4:5"``) unless ``size`` overrides it.
    """
    from PIL import Image, ImageDraw

    if position not in SUBTITLE_POSITIONS:
        raise ValueError(
            f"unknown position {position!r}; use one of {', '.join(SUBTITLE_POSITIONS)}"
        )
    if align not in SUBTITLE_ALIGNS:
        raise ValueError(
            f"unknown align {align!r}; use one of {', '.join(SUBTITLE_ALIGNS)}"
        )
    if size is None:
        try:
            size = RATIO_SIZES[ratio]
        except KeyError as exc:  # pragma: no cover - argparse already guards
            raise ValueError(f"unknown ratio {ratio!r}; use one of {sorted(RATIO_SIZES)}") from exc
    width, height = int(size[0]), int(size[1])
    scale = width / 1080.0

    if font_size is None:
        font_size = int(round((64 if ratio == "4:5" else 72) * scale))
    if margin is None:
        margin = int(round((64 if ratio == "4:5" else 80) * scale))
    if stroke_width is None:
        stroke_width = max(1, int(round(5 * scale)))
    if line_spacing is None:
        line_spacing = int(round(font_size * 0.30))

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if scrim:
        start_ratio = 0.55 if position != "top" else 0.0
        canvas.alpha_composite(_scrim_gradient(width, height, start_ratio, scrim_alpha))

    draw = ImageDraw.Draw(canvas)
    font = load_font(font_size, font_path)
    clean = strip_unsupported_chars(text or "")
    if max_width is None:
        max_width = width - 2 * margin
    measured = int(max_width)

    lines_text = (
        wrap_korean_lines(
            clean,
            measured,
            measure=lambda s: draw.textlength(s, font=font),
            max_lines=max_lines,
        )
        if clean
        else ""
    )

    block_width = 0
    block_height = 0
    if lines_text:
        bbox = draw.multiline_textbbox(
            (0, 0), lines_text, font=font, spacing=line_spacing, align=align, stroke_width=stroke_width
        )
        block_width = bbox[2] - bbox[0]
        # With anchor "ma"/"la" the origin is the top of the text box, so the
        # ink height is bbox[3] (bbox[1] is only the font's top padding).
        block_height = bbox[3]

    badge_box = None
    badge_text = strip_unsupported_chars(badge) if badge else ""
    if badge_text:
        badge_font, badge_text, bw, bh = _fit_badge(
            draw,
            badge_text,
            font_path=font_path,
            font_size=font_size,
            max_width=width - 2 * margin,
        )
        gap = int(round(font_size * 0.45))
    else:
        badge_font = None
        bw = bh = 0
        gap = 0

    if position == "top":
        cursor = margin
        if badge_text and badge_font is not None:
            bx = (width - bw) // 2
            badge_box = (bx, cursor, bx + bw, cursor + bh)
            cursor += bh + gap
        text_top = cursor
    elif position == "center":
        total = block_height + (bh + gap if badge_text else 0)
        cursor = max(margin, (height - total) // 2)
        if badge_text and badge_font is not None:
            bx = (width - bw) // 2
            badge_box = (bx, cursor, bx + bw, cursor + bh)
            cursor += bh + gap
        text_top = cursor
    else:  # bottom
        text_top = height - margin - block_height
        if badge_text and badge_font is not None:
            by = text_top - gap - bh
            bx = (width - bw) // 2
            badge_box = (bx, by, bx + bw, by + bh)
            if by < margin:  # keep the badge on screen
                badge_box = (bx, margin, bx + bw, margin + bh)

    if badge_box is not None and badge_font is not None:
        draw.rounded_rectangle(badge_box, radius=bh // 2, fill=badge_fill)
        draw.text(
            ((badge_box[0] + badge_box[2]) / 2, (badge_box[1] + badge_box[3]) / 2),
            badge_text,
            font=badge_font,
            fill=badge_text_fill,
            anchor="mm",
        )

    if lines_text:
        anchor = {"center": "ma", "left": "la", "right": "ra"}.get(align, "ma")
        x = {"center": width / 2, "left": margin, "right": width - margin}.get(align, width / 2)
        draw.multiline_text(
            (x, text_top),
            lines_text,
            font=font,
            fill=fill,
            anchor=anchor,
            align=align,
            spacing=line_spacing,
            stroke_width=stroke_width,
            stroke_fill=stroke_fill,
        )
    return canvas


def save_overlay(path: str | Path, text: str, **kwargs) -> Path:
    """Render an overlay and write it as PNG; returns the written path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = render_overlay(text, **kwargs)
    image.save(path, format="PNG")
    return path
