"""ffmpeg based video assembly with safe transitions and BGM mixing.

Why not ``xfade``? ``xfade`` needs both clips decoded and re-encoded in one
filter graph and fails in confusing ways when a clip is one frame short or
when audio is concatenated separately. This kit instead renders every scene
as its own clip with a short ``fade in`` / ``fade out`` and joins them with
the concat demuxer. The result is deterministic, stream-copy fast, and a
broken scene can be re-rendered alone.

Both presets are produced at 1080 px wide: ``9:16`` (1080x1920) for Shorts,
Reels and TikTok, ``4:5`` (1080x1350) for Instagram feed video.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .subtitle import RATIO_SIZES
from .tts import ffmpeg_executable

__all__ = [
    "RATIO_PRESETS",
    "RenderError",
    "RenderScene",
    "BuildResult",
    "ffmpeg_bin",
    "probe_duration",
    "scene_duration",
    "render_scene_clip",
    "concat_video",
    "pad_audio",
    "concat_audio",
    "mux",
    "build_video",
    "dry_run_report",
]

#: Both presets are 1080 px wide; kept as a dict for callers that iterate.
RATIO_PRESETS = dict(RATIO_SIZES)

DEFAULT_FPS = 30
DEFAULT_FADE = 0.4
DEFAULT_TAIL_PAD = 0.35
DEFAULT_BGM_VOLUME = 0.13

#: Length of a scene that has neither ``duration`` nor narration audio.
DEFAULT_SCENE_DURATION = 3.0
#: Shortest clip this kit renders, so a fade in + fade out still fits.
MIN_SCENE_DURATION = 0.6


class RenderError(RuntimeError):
    """Raised when ffmpeg could not produce a clip or the final video."""


@dataclass
class RenderScene:
    """One image + one narration file = one clip."""

    image: Path
    audio: Optional[Path] = None
    duration: Optional[float] = None
    overlay: Optional[Path] = None
    label: str = ""

    def __post_init__(self) -> None:
        self.image = Path(self.image)
        if self.audio is not None:
            self.audio = Path(self.audio)
        if self.overlay is not None:
            self.overlay = Path(self.overlay)


@dataclass
class BuildResult:
    output: Path
    duration: float
    width: int
    height: int
    scene_count: int
    clips: list[Path] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "output": str(self.output),
            "duration": round(self.duration, 3),
            "width": self.width,
            "height": self.height,
            "scene_count": self.scene_count,
            "clips": [str(clip) for clip in self.clips],
        }


def ffmpeg_bin() -> str:
    """Path to the ffmpeg binary (imageio-ffmpeg wheel first, then ``$PATH``)."""
    try:
        return ffmpeg_executable()
    except Exception as exc:  # noqa: BLE001
        raise RenderError(str(exc)) from exc


def _run(cmd: Sequence[str], *, timeout: int = 1800) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-12:]
        raise RenderError(
            "ffmpeg failed (exit {code}): {cmd}\n{tail}".format(
                code=proc.returncode, cmd=" ".join(cmd[:6]) + " ...", tail="\n".join(tail)
            )
        )
    return proc


def probe_duration(path: str | Path) -> float:
    """Duration of a media file in seconds, read from ffmpeg's banner."""
    path = Path(path)
    if not path.exists():
        raise RenderError(f"media file not found: {path}")
    proc = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if not match:
        raise RenderError(f"could not read duration of {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def scene_duration(
    scene: RenderScene,
    *,
    tail_pad: float = DEFAULT_TAIL_PAD,
    default: float = DEFAULT_SCENE_DURATION,
) -> float:
    """Length of one scene clip in seconds.

    Uses the scene's explicit ``duration`` first, then the length of its
    narration audio plus ``tail_pad``, and ``default`` when neither exists.
    Every clip is at least :data:`MIN_SCENE_DURATION` long.

    The caption exporter uses this same function so an ``.srt`` matches the
    rendered video instead of guessing its own timings.
    """
    duration = getattr(scene, "duration", None)
    audio = getattr(scene, "audio", None)
    if duration:
        value = float(duration)
    elif audio is not None and Path(audio).exists():
        value = probe_duration(audio) + tail_pad
    else:
        value = default
    return max(MIN_SCENE_DURATION, round(value, 3))


