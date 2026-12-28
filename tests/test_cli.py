"""Tests for ``kr-shorts build --dry-run`` and the CLI surface (no network)."""

from __future__ import annotations

import json

import pytest

from kr_shorts_kit import __version__, cli

SCENES = [
    {"id": "01", "text": "첫 번째 장면입니다.", "image": "images/01.jpg", "duration": 2.0},
    {"id": "02", "text": "두 번째 장면입니다.", "image": "images/02.jpg"},
]


def write_script(tmp_path, *, scenes=None, **overrides):
    data = {"title": "테스트 영상", "ratio": "9:16", "scenes": SCENES if scenes is None else scenes}
    data.update(overrides)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_help(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "build" in out and "check-font" in out and "usage: kr-shorts" in out


def test_build_help_lists_captions(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["build", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--captions" in out and "--captions-format" in out


def test_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_check_font_json(capsys):
    code = cli.main(["check-font", "--json"])
    assert code in (0, 1)
    data = json.loads(capsys.readouterr().out)
    assert data["presets"]["9:16"] == [1080, 1920]
    assert data["presets"]["4:5"] == [1080, 1350]
    assert "ffmpeg" in data and "font" in data


def test_check_font_missing_file(capsys):
    code = cli.main(["check-font", "--json", "--font", "/nonexistent/font.ttf"])
    assert code == 1
    data = json.loads(capsys.readouterr().out)
    assert data["font_found"] is False
    assert data["hint"]


def test_dry_run_quiet_prints_only_json(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(["build", str(script), "--dry-run", "--quiet"])
    assert code == 0
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["scene_count"] == 2
    assert report["size"] == [1080, 1920]
    assert report["tts"] is True
    assert report["scenes"][0]["duration"] == 2.0
    assert report["scenes"][0]["missing"] == [str(tmp_path / "images" / "01.jpg")]


def test_dry_run_human_plan_and_default_output(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(["build", str(script), "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "[plan]" in out
    report = json.loads(out[out.index("{") :])
    assert report["output"].endswith("테스트_영상_9x16.mp4")
    assert report["total_duration"] == pytest.approx(2.0 + 3.0)


def test_dry_run_cli_overrides(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(
        ["build", str(script), "--dry-run", "--quiet", "--ratio", "4:5", "--fps", "24"]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["size"] == [1080, 1350]
    assert report["fps"] == 24


def test_script_fps_fade_and_bgm_volume_are_used(tmp_path, capsys):
    # Regression: argparse defaults used to overwrite these script values.
    script = write_script(tmp_path, fps=24, fade=0.9, bgm_volume=0.3)
    assert cli.main(["build", str(script), "--dry-run", "--quiet"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["fps"] == 24
    assert report["fade"] == pytest.approx(0.9)
    assert report["bgm_volume"] == pytest.approx(0.3)


def test_flags_still_win_over_the_script(tmp_path, capsys):
    script = write_script(tmp_path, fps=24, fade=0.9, bgm_volume=0.3)
    code = cli.main(
        [
            "build", str(script), "--dry-run", "--quiet",
            "--fps", "25", "--fade", "0.2", "--bgm-volume", "0.5",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["fps"] == 25
    assert report["fade"] == pytest.approx(0.2)
    assert report["bgm_volume"] == pytest.approx(0.5)


def test_bgm_volume_out_of_range_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--bgm-volume", "1.4"]) == 2
    assert "--bgm-volume" in capsys.readouterr().err


def test_bgm_volume_from_the_script_is_validated(tmp_path, capsys):
    script = write_script(tmp_path, bgm_volume=2.0)
    assert cli.main(["build", str(script), "--dry-run"]) == 2
    assert "bgm_volume" in capsys.readouterr().err


def test_zero_fps_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--fps", "0"]) == 2
    assert "--fps" in capsys.readouterr().err


def test_negative_fade_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--fade", "-1"]) == 2
    assert "--fade" in capsys.readouterr().err


def test_bad_json_returns_2(tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    assert cli.main(["build", str(path), "--dry-run"]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_empty_scenes_returns_2(tmp_path, capsys):
    script = write_script(tmp_path, scenes=[])
    assert cli.main(["build", str(script), "--dry-run"]) == 2
    assert "scenes" in capsys.readouterr().err


def test_invalid_ratio_in_script_returns_2(tmp_path, capsys):
    script = write_script(tmp_path, ratio="1:1")
    assert cli.main(["build", str(script), "--dry-run"]) == 2
    assert "unsupported ratio" in capsys.readouterr().err


def test_missing_image_on_build_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script)]) == 2
    assert "image not found" in capsys.readouterr().err


def test_missing_script_returns_2(tmp_path, capsys):
    assert cli.main(["build", str(tmp_path / "nope.json"), "--dry-run"]) == 2
    assert "script not found" in capsys.readouterr().err


def test_unknown_command_exits(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["frobnicate"])
    assert excinfo.value.code != 0


def test_help_lists_lint(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0
    assert "lint" in capsys.readouterr().out


def test_lint_help(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["lint", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--strict" in out and "--audio-dir" in out and "--json" in out


def test_lint_clean_script_returns_0(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(["lint", str(script), "--no-files"])
    assert code == 0
    out = capsys.readouterr().out
    assert "2 scenes, 2 cues" in out
    assert "no issues" in out


def test_lint_missing_image_returns_1(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["lint", str(script)]) == 1
    out = capsys.readouterr().out
    assert "[error]" in out and "[missing-image]" in out
    assert "2 error(s), 0 warning(s)" in out


def test_lint_warning_returns_0_unless_strict(tmp_path, capsys):
    scenes = [dict(SCENES[0], text="오늘의 혜택 🔥 굿"), SCENES[1]]
    script = write_script(tmp_path, scenes=scenes)
    assert cli.main(["lint", str(script), "--no-files"]) == 0
    assert "[warning]" in capsys.readouterr().out
    assert cli.main(["lint", str(script), "--no-files", "--strict"]) == 1


def test_lint_json_report(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(["lint", str(script), "--json", "--no-files"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["scene_count"] == 2
    assert data["issues"] == []
    assert data["estimated_duration"] == pytest.approx(5.0)


def test_lint_missing_script_returns_2(tmp_path, capsys):
    assert cli.main(["lint", str(tmp_path / "nope.json")]) == 2
    assert "script not found" in capsys.readouterr().err


def test_lint_bad_caption_width_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["lint", str(script), "--no-files", "--caption-width", "0"]) == 2
    assert "caption_width" in capsys.readouterr().err


def test_lint_audio_dir_flag(tmp_path, capsys):
    script = write_script(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"")
    assert cli.main(["lint", str(script), "--no-files", "--audio-dir", str(audio)]) == 1
    assert "[missing-narration]" in capsys.readouterr().out


def test_build_rejects_zero_fps_from_the_script(tmp_path, capsys):
    script = write_script(tmp_path, fps=0)
    assert cli.main(["build", str(script), "--dry-run"]) == 2
    assert "'fps'" in capsys.readouterr().err


def test_build_rejects_quoted_subtitle_false(tmp_path, capsys):
    scenes = [dict(SCENES[0], subtitle="false"), SCENES[1]]
    assert cli.main(["build", str(write_script(tmp_path, scenes=scenes)), "--dry-run"]) == 2
    assert "subtitle" in capsys.readouterr().err


def write_images(tmp_path):
    folder = tmp_path / "images"
    folder.mkdir(exist_ok=True)
    for name in ("01", "02"):
        (folder / f"{name}.jpg").write_bytes(b"\xff\xd8\xff\xd9")


def test_render_scenes_skips_a_hidden_subtitle(tmp_path):
    # Regression: "subtitle": false was read and validated but _render_scenes
    # never checked it, so the burned caption still appeared on the clip.
    write_images(tmp_path)
    scenes = [dict(SCENES[0], subtitle=False), SCENES[1]]
    script = cli.load_script(write_script(tmp_path, scenes=scenes))
    audio = tmp_path / "vo"
    audio.mkdir()
    for name in ("01", "02"):
        (audio / f"{name}.mp3").write_bytes(b"")
    work = tmp_path / "work"
    work.mkdir()
    rendered = cli._render_scenes(
        script,
        audio_dir=audio,
        work_dir=work,
        subtitles=True,
        trim=False,
        font=None,
        voice="ko-KR-SunHiNeural",
        rate="-7%",
        progress=False,
    )
    assert rendered[0].overlay is None
    assert rendered[1].overlay is not None and rendered[1].overlay.exists()


def test_render_scenes_no_subtitles_flag_hides_every_caption(tmp_path):
    write_images(tmp_path)
    script = cli.load_script(write_script(tmp_path))
    audio = tmp_path / "vo"
    audio.mkdir()
    for name in ("01", "02"):
        (audio / f"{name}.mp3").write_bytes(b"")
    work = tmp_path / "work"
    work.mkdir()
    rendered = cli._render_scenes(
        script,
        audio_dir=audio,
        work_dir=work,
        subtitles=False,
        trim=False,
        font=None,
        voice="ko-KR-SunHiNeural",
        rate="-7%",
        progress=False,
    )
    assert [scene.overlay for scene in rendered] == [None, None]


def test_render_scenes_passes_subtitle_position(tmp_path, monkeypatch):
    write_images(tmp_path)
    scenes = [SCENES[0], dict(SCENES[1], subtitle_position="center")]
    script = cli.load_script(write_script(tmp_path, scenes=scenes, subtitle_position="top"))
    audio = tmp_path / "vo"
    audio.mkdir()
    for name in ("01", "02"):
        (audio / f"{name}.mp3").write_bytes(b"")
    work = tmp_path / "work"
    work.mkdir()
    positions = []
    real = cli.render_overlay

    def spy(text, **kwargs):
        positions.append(kwargs.get("position"))
        return real(text, **kwargs)

    monkeypatch.setattr(cli, "render_overlay", spy)
    cli._render_scenes(
        script,
        audio_dir=audio,
        work_dir=work,
        subtitles=True,
        trim=False,
        font=None,
        voice="ko-KR-SunHiNeural",
        rate="-7%",
        progress=False,
    )
    assert positions == ["top", "center"]


def test_dry_run_reports_subtitle_position(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--quiet"]) == 0
    assert json.loads(capsys.readouterr().out)["subtitle_position"] == "bottom"

    script = write_script(tmp_path, subtitle_position="top")
    assert cli.main(["build", str(script), "--dry-run", "--quiet"]) == 0
    assert json.loads(capsys.readouterr().out)["subtitle_position"] == "top"


def test_dry_run_lists_missing_audio_dir_narration(tmp_path, capsys, make_tone):
    script = write_script(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    make_tone(audio / "01.wav", seconds=1.0)

    assert cli.main(["build", str(script), "--dry-run", "--quiet", "--audio-dir", str(audio)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["missing_narration"] == ["02"]
    assert report["scenes"][0]["audio"].endswith("01.wav")

    assert cli.main(["build", str(script), "--dry-run", "--audio-dir", str(audio)]) == 0
    out = capsys.readouterr().out
    assert "[plan] missing narration: 02" in out

    # Without --audio-dir the key is absent, as before.
    assert cli.main(["build", str(script), "--dry-run", "--quiet"]) == 0
    assert "missing_narration" not in json.loads(capsys.readouterr().out)


def test_missing_audio_dir_narration_on_build_returns_2(tmp_path, capsys):
    write_images(tmp_path)
    script = write_script(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"")
    out = tmp_path / "out.mp4"
    code = cli.main(["build", str(script), "-o", str(out), "--audio-dir", str(audio)])
    assert code == 2
    assert "missing narration" in capsys.readouterr().err
    assert not out.exists()


def test_tts_failure_still_returns_3(tmp_path, capsys, monkeypatch):
    write_images(tmp_path)
    script = write_script(tmp_path)

    def boom(*args, **kwargs):
        raise cli.TTSError("network down")

    monkeypatch.setattr(cli, "synthesize", boom)
    code = cli.main(["build", str(script), "-o", str(tmp_path / "out.mp4")])
    assert code == 3
    assert "network down" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [["--fade", "nan"], ["--fade", "inf"], ["--bgm-volume", "nan"]],
)
def test_non_finite_float_flags_return_2(tmp_path, capsys, args):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", *args]) == 2
    assert "[error]" in capsys.readouterr().err


def test_bom_script_builds_dry_run(tmp_path, capsys):
    path = write_script(tmp_path)
    data = path.read_text(encoding="utf-8")
    path.write_text(data, encoding="utf-8-sig")
    assert cli.main(["build", str(path), "--dry-run", "--quiet"]) == 0
    assert json.loads(capsys.readouterr().out)["scene_count"] == 2


def test_dry_run_with_unreadable_audio_reports_error(tmp_path, capsys):
    # A corrupt narration file used to escape --dry-run as a traceback.
    # Scene 02 has no explicit duration, so the dry run has to probe its audio.
    script = write_script(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "02.mp3").write_bytes(b"not audio")
    code = cli.main(["build", str(script), "--dry-run", "--audio-dir", str(audio)])
    assert code == 4
    assert "[error]" in capsys.readouterr().err


def test_build_help_lists_subtitle_position(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["build", "--help"])
    assert excinfo.value.code == 0
    assert "--subtitle-position" in capsys.readouterr().out


def test_dry_run_subtitle_position_flag_overrides_the_script(tmp_path, capsys):
    script = write_script(tmp_path, subtitle_position="bottom")
    code = cli.main(
        ["build", str(script), "--dry-run", "--quiet", "--subtitle-position", "top"]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["subtitle_position"] == "top"

    assert cli.main(["build", str(script), "--dry-run", "--quiet"]) == 0
    assert json.loads(capsys.readouterr().out)["subtitle_position"] == "bottom"


def test_build_subtitle_position_flag_overrides_scene_values(tmp_path, monkeypatch, capsys):
    write_images(tmp_path)
    scenes = [
        dict(SCENES[0], subtitle_position="bottom"),
        dict(SCENES[1], subtitle_position="center"),
    ]
    script = write_script(tmp_path, scenes=scenes, subtitle_position="top")
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"")
    (audio / "02.mp3").write_bytes(b"")
    positions = []
    real_overlay = cli.render_overlay

    def spy_overlay(text, **kwargs):
        positions.append(kwargs.get("position"))
        return real_overlay(text, **kwargs)

    class FakeResult:
        output = tmp_path / "out.mp4"
        width = 1080
        height = 1920
        duration = 4.0
        scene_count = 2

    monkeypatch.setattr(cli, "render_overlay", spy_overlay)
    monkeypatch.setattr(cli, "build_video", lambda *args, **kwargs: FakeResult())
    code = cli.main(
        [
            "build",
            str(script),
            "-o",
            str(tmp_path / "out.mp4"),
            "--audio-dir",
            str(audio),
            "--subtitle-position",
            "center",
        ]
    )
    assert code == 0
    assert positions == ["center", "center"]
    capsys.readouterr()


def test_invalid_rate_flag_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--rate", "fast"]) == 2
    assert "--rate must look like" in capsys.readouterr().err


def test_invalid_voice_flag_returns_2(tmp_path, capsys):
    script = write_script(tmp_path)
    assert cli.main(["build", str(script), "--dry-run", "--voice", "SunHiNeural"]) == 2
    assert "--voice is not an edge-tts voice name" in capsys.readouterr().err


def test_valid_rate_and_voice_flags_reach_the_dry_run_plan(tmp_path, capsys):
    script = write_script(tmp_path)
    code = cli.main(
        [
            "build",
            str(script),
            "--dry-run",
            "--quiet",
            "--rate",
            "+10%",
            "--voice",
            "en-US-AriaNeural",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["rate"] == "+10%"
    assert report["voice"] == "en-US-AriaNeural"


def test_invalid_rate_in_script_returns_2(tmp_path, capsys):
    script = write_script(tmp_path, rate="fast")
    assert cli.main(["build", str(script), "--dry-run"]) == 2
    assert "'rate' must look like" in capsys.readouterr().err


def test_subtitles_corrupt_audio_returns_4_without_traceback(tmp_path, capsys):
    script = write_script(
        tmp_path,
        scenes=[{"id": "01", "text": "첫 장면입니다.", "image": "images/01.jpg"}],
    )
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not audio")
    out = tmp_path / "cap.srt"
    code = cli.main(
        ["subtitles", str(script), "--audio-dir", str(audio), "-o", str(out)]
    )
    assert code == 4
    captured = capsys.readouterr()
    assert "[error]" in captured.err
    assert "Traceback" not in captured.err
    assert not out.exists()


def test_lint_reports_unknown_key_and_strict_fails(tmp_path, capsys):
    scenes = [dict(SCENES[0], durtion=2.0), SCENES[1]]
    script = write_script(tmp_path, scenes=scenes)
    assert cli.main(["lint", str(script), "--no-files"]) == 0
    out = capsys.readouterr().out
    assert "[unknown-key]" in out and "did you mean 'duration'?" in out
    assert cli.main(["lint", str(script), "--no-files", "--strict"]) == 1
    capsys.readouterr()


def test_lint_reports_unreadable_narration(tmp_path, capsys):
    script = write_script(tmp_path, scenes=[SCENES[0]])
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not audio")
    code = cli.main(["lint", str(script), "--no-files", "--audio-dir", str(audio)])
    assert code == 1
    out = capsys.readouterr().out
    assert "[unreadable-narration]" in out


def test_python_m_package_runs(capsys=None):
    import os
    import subprocess
    import sys
    from pathlib import Path

    src = str(Path(__file__).resolve().parents[1] / "src")
    env = os.environ.copy()
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "kr_shorts_kit", "--version"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0
    assert __version__ in proc.stdout


def test_build_failure_cleans_up_the_temp_folder(tmp_path, capsys, monkeypatch):
    script = write_script(tmp_path)
    work = tmp_path / "kr-shorts-work"
    monkeypatch.setattr(cli.tempfile, "mkdtemp", lambda prefix=None: str(work))
    audio = tmp_path / "empty_vo"
    audio.mkdir()
    code = cli.main(["build", str(script), "--audio-dir", str(audio)])
    assert code == 2
    assert not work.exists()
    capsys.readouterr()


def test_tts_failure_also_cleans_up_the_temp_folder(tmp_path, capsys, monkeypatch):
    script = write_script(tmp_path)
    (tmp_path / "images").mkdir()
    for name in ("01.jpg", "02.jpg"):
        (tmp_path / "images" / name).write_bytes(b"\xff\xd8\xff\xd9")
    work = tmp_path / "kr-shorts-work"
    monkeypatch.setattr(cli.tempfile, "mkdtemp", lambda prefix=None: str(work))

    def boom(*args, **kwargs):
        raise cli.TTSError("no network")

    monkeypatch.setattr(cli, "synthesize", boom)
    code = cli.main(["build", str(script)])
    assert code == 3
    assert not work.exists()
    capsys.readouterr()


def test_report_help_lists_options(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["report", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for option in ("--output", "--title", "--audio-dir", "--caption-width", "--strict", "--json"):
        assert option in out


def test_report_writes_default_html(tmp_path, monkeypatch, capsys):
    script = write_script(tmp_path)
    monkeypatch.chdir(tmp_path)
    code = cli.main(["report", str(script), "--no-files"])
    assert code == 0
    out = capsys.readouterr().out
    assert "report: output/report.html" in out
    assert "0 error(s), 0 warning(s)" in out
    written = tmp_path / "output" / "report.html"
    assert written.exists()
    body = written.read_text(encoding="utf-8")
    assert body.startswith("<!DOCTYPE html>") and "kr-shorts report" in body


def test_report_exit_codes_and_strict(tmp_path, capsys):
    scenes = [dict(SCENES[0], id="01"), dict(SCENES[1], id="01")]
    broken = write_script(tmp_path, scenes=scenes)
    assert cli.main(["report", str(broken), "--no-files", "-o", str(tmp_path / "broken.html")]) == 1
    capsys.readouterr()
    assert (tmp_path / "broken.html").exists()

    warns = write_script(tmp_path, scenes=[dict(SCENES[0], text="혜택 🔥"), SCENES[1]])
    out = tmp_path / "warn.html"
    assert cli.main(["report", str(warns), "--no-files", "-o", str(out)]) == 0
    assert "1 warning(s)" in capsys.readouterr().out
    assert cli.main(["report", str(warns), "--no-files", "-o", str(out), "--strict"]) == 1
    capsys.readouterr()


def test_report_json_summary_custom_output_and_title(tmp_path, capsys):
    script = write_script(tmp_path)
    target = tmp_path / "custom"
    code = cli.main(
        ["report", str(script), "--no-files", "-o", str(target), "--title", "내 점검표", "--json"]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["path"] == str(target.with_suffix(".html"))
    assert data["scene_count"] == 2 and data["cue_count"] == 2
    assert data["errors"] == 0 and data["warnings"] == 0
    assert "overlay_overflows" in data and "estimated_duration" in data
    assert "<h1>내 점검표</h1>" in target.with_suffix(".html").read_text(encoding="utf-8")


def test_report_folder_output_and_bad_arguments(tmp_path, capsys):
    script = write_script(tmp_path)
    folder = tmp_path / "rep"
    folder.mkdir()
    assert cli.main(["report", str(script), "--no-files", "-o", str(folder)]) == 0
    assert (folder / "report.html").exists()
    capsys.readouterr()

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert cli.main(["report", str(bad)]) == 2
    assert cli.main(["report", str(script), "--no-files", "--caption-width", "0"]) == 2
    capsys.readouterr()


def test_report_with_files_reports_missing_image(tmp_path, capsys):
    script = write_script(tmp_path)
    out = tmp_path / "rep.html"
    code = cli.main(["report", str(script), "-o", str(out)])
    assert code == 1
    body = out.read_text(encoding="utf-8")
    assert "missing-image" in body
    capsys.readouterr()
