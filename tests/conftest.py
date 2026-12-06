"""Shared pytest fixtures: tiny images and tones produced without any network."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kr_shorts_kit.tts import ffmpeg_executable


def _make_image(path: Path, size=(540, 960), color=(24, 40, 64)) -> Path:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=(250, 210, 90), width=6)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="JPEG", quality=85)
    return path


def _make_tone(path: Path, *, seconds: float = 1.0, frequency: int = 440) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_executable(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={frequency}:duration={seconds}:sample_rate=48000",
        "-ac",
        "2",
        "-c:a",
        "pcm_s16le",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


@pytest.fixture
def make_image():
    return _make_image


@pytest.fixture
def make_tone():
    return _make_tone
