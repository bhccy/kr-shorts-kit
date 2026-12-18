"""Still-frame previews: one scene composed exactly like the burned video.

A full ``kr-shorts build`` needs edge-tts for narration and ffmpeg for every
clip, which is a slow way to find out that a caption sits behind the Shorts
UI strip or that a badge is too long. :func:`render_preview` composes the
same picture the clip shows — the image scaled and cropped to the canvas, plus
the subtitle/badge overlay (or the scene's own ``overlay`` PNG) — with Pillow
only, so it works offline and in under a second.

The framing matches the ffmpeg filter in :mod:`kr_shorts_kit.render`:
``scale=W:H:force_original_aspect_ratio=increase`` then a centre ``crop``.
Phone photos carry their rotation in EXIF, so the orientation tag is applied
first (as ffmpeg's default autorotate does).

Example::

    from kr_shorts_kit import load_script, save_preview

    script = load_script("script.json")
    save_preview(script.scenes[0], "preview.jpg", ratio=script.ratio)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .subtitle import RATIO_SIZES, render_overlay

__all__ = [
    "PREVIEW_EXTENSIONS",
    "PreviewError",
    "fit_image",
    "render_preview",
    "save_preview",
]

#: Image suffixes a preview can be written as; everything else is rejected.
PREVIEW_EXTENSIONS = (".png", ".jpg", ".jpeg")


class PreviewError(ValueError):
    """Raised when a scene cannot be turned into a preview image."""


def _lanczos():
    """Pillow's LANCZOS filter, across Pillow 9.x/10+ enum names."""
    from PIL import Image

    resampling = getattr(Image, "Resampling", Image)
    return resampling.LANCZOS


def fit_image(image: str | Path, size: tuple[int, int]) -> "Any":
    """Scale and centre-crop ``image`` to exactly ``size`` (cover, no bars).

    Returns a Pillow ``RGB`` image. Raises :class:`PreviewError` when the file
    is missing or is not an image Pillow can read.
    """
    from PIL import Image, ImageOps

    image = Path(image)
    if not image.exists():
        raise PreviewError(f"image not found: {image}")
    width, height = int(size[0]), int(size[1])
    if width <= 0 or height <= 0:
        raise PreviewError("preview size must be positive")
    try:
        with Image.open(image) as opened:
            # exif_transpose returns a new image for rotated photos; convert()
            # then loads the pixels before the file handle closes.
            upright = ImageOps.exif_transpose(opened)
            fitted = ImageOps.fit(
                upright.convert("RGB"),
                (width, height),
                method=_lanczos(),
                centering=(0.5, 0.5),
            )
    except OSError as exc:
        raise PreviewError(f"could not read image {image}: {exc}") from exc
    return fitted


def _load_overlay(overlay: Path, size: tuple[int, int]) -> "Any":
    """Read a scene's own overlay PNG as RGBA at canvas size."""
    from PIL import Image

    try:
        with Image.open(overlay) as opened:
            image = opened.convert("RGBA")
    except OSError as exc:
        raise PreviewError(f"could not read overlay {overlay}: {exc}") from exc
    if image.size != tuple(size):
        image = image.resize(tuple(size), _lanczos())
    return image


def render_preview(
    scene: Any,
    *,
    ratio: str = "9:16",
    font_path: Optional[str | Path] = None,
    subtitles: bool = True,
    position: Optional[str] = None,
) -> "Any":
    """Compose one scene as a still frame and return a Pillow ``RGB`` image.

    ``scene`` needs ``image`` and may carry ``text``, ``badge``, ``subtitle``,
    ``subtitle_position`` and ``overlay`` — a
    :class:`~kr_shorts_kit.script.Scene` fits as is. ``subtitles=False`` skips
    the generated subtitle (the scene's own ``overlay`` file still applies,
    exactly as in ``kr-shorts build --no-subtitles``). ``position`` overrides
    the scene's ``subtitle_position`` when the script has a top-level setting.
    """
    if ratio not in RATIO_SIZES:
        raise PreviewError(
            f"unknown ratio {ratio!r}; use one of {sorted(RATIO_SIZES)}"
        )
    size = RATIO_SIZES[ratio]
    base = fit_image(getattr(scene, "image"), size).convert("RGBA")

    overlay = getattr(scene, "overlay", None)
    if overlay is not None and Path(overlay).exists():
        layer = _load_overlay(Path(overlay), size)
    else:
        text = getattr(scene, "text", "") or ""
        effective = position or getattr(scene, "subtitle_position", None) or "bottom"
        if subtitles and getattr(scene, "subtitle", True) and text.strip():
            layer = render_overlay(
                text,
                ratio=ratio,
                badge=getattr(scene, "badge", None),
                font_path=font_path,
                position=effective,
            )
        else:
            layer = None
    if layer is not None:
        base.alpha_composite(layer)
    return base.convert("RGB")


def save_preview(
    scene: Any,
    path: str | Path,
    *,
    ratio: str = "9:16",
    font_path: Optional[str | Path] = None,
    subtitles: bool = True,
    position: Optional[str] = None,
) -> Path:
    """Render one scene and write it to ``path`` (``.png`` / ``.jpg``).

    JPEG is written at quality 92; PNG keeps the frame lossless. Returns the
    written path.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in PREVIEW_EXTENSIONS:
        raise PreviewError(
            f"unsupported preview extension {path.suffix!r}; "
            f"use one of {', '.join(PREVIEW_EXTENSIONS)}"
        )
    image = render_preview(
        scene, ratio=ratio, font_path=font_path, subtitles=subtitles, position=position
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix in (".jpg", ".jpeg"):
        image.save(path, format="JPEG", quality=92)
    else:
        image.save(path, format="PNG")
    return path
