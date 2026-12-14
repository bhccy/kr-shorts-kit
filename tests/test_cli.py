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
