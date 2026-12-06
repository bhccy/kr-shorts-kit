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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .render import DEFAULT_BGM_VOLUME, DEFAULT_FADE, DEFAULT_FPS, DEFAULT_TAIL_PAD
from .subtitle import DEFAULT_RATIO, RATIO_SIZES, strip_unsupported_chars
from .tts import DEFAULT_RATE, DEFAULT_VOICE

__all__ = ["Scene", "Script", "ScriptError", "load_script"]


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
    scenes: list[Scene] = field(default_factory=list)

    @property
    def slug(self) -> str:
        base = self.title or self.path.parent.name or "kr-shorts"
        cleaned = strip_unsupported_chars(base).replace(" ", "_")
        cleaned = "".join(ch for ch in cleaned if ch.isalnum() or ch in "_-")
        return cleaned or "kr-shorts"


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
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScriptError(f"{path} is not valid JSON: {exc}") from exc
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
        raw_text = str(raw.get("text", "")).strip()
        if not raw_text:
            raise ScriptError(f"{path}: scene {index} needs non-empty 'text'")
        image = _resolve(base, raw.get("image"), "image", index)
        if require_images and not image.exists():
            raise ScriptError(f"{path}: scene {index} image not found: {image}")

        duration = raw.get("duration")
        if duration is not None:
            try:
                duration = float(duration)
            except (TypeError, ValueError) as exc:
                raise ScriptError(f"{path}: scene {index} 'duration' must be a number") from exc
            if duration <= 0:
                raise ScriptError(f"{path}: scene {index} 'duration' must be positive")

        overlay = raw.get("overlay")
        scenes.append(
            Scene(
                text=strip_unsupported_chars(raw_text),
                image=image,
                duration=duration,
                badge=raw.get("badge"),
                subtitle=bool(raw.get("subtitle", True)),
                overlay=_resolve(base, overlay, "overlay", index) if overlay else None,
                narration=raw.get("narration"),
                id=str(raw.get("id") or f"{index:02d}"),
            )
        )

    bgm = data.get("bgm")
    bgm_path = _resolve(base, bgm, "bgm") if bgm else None
    if require_images and bgm_path is not None and not bgm_path.exists():
        raise ScriptError(f"{path}: bgm not found: {bgm_path}")

    try:
        bgm_volume = float(data.get("bgm_volume", DEFAULT_BGM_VOLUME))
    except (TypeError, ValueError) as exc:
        raise ScriptError(f"{path}: 'bgm_volume' must be a number between 0 and 1") from exc
    if not 0 <= bgm_volume <= 1:
        raise ScriptError(f"{path}: 'bgm_volume' must be between 0 and 1")

    return Script(
        path=path,
        title=str(data.get("title", "")),
        ratio=ratio,
        voice=str(data.get("voice", DEFAULT_VOICE)),
        rate=str(data.get("rate", DEFAULT_RATE)),
        bgm=bgm_path,
        bgm_volume=bgm_volume,
        fps=int(data.get("fps", DEFAULT_FPS)),
        fade=float(data.get("fade", DEFAULT_FADE)),
        tail_pad=float(data.get("tail_pad", DEFAULT_TAIL_PAD)),
        scenes=scenes,
    )