def render_scene_clip(
    scene: RenderScene,
    out_path: str | Path,
    *,
    size: tuple[int, int],
    duration: float,
    fps: int = DEFAULT_FPS,
    fade: float = DEFAULT_FADE,
    crf: int = 20,
    preset: str = "veryfast",
) -> Path:
    """Render one still image into a clip with fade in/out (video only)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    width, height = size
    fade = max(0.0, min(fade, duration / 3.0))
    out_start = max(0.0, duration - fade)

    inputs = ["-loop", "1", "-i", str(scene.image)]
    graph: list[str] = [
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1[base]"
    ]
    last = "base"
    if scene.overlay is not None and Path(scene.overlay).exists():
        inputs += ["-i", str(scene.overlay)]
        graph.append(f"[1:v]scale={width}:{height},format=rgba[ov]")
        graph.append(f"[{last}][ov]overlay=0:0:format=auto[merged]")
        last = "merged"
    graph.append(
        f"[{last}]fade=t=in:st=0:d={fade:.3f},fade=t=out:st={out_start:.3f}:d={fade:.3f},"
        f"format=yuv420p[vout]"
    )

    cmd = [
        ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(graph),
        "-map",
        "[vout]",
        "-t",
        f"{duration:.3f}",
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    _run(cmd)
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RenderError(f"clip was not written: {out_path}")
    return out_path


def concat_video(clips: Sequence[str | Path], out_path: str | Path) -> Path:
    """Join clips with the concat demuxer (stream copy, no re-encode)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not clips:
        raise RenderError("concat_video() needs at least one clip")
    list_file = out_path.with_suffix(".txt")
    lines = []
    for clip in clips:
        path = Path(clip).resolve()
        lines.append("file '" + str(path).replace("'", "'\\''") + "'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _run(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    )
    return out_path


def pad_audio(
    audio: Optional[str | Path],
    out_path: str | Path,
    *,
    duration: float,
    sample_rate: int = 48000,
) -> Path:
    """Fit one narration file to exactly ``duration`` seconds of silence-padded stereo."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if audio is None or not Path(audio).exists():
        cmd = [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r={sample_rate}:cl=stereo",
            "-t",
            f"{duration:.3f}",
            "-c:a",
            "pcm_s16le",
            str(out_path),
        ]
    else:
        cmd = [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(audio),
            "-af",
            f"aresample={sample_rate},aformat=channel_layouts=stereo,"
            f"apad,atrim=0:{duration:.3f},asetpts=N/SR/TB",
            "-c:a",
            "pcm_s16le",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            str(out_path),
        ]
    _run(cmd)
    return out_path


def concat_audio(parts: Sequence[str | Path], out_path: str | Path, *, sample_rate: int = 48000) -> Path:
    """Concatenate narration parts (all padded to their scene length)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not parts:
        raise RenderError("concat_audio() needs at least one part")
    cmd: list[str] = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"]
    for part in parts:
        cmd += ["-i", str(part)]
    streams = "".join(f"[{index}:a]" for index in range(len(parts)))
    cmd += [
        "-filter_complex",
        f"{streams}concat=n={len(parts)}:v=0:a=1[aout]",
        "-map",
        "[aout]",
        "-c:a",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        str(out_path),
    ]
    _run(cmd)
    return out_path


def mux(
    video: str | Path,
    narration: str | Path,
    out_path: str | Path,
    *,
    bgm: Optional[str | Path] = None,
    bgm_volume: float = DEFAULT_BGM_VOLUME,
    duration: Optional[float] = None,
) -> Path:
    """Mux video with narration, optionally looping a quiet BGM bed under it."""
    video, narration, out_path = Path(video), Path(narration), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if duration is None:
        duration = probe_duration(video)
    fade_out_start = max(0.0, duration - 2.0)

    if bgm is None:
        cmd = [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video),
            "-i",
            str(narration),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    else:
        graph = (
            f"[1:a]atrim=0:{duration:.3f},asetpts=N/SR/TB[nar];"
            f"[2:a]volume={bgm_volume:.3f},afade=t=in:st=0:d=1.5,"
            f"afade=t=out:st={fade_out_start:.3f}:d=2,"
            f"atrim=0:{duration:.3f},asetpts=N/SR/TB[bg];"
            "[nar][bg]amix=inputs=2:duration=first:normalize=0:dropout_transition=0,"
            "alimiter=limit=0.95[aout]"
        )
        cmd = [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video),
            "-i",
            str(narration),
            "-stream_loop",
            "-1",
            "-i",
            str(bgm),
            "-filter_complex",
            graph,
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    _run(cmd)
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RenderError(f"output video was not written: {out_path}")
    return out_path


def build_video(
    scenes: Sequence[RenderScene],
    output: str | Path,
    *,
    ratio: str = "9:16",
    fps: int = DEFAULT_FPS,
    fade: float = DEFAULT_FADE,
    tail_pad: float = DEFAULT_TAIL_PAD,
    bgm: Optional[str | Path] = None,
    bgm_volume: float = DEFAULT_BGM_VOLUME,
    crf: int = 20,
    preset: str = "veryfast",
    temp_dir: Optional[str | Path] = None,
    keep_temp: bool = False,
    progress: Optional[callable] = None,
) -> BuildResult:
    """Render every scene, join the clips and mux narration + optional BGM."""
    if not scenes:
        raise RenderError("build_video() needs at least one scene")
    try:
        width, height = RATIO_SIZES[ratio]
    except KeyError as exc:
        raise RenderError(f"unknown ratio {ratio!r}; use one of {sorted(RATIO_SIZES)}") from exc

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    own_temp = temp_dir is None
    work = Path(temp_dir) if temp_dir else Path(tempfile.mkdtemp(prefix="kr-shorts-"))
    work.mkdir(parents=True, exist_ok=True)

    try:
        durations = [scene_duration(scene, tail_pad=tail_pad) for scene in scenes]
        total = round(sum(durations), 3)

        clips: list[Path] = []
        for index, (scene, duration) in enumerate(zip(scenes, durations), start=1):
            if not Path(scene.image).exists():
                raise RenderError(f"scene {index} image not found: {scene.image}")
            if progress:
                progress("clip", index, len(scenes))
            clips.append(
                render_scene_clip(
                    scene,
                    work / f"clip_{index:03d}.mp4",
                    size=(width, height),
                    duration=duration,
                    fps=fps,
                    fade=fade,
                    crf=crf,
                    preset=preset,
                )
            )

        if progress:
            progress("concat", len(scenes), len(scenes))
        joined = concat_video(clips, work / "video_silent.mp4")

        audio_parts: list[Path] = []
        for index, (scene, duration) in enumerate(zip(scenes, durations), start=1):
            audio_parts.append(
                pad_audio(scene.audio, work / f"audio_{index:03d}.wav", duration=duration)
            )
        narration = concat_audio(audio_parts, work / "narration.wav")

        if progress:
            progress("mux", len(scenes), len(scenes))
        mux(
            joined,
            narration,
            output,
            bgm=bgm,
            bgm_volume=bgm_volume,
            duration=total,
        )

        return BuildResult(
            output=output,
            duration=total,
            width=width,
            height=height,
            scene_count=len(scenes),
            clips=clips,
        )
    finally:
        if own_temp and not keep_temp:
            shutil.rmtree(work, ignore_errors=True)


def dry_run_report(
    scenes: Sequence[RenderScene],
    output: str | Path,
    *,
    ratio: str = "9:16",
    fps: int = DEFAULT_FPS,
    fade: float = DEFAULT_FADE,
    tail_pad: float = DEFAULT_TAIL_PAD,
    bgm: Optional[str | Path] = None,
    bgm_volume: float = DEFAULT_BGM_VOLUME,
) -> dict:
    """Plan a build without touching ffmpeg or the network (for ``--dry-run``)."""
    width, height = RATIO_SIZES.get(ratio, (0, 0))
    plan: list[dict] = []
    total = 0.0
    for index, scene in enumerate(scenes, start=1):
        missing = [str(path) for path in (scene.image, scene.overlay) if path and not Path(path).exists()]
        if scene.audio is not None and not Path(scene.audio).exists():
            missing.append(str(scene.audio))
        duration = scene_duration(scene, tail_pad=tail_pad)
        total += duration
        plan.append(
            {
                "index": index,
                "label": scene.label,
                "image": str(scene.image),
                "audio": str(scene.audio) if scene.audio else None,
                "overlay": str(scene.overlay) if scene.overlay else None,
                "duration": round(duration, 3),
                "missing": missing,
            }
        )
    return {
        "output": str(output),
        "ratio": ratio,
        "size": [width, height],
        "fps": fps,
        "fade": fade,
        "tail_pad": tail_pad,
        "bgm": str(bgm) if bgm else None,
        "bgm_volume": bgm_volume,
        "total_duration": round(total, 3),
        "scene_count": len(scenes),
        "scenes": plan,
        "steps": [
            "render_scene_clip x {n} (scale/crop to {w}x{h}, fade in/out, libx264)".format(
                n=len(scenes), w=width, h=height
            ),
            "concat_video (concat demuxer, stream copy)",
            "pad_audio x {n} + concat_audio".format(n=len(scenes)),
            "mux (AAC 192k" + (", BGM {} at {:.0%})".format(bgm, bgm_volume) if bgm else ")"),
        ],
    }
