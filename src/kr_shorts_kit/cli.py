"""``kr-shorts`` command line interface.

    kr-shorts build script.json -o out.mp4 --ratio 9:16 --bgm bgm.mp3
    kr-shorts build script.json --dry-run          # plan only, no TTS/ffmpeg
    kr-shorts subtitles script.json -o out.srt     # SRT/VTT captions for upload
    kr-shorts check-font                           # is a Hangul font installed?

Exit codes: ``0`` success, ``2`` bad script/arguments, ``3`` narration (TTS)
failure, ``4`` render failure.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .captions import CUE_FORMATS, CaptionScene, build_cues, detect_cue_format, write_captions
from .render import (
    DEFAULT_BGM_VOLUME,
    DEFAULT_FADE,
    DEFAULT_FPS,
    DEFAULT_TAIL_PAD,
    RATIO_PRESETS,
    RenderScene,
    build_video,
    dry_run_report,
    ffmpeg_bin,
)
from .script import Script, ScriptError, load_script
from .subtitle import RATIO_SIZES, find_korean_font, render_overlay
from .tts import DEFAULT_RATE, DEFAULT_VOICE, TTSError, normalize_sentence_audio, synthesize

PROG = "kr-shorts"


def _eprint(*args, **kwargs) -> None:
    kwargs.setdefault("file", sys.stderr)
    print(*args, **kwargs)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Build Korean Shorts/Reels videos from a JSON script, images and edge-tts narration.",
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="render a video from script.json")
    build.add_argument("script", type=Path, help="path to script.json")
    build.add_argument("-o", "--output", type=Path, help="output .mp4 (default: output/<title>.mp4)")
    build.add_argument(
        "--ratio",
        choices=sorted(RATIO_SIZES),
        help="canvas preset (default: from script.json, else 9:16)",
    )
    build.add_argument("--bgm", type=Path, help="background music file (looped, mixed at --bgm-volume)")
    build.add_argument(
        "--bgm-volume",
        type=float,
        default=DEFAULT_BGM_VOLUME,
        help=f"BGM volume 0-1 (default: {DEFAULT_BGM_VOLUME})",
    )
    build.add_argument("--voice", help=f"edge-tts voice (default: {DEFAULT_VOICE})")
    build.add_argument("--rate", help=f"edge-tts speaking rate, e.g. -7%% (default: {DEFAULT_RATE})")
    build.add_argument("--fps", type=int, default=DEFAULT_FPS, help=f"frame rate (default: {DEFAULT_FPS})")
    build.add_argument("--fade", type=float, default=DEFAULT_FADE, help="fade in/out seconds per clip")
    build.add_argument(
        "--dry-run", action="store_true", help="print the build plan (JSON) without TTS or ffmpeg"
    )
    build.add_argument(
        "--audio-dir",
        type=Path,
        help="reuse existing narration (<scene id>.mp3/.wav) instead of calling edge-tts",
    )
    build.add_argument(
        "--no-subtitles", action="store_true", help="do not burn subtitle overlays into the video"
    )
    build.add_argument(
        "--no-trim", action="store_true", help="skip ffmpeg silence trimming of the narration"
    )
    build.add_argument("--font", type=Path, help="path to a Korean .ttf/.otf for subtitles")
    build.add_argument("--keep-audio", type=Path, help="keep narration/overlay files in this folder")
    build.add_argument("--keep-temp", action="store_true", help="keep intermediate clips for debugging")
    build.add_argument("-q", "--quiet", action="store_true", help="only print the result path")

    captions = sub.add_parser(
        "subtitles", help="export SRT/VTT captions that match the build timeline"
    )
    captions.add_argument("script", type=Path, help="path to script.json")
    captions.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output .srt/.vtt (default: output/<title>.srt)",
    )
    captions.add_argument(
        "--format",
        choices=list(CUE_FORMATS),
        help="caption format (default: from the output suffix, else srt)",
    )
    captions.add_argument(
        "--audio-dir",
        type=Path,
        help="reuse narration (<scene id>.mp3/.wav) so cue lengths match the audio",
    )
    captions.add_argument(
        "--wrap",
        type=int,
        metavar="N",
        help="wrap each cue at N Hangul characters per line",
    )
    captions.add_argument(
        "--include-hidden",
        action="store_true",
        help="also caption scenes marked 'subtitle': false",
    )
    captions.add_argument("-q", "--quiet", action="store_true", help="only print the output path")

    check = sub.add_parser("check-font", help="check ffmpeg and Korean font availability")
    check.add_argument("--font", type=Path, help="test this font file instead of auto-detection")
    check.add_argument("--json", action="store_true", help="print the result as JSON")

    return parser


def _audio_for(scene_id: str, audio_dir: Path) -> Optional[Path]:
    for suffix in (".mp3", ".wav", ".m4a"):
        candidate = audio_dir / f"{scene_id}{suffix}"
        if candidate.exists():
            return candidate
    return None


def _render_scenes(
    script: Script,
    *,
    audio_dir: Optional[Path],
    work_dir: Path,
    subtitles: bool,
    trim: bool,
    font: Optional[Path],
    voice: str,
    rate: str,
    progress,
) -> list[RenderScene]:
    scenes: list[RenderScene] = []
    missing_audio: list[str] = []

    for index, scene in enumerate(script.scenes, start=1):
        overlay_path: Optional[Path] = None
        if scene.overlay is not None:
            overlay_path = scene.overlay
        elif subtitles and scene.text:
            overlay_path = work_dir / f"overlay_{index:03d}.png"
            render_overlay(
                scene.text,
                ratio=script.ratio,
                badge=scene.badge,
                font_path=font,
            ).save(overlay_path)

        audio_path: Optional[Path] = None
        if audio_dir is not None:
            audio_path = _audio_for(scene.id, audio_dir)
            if audio_path is None:
                missing_audio.append(scene.id)
        elif scene.spoken_text:
            if progress:
                _eprint(f"[tts] {index}/{len(script.scenes)} {scene.id}: {scene.spoken_text[:40]}...")
            raw = work_dir / f"tts_{index:03d}.mp3"
            audio_path = synthesize(scene.spoken_text, raw, voice=voice, rate=rate)
            if trim:
                audio_path = normalize_sentence_audio(
                    audio_path, work_dir / f"voice_{index:03d}.wav"
                )

        scenes.append(
            RenderScene(
                image=scene.image,
                audio=audio_path,
                duration=scene.duration,
                overlay=overlay_path,
                label=scene.id,
            )
        )

    if missing_audio:
        raise ScriptError(
            f"--audio-dir is missing narration for scene id(s): {', '.join(missing_audio)}"
        )
    return scenes


def _cmd_build(args: argparse.Namespace) -> int:
    try:
        script = load_script(args.script, require_images=not args.dry_run)
    except ScriptError as exc:
        _eprint(f"[error] {exc}")
        return 2

    if args.ratio:
        script.ratio = args.ratio
    if args.bgm:
        script.bgm = args.bgm
    if args.bgm_volume is not None:
        script.bgm_volume = args.bgm_volume
    voice = args.voice or script.voice
    rate = args.rate or script.rate

    output = args.output
    if output is None:
        output = Path("output") / f"{script.slug}_{script.ratio.replace(':', 'x')}.mp4"
    if output.suffix.lower() != ".mp4":
        output = output.with_suffix(".mp4")

    if args.dry_run:
        scenes = [
            RenderScene(
                image=scene.image,
                audio=_audio_for(scene.id, args.audio_dir) if args.audio_dir else None,
                duration=scene.duration,
                overlay=scene.overlay,
                label=scene.id,
            )
            for scene in script.scenes
        ]
        report = dry_run_report(
            scenes,
            output,
            ratio=script.ratio,
            fps=args.fps,
            fade=args.fade,
            tail_pad=script.tail_pad,
            bgm=script.bgm,
            bgm_volume=script.bgm_volume,
        )
        report.update(
            {
                "script": str(script.path),
                "title": script.title,
                "voice": voice,
                "rate": rate,
                "subtitles": not args.no_subtitles,
                "tts": args.audio_dir is None,
            }
        )
        if args.quiet:
            print(json.dumps(report, ensure_ascii=False))
        else:
            print(f"[plan] {script.title or script.path.name}")
            print(
                f"[plan] {len(script.scenes)} scenes, {report['total_duration']}s, "
                f"{report['size'][0]}x{report['size'][1]} @ {args.fps}fps"
            )
            for scene in report["scenes"]:
                missing = f"  (missing: {', '.join(scene['missing'])})" if scene["missing"] else ""
                print(f"  #{scene['index']:02d} {scene['duration']}s {scene['image']}{missing}")
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    work_dir = args.keep_audio or Path(tempfile.mkdtemp(prefix="kr-shorts-audio-"))
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        scenes = _render_scenes(
            script,
            audio_dir=args.audio_dir,
            work_dir=work_dir,
            subtitles=not args.no_subtitles,
            trim=not args.no_trim,
            font=args.font,
            voice=voice,
            rate=rate,
            progress=not args.quiet,
        )
    except (ScriptError, TTSError) as exc:
        _eprint(f"[error] {exc}")
        return 3
    except Exception as exc:  # noqa: BLE001 - surfaced as a render failure
        _eprint(f"[error] {type(exc).__name__}: {exc}")
        return 4

    def progress(stage: str, index: int, total: int) -> None:
        if not args.quiet:
            _eprint(f"[{stage}] {index}/{total}")

    try:
        result = build_video(
            scenes,
            output,
            ratio=script.ratio,
            fps=args.fps,
            fade=args.fade,
            tail_pad=script.tail_pad,
            bgm=script.bgm,
            bgm_volume=script.bgm_volume,
            keep_temp=args.keep_temp,
            progress=progress,
        )
    except Exception as exc:  # noqa: BLE001 - ffmpeg failure
        _eprint(f"[error] {type(exc).__name__}: {exc}")
        return 4
    finally:
        if args.keep_audio is None:
            shutil.rmtree(work_dir, ignore_errors=True)

    if args.quiet:
        print(result.output)
    else:
        print(
            f"done: {result.output}  ({result.width}x{result.height}, "
            f"{result.duration:.1f}s, {result.scene_count} scenes)"
        )
    return 0


def _cmd_subtitles(args: argparse.Namespace) -> int:
    try:
        script = load_script(args.script)
    except ScriptError as exc:
        _eprint(f"[error] {exc}")
        return 2

    if args.wrap is not None and args.wrap <= 0:
        _eprint("[error] --wrap must be a positive number of characters")
        return 2

    fmt = args.format
    if fmt is None:
        fmt = (detect_cue_format(args.output) if args.output else None) or "srt"
    output = args.output or Path("output") / f"{script.slug}.{fmt}"
    if output.suffix.lower() != f".{fmt}":
        output = output.with_suffix(f".{fmt}")

    scenes = [
        CaptionScene(
            text=scene.text,
            duration=scene.duration,
            audio=_audio_for(scene.id, args.audio_dir) if args.audio_dir else None,
            subtitle=scene.subtitle,
            label=scene.id,
        )
        for scene in script.scenes
    ]
    missing_audio = [
        scene.id
        for scene, caption in zip(script.scenes, scenes)
        if args.audio_dir and caption.audio is None
    ]
    cues = build_cues(
        scenes,
        tail_pad=script.tail_pad,
        wrap=args.wrap,
        include_hidden=args.include_hidden,
    )
    if not cues:
        _eprint("[error] nothing to caption: every scene is hidden or has empty text")
        return 2

    try:
        path = write_captions(cues, output, format=fmt)
    except (OSError, ValueError) as exc:
        _eprint(f"[error] {exc}")
        return 4

    if args.quiet:
        print(path)
        return 0

    total = cues[-1].end
    print(f"captions: {path}  ({len(cues)} cues, {total:.1f}s, {fmt})")
    guessed = [
        scene.label or f"scene {index}"
        for index, scene in enumerate(scenes, start=1)
        if (scene.subtitle or args.include_hidden)
        and not scene.duration
        and scene.audio is None
        and scene.text.strip()
    ]
    if guesses := len(guessed):
        _eprint(
            f"[hint] {guesses} scene(s) have no 'duration' and no narration audio "
            f"({', '.join(guessed[:4])}{'...' if guesses > 4 else ''}): "
            "their cues use the 3.0s default, so they may drift from the video. "
            "Add 'duration' or pass --audio-dir for exact sync."
        )
    if missing_audio:
        _eprint(
            f"[hint] --audio-dir has no narration for scene(s): {', '.join(missing_audio)} "
            "(their cue length comes from 'duration' or the 3.0s default)"
        )
    return 0


def _cmd_check_font(args: argparse.Namespace) -> int:
    font = Path(args.font) if args.font else find_korean_font()
    font_ok = bool(font and Path(font).exists())
    try:
        ffmpeg = ffmpeg_bin()
        ffmpeg_error = None
    except Exception as exc:  # noqa: BLE001
        ffmpeg, ffmpeg_error = None, str(exc)

    sample = "한글 자막 테스트"
    render_ok = False
    if font_ok:
        try:
            image = render_overlay(sample, font_path=font, size=(1080, 1920))
            render_ok = image.getbbox() is not None
        except Exception:  # noqa: BLE001
            render_ok = False

    info = {
        "python": sys.version.split()[0],
        "package": __version__,
        "ffmpeg": ffmpeg,
        "ffmpeg_error": ffmpeg_error,
        "font": str(font) if font else None,
        "font_found": font_ok,
        "overlay_render_ok": render_ok,
        "presets": {name: list(size) for name, size in RATIO_PRESETS.items()},
        "hint": None
        if font_ok
        else "Korean font not found. Install it with: sudo apt-get install fonts-nanum "
        "(Linux) / brew install --cask font-nanum-gothic (macOS).",
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"{PROG} {__version__} (Python {info['python']})")
        print(f"ffmpeg : {ffmpeg or 'NOT FOUND - ' + str(ffmpeg_error)}")
        print(f"font   : {font if font_ok else 'NOT FOUND'}")
        if info["hint"]:
            print(f"hint   : {info['hint']}")
        else:
            print("overlay: OK" if render_ok else "overlay: failed to render a sample")
        print("ratios : " + ", ".join(f"{name} ({w}x{h})" for name, (w, h) in RATIO_PRESETS.items()))
    return 0 if (font_ok and ffmpeg) else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "build":
        return _cmd_build(args)
    if args.command == "subtitles":
        return _cmd_subtitles(args)
    if args.command == "check-font":
        return _cmd_check_font(args)
    parser.error(f"unknown command: {args.command}")  # pragma: no cover
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
