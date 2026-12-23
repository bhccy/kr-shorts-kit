"""Loading and validating the ``script.json`` format used by ``kr-shorts build``.

The schema is intentionally small: a title, global audio options, and a list
of scenes. Relative paths (images, overlays, BGM) are resolved against the
folder that holds the script file, so a project can be moved as one folder.

.. code-block:: json

    {
      "title": "12월 청년 혜택 3가지",
      "ratio": "9:16",
      "voice": "ko-KR-SunHiNeural",
      "rate": "-7%",
      "bgm": "assets/bgm.mp3",
      "bgm_volume": 0.13,
      "subtitle_position": "bottom",
      "scenes": [
        {
          "id": "01",
          "text": "12월에 놓치면 손해인 청년 혜택, 딱 세 가지입니다.",
          "image": "images/01.jpg",
          "duration": 3.4,
          "badge": "12월 혜택"
        }
      ]
    }
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .render import DEFAULT_BGM_VOLUME, DEFAULT_FADE, DEFAULT_FPS, DEFAULT_TAIL_PAD
from .subtitle import (
    DEFAULT_RATIO,
    RATIO_SIZES,
    SUBTITLE_POSITIONS,
    strip_unsupported_chars,
)
from .tts import DEFAULT_RATE, DEFAULT_VOICE

__all__ = [
    "NARRATION_SUFFIXES",
    "RATE_PATTERN",
    "SCENE_KEYS",
    "TOP_LEVEL_KEYS",
    "VOICE_PATTERN",
    "Scene",
    "Script",
    "ScriptError",
    "find_narration",
    "load_script",
]

#: File suffixes ``--audio-dir`` looks for, in order, per scene id.
NARRATION_SUFFIXES = (".mp3", ".wav", ".m4a")

#: Keys ``script.json`` understands. Anything else is ignored by the loader,
#: so ``kr-shorts lint`` uses these to report typos as ``unknown-key``.
TOP_LEVEL_KEYS = (
    "title",
    "ratio",
    "voice",
    "rate",
    "bgm",
    "bgm_volume",
    "fps",
    "fade",
    "tail_pad",
    "subtitle_position",
    "scenes",
)
SCENE_KEYS = (
    "id",
    "text",
    "image",
    "duration",
    "badge",
    "subtitle",
    "subtitle_position",
    "narration",
    "overlay",
)

#: Formats ``edge-tts`` accepts for ``rate`` and ``voice`` (see edge_tts's
#: TTSConfig). Checking them here turns a TTS-time ValueError into a
#: script error before any overlay or network call is made.
RATE_PATTERN = re.compile(r"^[+-]\d+%$")
VOICE_PATTERN = re.compile(
    r"^(?:[a-z]{2,}-[A-Z]{2,}-.+Neural|Microsoft Server Speech Text to Speech Voice \(.+,.+\))$"
)


class ScriptError(ValueError):
    """Raised when ``script.json`` is malformed or points at missing files."""


@dataclass
class Scene:
    """One subtitle/narration line rendered on one image."""

    text: str
    image: Path
    duration: Optional[float] = None
    badge: Optional[str] = None
    subtitle: bool = True
    overlay: Optional[Path] = None
    narration: Optional[str] = None
    id: str = ""
    subtitle_position: Optional[str] = None

    @property
    def spoken_text(self) -> str:
        """Text sent to TTS (falls back to the subtitle text)."""
        return (self.narration or self.text or "").strip()


@dataclass
class Script:
    """A parsed ``script.json`` with paths resolved to absolute ones."""

    path: Path
    title: str = ""
    ratio: str = DEFAULT_RATIO
    voice: str = DEFAULT_VOICE
    rate: str = DEFAULT_RATE
    bgm: Optional[Path] = None
    bgm_volume: float = DEFAULT_BGM_VOLUME
    fps: int = DEFAULT_FPS
    fade: float = DEFAULT_FADE
    tail_pad: float = DEFAULT_TAIL_PAD
    subtitle_position: str = "bottom"
    scenes: list[Scene] = field(default_factory=list)

    @property
    def slug(self) -> str:
        base = self.title or self.path.parent.name or "kr-shorts"
        cleaned = strip_unsupported_chars(base).replace(" ", "_")
        cleaned = "".join(ch for ch in cleaned if ch.isalnum() or ch in "_-")
        return cleaned or "kr-shorts"


def find_narration(scene_id: str, audio_dir: str | Path) -> Optional[Path]:
    """Existing narration file for ``scene_id`` in ``audio_dir``, or ``None``.

    ``--audio-dir`` is how a creator reuses narration they already made, so
    the CLI and the linter have to agree on which file a scene would get.

    A scene id is a file name, not a path: an id such as ``../other`` must
    not reach a file outside ``audio_dir`` (nor follow a symlink out of it),
    so any candidate whose resolved path leaves the folder is skipped.
    """
    audio_dir = Path(audio_dir)
    try:
        root = audio_dir.resolve()
    except OSError:  # pragma: no cover - unresolvable working directory
        return None
    for suffix in NARRATION_SUFFIXES:
        candidate = audio_dir / f"{scene_id}{suffix}"
        try:
            resolved = candidate.resolve()
        except OSError:  # pragma: no cover - symlink loop, permission error
            continue
        if resolved.is_relative_to(root) and candidate.exists():
            return candidate
    return None


def _number(path: Path, data: dict, key: str, default: float) -> float:
    """Read a numeric option, rejecting booleans, text and non-finite values."""
    value = data.get(key, default)
    if isinstance(value, bool):
        raise ScriptError(f"{path}: '{key}' must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ScriptError(f"{path}: '{key}' must be a number") from exc
    if not math.isfinite(number):
        # ``1e999`` is valid JSON number syntax but parses to inf; ffmpeg or
        # int() would fail later with a traceback instead of a script error.
        raise ScriptError(f"{path}: '{key}' must be a finite number")
    return number


def _boolean(path: Path, raw: dict, key: str, default: bool, *, index: int) -> bool:
    """Read a JSON boolean, so ``"subtitle": "false"`` cannot mean *true*.

    ``bool("false")`` is ``True``: a quoted string used to keep a hidden
    scene visible. Only JSON ``true``/``false`` (and the 0/1 shorthand) pass.
    """
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise ScriptError(
        f"{path}: scene {index} '{key}' must be true or false (JSON boolean), "
        f"not {value!r}"
    )


def _reject_constant(name: str) -> Any:
    """Reject ``NaN`` / ``Infinity`` literals, which JSON does not allow."""
    raise ValueError(f"non-standard number {name} (use a finite number)")


def _read_json(path: Path) -> Any:
    """Read UTF-8 (BOM allowed) JSON and turn every read problem into ScriptError."""
    try:
        # utf-8-sig: Windows Notepad saves UTF-8 with a BOM, which used to fail
        # with a confusing "not valid JSON" at line 1, column 1.
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ScriptError(f"{path} is not UTF-8 text: {exc}") from exc
    except OSError as exc:
        raise ScriptError(f"could not read {path}: {exc}") from exc
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise ScriptError(f"{path} is not valid JSON: {exc}") from exc
    except ValueError as exc:  # NaN / Infinity from parse_constant
        raise ScriptError(f"{path} is not valid JSON: {exc}") from exc


def _position(path: Path, value: Any, key: str, *, where: str = "") -> str:
    if not isinstance(value, str) or value not in SUBTITLE_POSITIONS:
        raise ScriptError(
            f"{path}: {where}'{key}' must be one of {', '.join(SUBTITLE_POSITIONS)}, "
            f"not {value!r}"
        )
    return value


def _resolve(base: Path, value: Any, field_name: str, index: Optional[int] = None) -> Path:
    if not isinstance(value, str) or not value.strip():
        where = f"scene {index} " if index is not None else ""
        raise ScriptError(f"{where}'{field_name}' must be a non-empty string path")
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    return path


def load_script(path: str | Path, *, require_images: bool = False) -> Script:
    """Parse and validate a ``script.json`` file.

    ``require_images`` is set for real builds; ``--dry-run`` passes ``False``
    so a plan can be printed before any media exists.
    """
    path = Path(path)
    if not path.exists():
        raise ScriptError(f"script not found: {path}")
    data = _read_json(path)
    if not isinstance(data, dict):
        raise ScriptError(f"{path}: top level must be a JSON object")

    raw_scenes = data.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ScriptError(f"{path}: 'scenes' must be a non-empty list")

    ratio = str(data.get("ratio", DEFAULT_RATIO))
    if ratio not in RATIO_SIZES:
        raise ScriptError(
            f"{path}: unsupported ratio {ratio!r}; use one of {', '.join(sorted(RATIO_SIZES))}"
        )

    base = path.parent
    scenes: list[Scene] = []
    for index, raw in enumerate(raw_scenes, start=1):
        if not isinstance(raw, dict):
            raise ScriptError(f"{path}: scene {index} must be an object")
        raw_value = raw.get("text", "")
        if not isinstance(raw_value, str):
            raise ScriptError(f"{path}: scene {index} 'text' must be a string")
        raw_text = raw_value.strip()
        if not raw_text:
            raise ScriptError(f"{path}: scene {index} needs non-empty 'text'")
        image = _resolve(base, raw.get("image"), "image", index)
        if require_images and not image.exists():
            raise ScriptError(f"{path}: scene {index} image not found: {image}")

        duration = raw.get("duration")
        if duration is not None:
            if isinstance(duration, bool):
                # ``true`` parsed as float 1.0 before, turning a flag into 1 s.
                raise ScriptError(f"{path}: scene {index} 'duration' must be a number")
            try:
                duration = float(duration)
            except (TypeError, ValueError) as exc:
                raise ScriptError(f"{path}: scene {index} 'duration' must be a number") from exc
            if not math.isfinite(duration):
                raise ScriptError(f"{path}: scene {index} 'duration' must be a finite number")
            if duration <= 0:
                raise ScriptError(f"{path}: scene {index} 'duration' must be positive")

        narration = raw.get("narration")
        if narration is not None and not isinstance(narration, str):
            # A number here used to reach TTS as an int and crash on .strip().
            raise ScriptError(f"{path}: scene {index} 'narration' must be a string")
        badge = raw.get("badge")
        if badge is not None and not isinstance(badge, str):
            raise ScriptError(f"{path}: scene {index} 'badge' must be a string")

        overlay = raw.get("overlay")
        scene_position = raw.get("subtitle_position")
        if scene_position is not None:
            scene_position = _position(
                path, scene_position, "subtitle_position", where=f"scene {index} "
            )
        raw_id = raw.get("id")
        if raw_id is None:
            scene_id = f"{index:02d}"
        elif not isinstance(raw_id, str):
            raise ScriptError(f"{path}: scene {index} 'id' must be a string")
        else:
            scene_id = raw_id.strip() or f"{index:02d}"
        scenes.append(
            Scene(
                text=strip_unsupported_chars(raw_text),
                image=image,
                duration=duration,
                badge=badge,
                subtitle=_boolean(path, raw, "subtitle", True, index=index),
                overlay=_resolve(base, overlay, "overlay", index) if overlay else None,
                narration=narration,
                id=scene_id,
                subtitle_position=scene_position,
            )
        )

    bgm = data.get("bgm")
    bgm_path = _resolve(base, bgm, "bgm") if bgm else None
    if require_images and bgm_path is not None and not bgm_path.exists():
        raise ScriptError(f"{path}: bgm not found: {bgm_path}")

    bgm_volume = _number(path, data, "bgm_volume", DEFAULT_BGM_VOLUME)
    if not 0 <= bgm_volume <= 1:
        raise ScriptError(f"{path}: 'bgm_volume' must be between 0 and 1")

    # The CLI validates its own flags; the script is the other way in, and a
    # bad value here used to reach ffmpeg as a render failure (exit 4).
    fps_value = _number(path, data, "fps", DEFAULT_FPS)
    if fps_value != int(fps_value) or fps_value <= 0:
        raise ScriptError(f"{path}: 'fps' must be a positive whole number")
    fade = _number(path, data, "fade", DEFAULT_FADE)
    if fade < 0:
        raise ScriptError(f"{path}: 'fade' must be zero or a positive number of seconds")
    tail_pad = _number(path, data, "tail_pad", DEFAULT_TAIL_PAD)
    if tail_pad < 0:
        raise ScriptError(f"{path}: 'tail_pad' must be zero or a positive number of seconds")

    voice = data.get("voice", DEFAULT_VOICE)
    rate = data.get("rate", DEFAULT_RATE)
    for key, value in (("voice", voice), ("rate", rate)):
        if not isinstance(value, str) or not value.strip():
            raise ScriptError(f"{path}: '{key}' must be a non-empty string")
    voice = voice.strip()
    rate = rate.strip()
    if not RATE_PATTERN.fullmatch(rate):
        raise ScriptError(
            f"{path}: 'rate' must look like '+0%' or '-7%', not {rate!r}"
        )
    if not VOICE_PATTERN.fullmatch(voice):
        raise ScriptError(
            f"{path}: 'voice' is not an edge-tts voice name like "
            f"'ko-KR-SunHiNeural', not {voice!r}"
        )

    subtitle_position = _position(
        path, data.get("subtitle_position", "bottom"), "subtitle_position"
    )

    title = data.get("title", "")
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise ScriptError(f"{path}: 'title' must be a string")

    return Script(
        path=path,
        title=title,
        ratio=ratio,
        voice=voice,
        rate=rate,
        bgm=bgm_path,
        bgm_volume=bgm_volume,
        fps=int(fps_value),
        fade=fade,
        tail_pad=tail_pad,
        subtitle_position=subtitle_position,
        scenes=scenes,
    )
