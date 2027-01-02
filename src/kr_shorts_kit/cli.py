"""``kr-shorts`` command line interface.

    kr-shorts build script.json -o out.mp4 --ratio 9:16 --bgm bgm.mp3
    kr-shorts build script.json --dry-run          # plan only, no TTS/ffmpeg
    kr-shorts build script.json --captions out.srt # video + exact-sync captions
    kr-shorts subtitles script.json -o out.srt     # SRT/VTT captions for upload
    kr-shorts lint script.json                     # check the script before rendering
    kr-shorts report script.json                   # single-file HTML preflight report
    kr-shorts preview script.json --scene 1        # still frame with the subtitle
    kr-shorts check-font                           # is a Hangul font installed?

Exit codes: ``0`` success, ``1`` lint/report found problems, ``2`` bad
script/arguments, ``3`` narration (TTS) failure, ``4`` render failure.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .captions import (
    CUE_FORMATS,
    CaptionScene,
    build_cues,
    detect_cue_format,
    resolve_caption_output,
    write_captions,
)
from .lint import DEFAULT_CAPTION_WIDTH, DEFAULT_MAX_CAPTION_LINES, lint_script
from .preview import PREVIEW_EXTENSIONS, PreviewError, save_preview
from .render import (
    DEFAULT_BGM_VOLUME,
    DEFAULT_FADE,
    DEFAULT_FPS,
    DEFAULT_TAIL_PAD,
    RATIO_PRESETS,
    RenderError,
    RenderScene,
    build_video,
    dry_run_report,
    ffmpeg_bin,
    scene_duration,
)
from .report import DEFAULT_REPORT_PATH, collect_report, write_report_html
from .script import (
    RATE_PATTERN,
    VOICE_PATTERN,
    Script,
    ScriptError,
    find_narration,
    load_script,
)
from .subtitle import RATIO_SIZES, SUBTITLE_POSITIONS, find_korean_font, render_overlay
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
        help=f"BGM volume 0-1 (default: from script.json, else {DEFAULT_BGM_VOLUME})",
    )
    build.add_argument("--voice", help=f"edge-tts voice (default: {DEFAULT_VOICE})")
    # argparse formats help strings with ``%``, so literal percent signs double.
    _rate_default = DEFAULT_RATE.replace("%", "%%")
    build.add_argument(
        "--rate", help=f"edge-tts speaking rate, e.g. -7%% (default: {_rate_default})"
    )
    build.add_argument(
        "--fps", type=int, help=f"frame rate (default: from script.json, else {DEFAULT_FPS})"
    )
    build.add_argument(
        "--fade",
        type=float,
        help=f"fade in/out seconds per clip (default: from script.json, else {DEFAULT_FADE})",
    )
    build.add_argument(
        "--captions",
        type=Path,
        metavar="PATH",
        help="also write SRT/VTT captions on this build's exact timeline "
        "(a .srt/.vtt file, or a folder for <title>.<format>)",
    )
    build.add_argument(
        "--captions-format",
        choices=list(CUE_FORMATS),
        help="caption format when --captions has no .srt/.vtt suffix",
    )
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
        "--subtitle-position",
        choices=list(SUBTITLE_POSITIONS),
        help="override subtitle position for every scene (top/center/bottom)",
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
        # str rather than Path: Path() drops a trailing slash, which is how a
        # folder that does not exist yet is told apart from a file name.
        type=str,
        help="output .srt/.vtt file, or a folder (existing or ending in /) for "
        "<title>.<format> (default: output/<title>.srt)",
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
    captions.add_argument(
        "--json",
        action="store_true",
        help="print the written path, format and cue list as JSON",
    )
    captions.add_argument("-q", "--quiet", action="store_true", help="only print the output path")

    check = sub.add_parser("check-font", help="check ffmpeg and Korean font availability")
    check.add_argument("--font", type=Path, help="test this font file instead of auto-detection")
    check.add_argument("--json", action="store_true", help="print the result as JSON")

    lint = sub.add_parser(
        "lint",
        help="check a script.json before rendering (dropped characters, ids, captions, files)",
    )
    lint.add_argument("script", type=Path, help="path to script.json")
    lint.add_argument(
        "--audio-dir",
        type=Path,
        help="also check that every scene has <id>.mp3/.wav/.m4a here",
    )
    lint.add_argument(
        "--caption-width",
        type=float,
        metavar="N",
        help="Hangul characters per caption line before wrapping is advised "
        f"(default: {DEFAULT_CAPTION_WIDTH})",
    )
    lint.add_argument(
        "--max-caption-lines",
        type=int,
        metavar="N",
        help="wrapped lines allowed before a subtitle is too long "
        f"(default: {DEFAULT_MAX_CAPTION_LINES})",
    )
    lint.add_argument(
        "--no-files", action="store_true", help="skip the image/overlay/bgm existence checks"
    )
    lint.add_argument("--strict", action="store_true", help="exit 1 on warnings too (for CI)")
    lint.add_argument("--json", action="store_true", help="print the report as JSON")

    rep = sub.add_parser(
        "report",
        help="write a single-file HTML preflight report (frames, safe zones, issues)",
    )
    rep.add_argument("script", type=Path, help="path to script.json")
    rep.add_argument(
        "-o",
        "--output",
        type=Path,
        help=f"output .html file or folder (default: {DEFAULT_REPORT_PATH})",
    )
    rep.add_argument("--title", help="override the report heading (default: script title)")
    rep.add_argument(
        "--audio-dir",
        type=Path,
        help="measure narration <id>.mp3/.wav/.m4a in this folder for the timeline",
    )
    rep.add_argument(
        "--caption-width",
        type=float,
        metavar="N",
        help="Hangul characters per caption line for the lint rule "
        f"(default: {DEFAULT_CAPTION_WIDTH})",
    )
    rep.add_argument(
        "--max-caption-lines",
        type=int,
        metavar="N",
        help=f"wrapped lines allowed before a subtitle is too long (default: {DEFAULT_MAX_CAPTION_LINES})",
    )
    rep.add_argument(
        "--no-files", action="store_true", help="skip the image/overlay/bgm existence checks"
    )
    rep.add_argument("--strict", action="store_true", help="exit 1 on warnings too (for CI)")
    rep.add_argument("--json", action="store_true", help="print the report summary as JSON")

    preview = sub.add_parser(
        "preview",
        help="render still frames (image + subtitle) without ffmpeg or TTS",
    )
    preview.add_argument("script", type=Path, help="path to script.json")
    preview.add_argument(
        "-o",
        "--output",
        type=Path,
        help="an image file (.png/.jpg, one scene) or a folder (default: output/previews/)",
    )
    preview.add_argument(
        "--scene",
        type=int,
        metavar="N",
        help="1-based scene number to preview (default: every scene)",
    )
    preview.add_argument(
        "--ratio",
        choices=sorted(RATIO_SIZES),
        help="canvas preset (default: from script.json, else 9:16)",
    )
    preview.add_argument("--font", type=Path, help="path to a Korean .ttf/.otf for subtitles")
    preview.add_argument(
        "--no-subtitles", action="store_true", help="do not draw the subtitle overlay"
    )
    preview.add_argument(
        "--subtitle-position",
        choices=list(SUBTITLE_POSITIONS),
        help="override subtitle position for every scene (top/center/bottom)",
    )
    preview.add_argument("--json", action="store_true", help="print the written paths as JSON")
    preview.add_argument("-q", "--quiet", action="store_true", help="only print the written paths")

    return parser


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
        elif subtitles and scene.subtitle and scene.text:
            overlay_path = work_dir / f"overlay_{index:03d}.png"
            render_overlay(
                scene.text,
                ratio=script.ratio,
                badge=scene.badge,
                font_path=font,
                position=scene.subtitle_position or script.subtitle_position,
            ).save(overlay_path)

        audio_path: Optional[Path] = None
        if audio_dir is not None:
            audio_path = find_narration(scene.id, audio_dir)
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


def _caption_scenes(script: Script, scenes: Sequence[RenderScene]) -> list[CaptionScene]:
    """Caption cues on the exact timeline ``build_video`` is rendering.

    ``scenes`` are the render scenes earlier in ``build`` — their narration
    files are already trimmed, so ``scene_duration`` here gives the same
    numbers the rendered clips get instead of falling back to the 3 s default.
    """
    return [
        CaptionScene(
            text=source.text,
            duration=scene_duration(rendered, tail_pad=script.tail_pad),
            subtitle=source.subtitle,
            label=source.id,
        )
        for source, rendered in zip(script.scenes, scenes)
    ]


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
    if args.subtitle_position:
        # An explicit flag wins over both the top-level and per-scene values,
        # so a caption can be tested at the top without editing the script.
        script.subtitle_position = args.subtitle_position
        for scene in script.scenes:
            scene.subtitle_position = None

    # Script values are the defaults; a flag only wins when it was given.
    fps = args.fps if args.fps is not None else script.fps
    fade = args.fade if args.fade is not None else script.fade
    bgm_volume = args.bgm_volume if args.bgm_volume is not None else script.bgm_volume
    voice = args.voice or script.voice
    rate = args.rate or script.rate

    if fps <= 0:
        _eprint("[error] --fps must be a positive frame rate")
        return 2
    if not math.isfinite(fade) or fade < 0:
        _eprint("[error] --fade must be zero or a positive number of seconds")
        return 2
    if not math.isfinite(bgm_volume) or not 0 <= bgm_volume <= 1:
        _eprint("[error] --bgm-volume must be between 0 and 1")
        return 2
    if not VOICE_PATTERN.fullmatch(voice):
        _eprint(
            f"[error] --voice is not an edge-tts voice name like 'ko-KR-SunHiNeural': {voice!r}"
        )
        return 2
    if not RATE_PATTERN.fullmatch(rate):
        _eprint(f"[error] --rate must look like '+0%' or '-7%', not {rate!r}")
        return 2

    caption_path: Optional[Path] = None
    caption_format: Optional[str] = None
    if args.captions is None and args.captions_format:
        _eprint("[error] --captions-format needs --captions PATH")
        return 2
    if args.captions is not None:
        try:
            caption_path, caption_format = resolve_caption_output(
                args.captions, script.slug, format=args.captions_format
            )
        except ValueError as exc:
            _eprint(f"[error] {exc}")
            return 2
        if not any(scene.subtitle and scene.text.strip() for scene in script.scenes):
            _eprint("[error] nothing to caption: every scene is hidden or has empty text")
            return 2

    output = args.output
    if output is None:
        output = Path("output") / f"{script.slug}_{script.ratio.replace(':', 'x')}.mp4"
    if output.suffix.lower() != ".mp4":
        output = output.with_suffix(".mp4")

    if args.dry_run:
        scenes = [
            RenderScene(
                image=scene.image,
                audio=find_narration(scene.id, args.audio_dir) if args.audio_dir else None,
                duration=scene.duration,
                overlay=scene.overlay,
                label=scene.id,
            )
            for scene in script.scenes
        ]
        try:
            report = dry_run_report(
                scenes,
                output,
                ratio=script.ratio,
                fps=fps,
                fade=fade,
                tail_pad=script.tail_pad,
                bgm=script.bgm,
                bgm_volume=bgm_volume,
            )
        except RenderError as exc:  # e.g. --audio-dir points at an unreadable file
            _eprint(f"[error] {exc}")
            return 4
        report.update(
            {
                "script": str(script.path),
                "title": script.title,
                "voice": voice,
                "rate": rate,
                "subtitles": not args.no_subtitles,
                "subtitle_position": script.subtitle_position,
                "tts": args.audio_dir is None,
            }
        )
        if args.audio_dir is not None:
            report["missing_narration"] = [
                scene.id
                for scene in script.scenes
                if find_narration(scene.id, args.audio_dir) is None
            ]
        if caption_path is not None:
            report["captions"] = {
                "path": str(caption_path),
                "format": caption_format,
                "include_hidden": False,
            }
        if args.quiet:
            print(json.dumps(report, ensure_ascii=False))
        else:
            print(f"[plan] {script.title or script.path.name}")
            print(
                f"[plan] {len(script.scenes)} scenes, {report['total_duration']}s, "
                f"{report['size'][0]}x{report['size'][1]} @ {fps}fps"
            )
            if report.get("missing_narration"):
                print(
                    "[plan] missing narration: " + ", ".join(report["missing_narration"])
                )
            if caption_path is not None:
                print(f"[plan] captions: {caption_path} ({caption_format})")
            for scene in report["scenes"]:
                missing = f"  (missing: {', '.join(scene['missing'])})" if scene["missing"] else ""
                print(f"  #{scene['index']:02d} {scene['duration']}s {scene['image']}{missing}")
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    work_dir = args.keep_audio or Path(tempfile.mkdtemp(prefix="kr-shorts-audio-"))
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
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
        except ScriptError as exc:
            # A missing --audio-dir narration file is an input problem, not a
            # TTS failure: report it with the other bad-script errors (exit 2).
            _eprint(f"[error] {exc}")
            return 2
        except TTSError as exc:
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
                fps=fps,
                fade=fade,
                tail_pad=script.tail_pad,
                bgm=script.bgm,
                bgm_volume=bgm_volume,
                keep_temp=args.keep_temp,
                progress=progress,
            )
        except Exception as exc:  # noqa: BLE001 - ffmpeg failure
            _eprint(f"[error] {type(exc).__name__}: {exc}")
            return 4

        if args.quiet:
            print(result.output)
        else:
            print(
                f"done: {result.output}  ({result.width}x{result.height}, "
                f"{result.duration:.1f}s, {result.scene_count} scenes)"
            )

        if caption_path is not None:
            cues = build_cues(_caption_scenes(script, scenes), tail_pad=script.tail_pad)
            try:
                written = write_captions(cues, caption_path, format=caption_format)
            except (OSError, ValueError) as exc:
                _eprint(f"[error] could not write captions: {exc}")
                _eprint(f"[hint] the video was written: {result.output}")
                return 4
            if not args.quiet:
                total = cues[-1].end if cues else 0.0
                print(f"captions: {written}  ({len(cues)} cues, {total:.1f}s, {caption_format})")
        return 0
    finally:
        # Also clean up when _render_scenes fails (missing --audio-dir file,
        # TTS error): the temporary folder used to leak on those exits.
        if args.keep_audio is None:
            shutil.rmtree(work_dir, ignore_errors=True)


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
    raw_output = args.output
    if fmt is None:
        fmt = (detect_cue_format(raw_output) if raw_output else None) or "srt"
    if raw_output is None:
        output = Path("output") / f"{script.slug}.{fmt}"
    else:
        output_path = Path(raw_output)
        if output_path.is_dir() or raw_output.endswith(("/", os.sep)):
            # A folder (existing, or written with a trailing slash) gets
            # <folder>/<title>.<format>, the same rule as build --captions. It
            # used to become "folder.srt" next to the folder instead of inside it.
            output = output_path / f"{script.slug}.{fmt}"
        else:
            output = output_path
            if output.suffix.lower() != f".{fmt}":
                output = output.with_suffix(f".{fmt}")

    scenes = [
        CaptionScene(
            text=scene.text,
            duration=scene.duration,
            audio=find_narration(scene.id, args.audio_dir) if args.audio_dir else None,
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
    try:
        cues = build_cues(
            scenes,
            tail_pad=script.tail_pad,
            wrap=args.wrap,
            include_hidden=args.include_hidden,
        )
    except RenderError as exc:
        # A corrupt --audio-dir file used to escape as a traceback when a
        # scene without 'duration' needed its length.
        _eprint(f"[error] {exc}")
        return 4
    if not cues:
        _eprint("[error] nothing to caption: every scene is hidden or has empty text")
        return 2

    try:
        path = write_captions(cues, output, format=fmt)
    except (OSError, ValueError) as exc:
        _eprint(f"[error] {exc}")
        return 4

    if args.quiet and not args.json:
        print(path)
        return 0

    total = cues[-1].end
    guessed = [
        scene.label or f"scene {index}"
        for index, scene in enumerate(scenes, start=1)
        if (scene.subtitle or args.include_hidden)
        and not scene.duration
        and scene.audio is None
        and scene.text.strip()
    ]
    if args.json:
        print(
            json.dumps(
                {
                    "path": str(path),
                    "format": fmt,
                    "title": script.title,
                    "cue_count": len(cues),
                    "duration": total,
                    "wrap": args.wrap,
                    "include_hidden": args.include_hidden,
                    "cues": [
                        {
                            "index": cue.index,
                            "start": cue.start,
                            "end": cue.end,
                            "text": cue.text,
                        }
                        for cue in cues
                    ],
                    "guessed": guessed,
                    "missing_audio": missing_audio,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"captions: {path}  ({len(cues)} cues, {total:.1f}s, {fmt})")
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


def _cmd_lint(args: argparse.Namespace) -> int:
    caption_width = (
        args.caption_width if args.caption_width is not None else DEFAULT_CAPTION_WIDTH
    )
    max_caption_lines = (
        args.max_caption_lines
        if args.max_caption_lines is not None
        else DEFAULT_MAX_CAPTION_LINES
    )
    try:
        report = lint_script(
            args.script,
            check_files=not args.no_files,
            audio_dir=args.audio_dir,
            caption_width=caption_width,
            max_caption_lines=max_caption_lines,
        )
    except ScriptError as exc:
        _eprint(f"[error] {exc}")
        return 2
    except ValueError as exc:  # bad --caption-width / --max-caption-lines
        _eprint(f"[error] {exc}")
        return 2

    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"lint: {report.path}  ({report.title or report.path.name}, {report.ratio})")
        print(
            f"  {report.scene_count} scenes, {report.cue_count} cues, "
            f"~{report.estimated_duration:.1f}s"
        )
        for issue in report.issues:
            print(f"  {issue.format()}")
        if not report.issues:
            print("  no issues")
        else:
            print(f"  {len(report.errors)} error(s), {len(report.warnings)} warning(s)")

    if report.errors:
        return 1
    if args.strict and report.warnings:
        return 1
    return 0


def _safe_component(text: str, fallback: str) -> str:
    """File-name-safe piece of a scene id (keeps Hangul, letters, digits, _-)."""
    cleaned = "".join(ch for ch in text if ch.isalnum() or ch in "_-")
    return cleaned or fallback


def _cmd_preview(args: argparse.Namespace) -> int:
    try:
        script = load_script(args.script)
    except ScriptError as exc:
        _eprint(f"[error] {exc}")
        return 2

    ratio = args.ratio or script.ratio
    total = len(script.scenes)
    if args.scene is not None:
        if not 1 <= args.scene <= total:
            _eprint(f"[error] --scene {args.scene} is out of range (this script has {total} scene(s))")
            return 2
        indexes = [args.scene]
    else:
        indexes = list(range(1, total + 1))

    output = args.output
    targets: list[tuple[int, Path]] = []
    if output is not None and not output.is_dir() and output.suffix.lower() in PREVIEW_EXTENSIONS:
        if len(indexes) != 1:
            _eprint(
                "[error] -o PATH ending in an image suffix writes one scene; "
                "pass --scene N or a folder path"
            )
            return 2
        targets = [(indexes[0], output)]
    else:
        if output is not None and output.suffix and not output.is_dir():
            _eprint(
                f"[error] unsupported preview extension {output.suffix!r}; "
                "use .png/.jpg/.jpeg or a folder path without a suffix"
            )
            return 2
        folder = output if output is not None else Path("output") / "previews"
        used_targets: set[Path] = set()
        for index in indexes:
            scene = script.scenes[index - 1]
            name = _safe_component(scene.id, f"{index:02d}")
            target = folder / f"{script.slug}_{name}.png"
            if target in used_targets:
                # Duplicate scene ids (lint's duplicate-id) used to write the
                # same file twice and silently overwrite the earlier scene.
                target = folder / f"{script.slug}_{name}_{index}.png"
            used_targets.add(target)
            targets.append((index, target))

    width, height = RATIO_SIZES[ratio]
    position_override = args.subtitle_position
    for index, _ in targets:
        image = script.scenes[index - 1].image
        # A still preview needs the image only; a missing bgm/overlay does not
        # stop it (build checks those).
        if not image.exists():
            _eprint(f"[error] {script.path}: scene {index} image not found: {image}")
            return 2
    written: list[dict] = []
    try:
        for index, path in targets:
            scene = script.scenes[index - 1]
            save_preview(
                scene,
                path,
                ratio=ratio,
                font_path=args.font,
                subtitles=not args.no_subtitles,
                position=position_override
                or scene.subtitle_position
                or script.subtitle_position,
            )
            written.append({"scene": index, "id": scene.id, "path": str(path)})
    except (PreviewError, OSError) as exc:
        _eprint(f"[error] {exc}")
        return 4

    if args.json:
        print(
            json.dumps(
                {
                    "ratio": ratio,
                    "size": [width, height],
                    "previews": written,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.quiet:
        for item in written:
            print(item["path"])
    else:
        for item in written:
            print(
                f"preview: {item['path']}  (scene {item['scene']} ({item['id']}), {width}x{height})"
            )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    caption_width = (
        args.caption_width if args.caption_width is not None else DEFAULT_CAPTION_WIDTH
    )
    max_caption_lines = (
        args.max_caption_lines
        if args.max_caption_lines is not None
        else DEFAULT_MAX_CAPTION_LINES
    )
    try:
        data = collect_report(
            args.script,
            check_files=not args.no_files,
            audio_dir=args.audio_dir,
            caption_width=caption_width,
            max_caption_lines=max_caption_lines,
        )
    except ScriptError as exc:
        _eprint(f"[error] {exc}")
        return 2
    except ValueError as exc:  # bad --caption-width / --max-caption-lines
        _eprint(f"[error] {exc}")
        return 2

    output = args.output
    if output is None:
        output = Path(DEFAULT_REPORT_PATH)
    elif output.is_dir():
        output = output / "report.html"
    elif output.suffix.lower() not in (".html", ".htm"):
        output = output.with_suffix(".html")

    try:
        written = write_report_html(data, output, title=args.title)
    except OSError as exc:
        _eprint(f"[error] could not write report: {exc}")
        return 4

    if args.json:
        print(
            json.dumps(
                {
                    "path": str(written),
                    "ok": data["ok"],
                    "errors": data["errors"],
                    "warnings": data["warnings"],
                    "overlay_overflows": data["overlay_overflows"],
                    "scene_count": data["scene_count"],
                    "cue_count": data["cue_count"],
                    "estimated_duration": data["estimated_duration"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(
            f"report: {written}  ({data['scene_count']} scenes, "
            f"{data['errors']} error(s), {data['warnings']} warning(s), "
            f"{data['overlay_overflows']} overflow(s))"
        )

    if data["errors"]:
        return 1
    if args.strict and data["warnings"]:
        return 1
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
    if args.command == "lint":
        return _cmd_lint(args)
    if args.command == "report":
        return _cmd_report(args)
    if args.command == "preview":
        return _cmd_preview(args)
    if args.command == "check-font":
        return _cmd_check_font(args)
    parser.error(f"unknown command: {args.command}")  # pragma: no cover
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
