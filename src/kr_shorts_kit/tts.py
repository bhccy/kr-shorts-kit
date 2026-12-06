"""Korean narration with ``edge-tts`` plus ffmpeg silence trimming.

``edge-tts`` is an asyncio library that talks to Microsoft's neural TTS
endpoint. Two things bite shorts pipelines in practice:

* every sentence arrives with long leading/trailing silence, so clips feel
  sluggish and transitions land late;
* calls occasionally fail, so a batch of 20 scenes needs retries.

:func:`synthesize` wraps the async API for synchronous scripts,
:func:`synthesize_scenes` retries per scene, and
:func:`normalize_sentence_audio` trims silence with ffmpeg and adds a short
breath of padding on both ends.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import shutil
import subprocess
import time
from pathlib import Path
from typing import Iterable, Optional, Sequence

__all__ = [
    "DEFAULT_VOICE",
    "DEFAULT_RATE",
    "TTSError",
    "synthesize",
    "synthesize_scenes",
    "normalize_sentence_audio",
    "ffmpeg_executable",
]

DEFAULT_VOICE = "ko-KR-SunHiNeural"
DEFAULT_RATE = "-7%"  # slightly slower than default: reads calmer for shorts
DEFAULT_VOLUME = "+0%"
DEFAULT_PITCH = "+0Hz"


class TTSError(RuntimeError):
    """Raised when narration could not be produced."""


def _run_coroutine(coro):
    """Run a coroutine from sync code, even inside a running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _synthesize_async(
    text: str,
    out_path: Path,
    *,
    voice: str,
    rate: str,
    volume: str,
    pitch: str,
) -> None:
    import edge_tts  # imported lazily so tests need no network stack

    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume, pitch=pitch)
    await communicate.save(str(out_path))


def synthesize(
    text: str,
    out_path: str | Path,
    *,
    voice: str = DEFAULT_VOICE,
    rate: str = DEFAULT_RATE,
    volume: str = DEFAULT_VOLUME,
    pitch: str = DEFAULT_PITCH,
    retries: int = 2,
    retry_delay: float = 2.0,
) -> Path:
    """Synthesise ``text`` into ``out_path`` (mp3) and return the path.

    Retries ``retries`` times with a growing delay; raises :class:`TTSError`
    when every attempt fails or the produced file is empty.
    """
    text = (text or "").strip()
    if not text:
        raise TTSError("synthesize() needs non-empty text")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    last_error: Optional[BaseException] = None
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            _run_coroutine(
                _synthesize_async(
                    text, out_path, voice=voice, rate=rate, volume=volume, pitch=pitch
                )
            )
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
            last_error = TTSError(f"empty audio file: {out_path}")
        except Exception as exc:  # noqa: BLE001 - retried below
            last_error = exc
        if attempt + 1 < attempts:
            time.sleep(retry_delay * (attempt + 1))

    raise TTSError(
        f"edge-tts failed for voice={voice!r} after {attempts} attempt(s): {last_error}"
    ) from last_error


def synthesize_scenes(
    texts: Sequence[tuple[str, Path]],
    *,
    voice: str = DEFAULT_VOICE,
    rate: str = DEFAULT_RATE,
    retries: int = 2,
    progress: Optional[callable] = None,
) -> list[Path]:
    """Synthesise ``(scene_id, text, out_path)`` items one after another."""
    produced: list[Path] = []
    for index, item in enumerate(texts, start=1):
        scene_id, text, out_path = item  # type: ignore[misc]
        if progress:
            progress(index, len(texts), scene_id)
        produced.append(
            synthesize(text, out_path, voice=voice, rate=rate, retries=retries)
        )
    return produced


def ffmpeg_executable() -> str:
    """Return an ffmpeg binary: env override, imageio-ffmpeg, or ``$PATH``."""
    import os

    override = os.environ.get("KR_SHORTS_FFMPEG")
    if override and Path(override).exists():
        return override
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - fall back to a system binary
        found = shutil.which("ffmpeg")
        if found:
            return found
    raise TTSError(
        "ffmpeg not found. Install it with 'pip install imageio-ffmpeg' "
        "or set KR_SHORTS_FFMPEG=/path/to/ffmpeg"
    )


def normalize_sentence_audio(
    source: str | Path,
    destination: Optional[str | Path] = None,
    *,
    threshold_db: float = -40.0,
    pad_ms: int = 150,
    gain_db: float = 0.0,
) -> Path:
    """Trim leading/trailing silence and add ``pad_ms`` of padding.

    Uses ffmpeg's ``silenceremove`` on both ends (the tail via ``areverse``)
    and returns the path of the normalised file (same file when
    ``destination`` is omitted — the name then gets a ``.trim`` suffix).
    """
    source = Path(source)
    if not source.exists():
        raise TTSError(f"audio file not found: {source}")
    if destination is None:
        destination = source.with_name(f"{source.stem}.trim{source.suffix}")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    threshold = f"{threshold_db:g}dB"
    pad = max(0, pad_ms) / 1000.0
    filters = [
        f"silenceremove=start_periods=1:start_duration=0:start_threshold={threshold}:detection=peak",
        "areverse",
        f"silenceremove=start_periods=1:start_duration=0:start_threshold={threshold}:detection=peak",
        "areverse",
    ]
    if gain_db:
        filters.append(f"volume={gain_db:g}dB")
    if pad:
        filters.append(f"adelay={int(pad * 1000)}:all=1")
        filters.append(f"apad=pad_dur={pad:.3f}")

    cmd = [
        ffmpeg_executable(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-af",
        ",".join(filters),
        "-ar",
        "48000",
        "-ac",
        "2",
        str(destination),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise TTSError(
            "ffmpeg silence trim failed:\n" + (proc.stderr or "").strip()[-1200:]
        )
    return destination
