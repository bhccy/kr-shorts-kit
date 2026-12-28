"""Tests for ``kr-shorts lint`` — the preflight check, without ffmpeg or network."""

from __future__ import annotations

import json

import pytest

from kr_shorts_kit.lint import Issue, lint_script
from kr_shorts_kit.script import ScriptError

LONG_TEXT = (
    "주말에 걸을 만한 우리 동네 산책 코스 세 곳을 골라 봤습니다. "
    "첫 번째는 물길을 따라 이어지는 완만한 길이고, 두 번째는 나무 그늘이 많은 숲길입니다."
)
SHORT_TEXT = "첫 번째는 물길 코스입니다."


def _scene(index: int, text: str = SHORT_TEXT, **extra) -> dict:
    scene = {"id": f"{index:02d}", "text": text, "image": f"images/{index:02d}.jpg"}
    scene.update(extra)
    return scene


def write_script(tmp_path, scenes, **overrides):
    data = {"title": "테스트 영상", "ratio": "9:16", "scenes": scenes}
    data.update(overrides)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def write_images(tmp_path, count: int = 2) -> None:
    folder = tmp_path / "images"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(1, count + 1):
        (folder / f"{index:02d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")


def codes(report) -> list[str]:
    return [issue.code for issue in report.issues]


def test_clean_script_has_no_issues(tmp_path):
    write_images(tmp_path)
    script = write_script(
        tmp_path,
        [_scene(1), _scene(2, duration=4.0)],
    )
    report = lint_script(script)
    assert report.ok is True
    assert report.issues == []
    assert report.scene_count == 2
    assert report.cue_count == 2
    assert report.title == "테스트 영상" and report.ratio == "9:16"


def test_missing_image_is_an_error(tmp_path):
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    report = lint_script(script)
    assert report.ok is False
    assert codes(report).count("missing-image") == 2
    issue = report.errors[0]
    assert issue.scene == 1 and issue.scene_id == "01"
    assert "image not found" in issue.message


def test_missing_bgm_is_an_error(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2)], bgm="assets/bgm.mp3")
    report = lint_script(script)
    assert [issue.code for issue in report.errors] == ["missing-bgm"]
    assert report.errors[0].scene is None
    assert "bgm not found" in report.errors[0].message


def test_missing_overlay_is_a_warning(tmp_path):
    # build silently renders without a missing overlay, so lint only warns.
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, overlay="overlays/01.png"), _scene(2)])
    report = lint_script(script)
    assert report.ok is True
    assert codes(report) == ["missing-overlay"]
    assert report.warnings[0].scene == 1


def test_existing_overlay_and_bgm_are_quiet(tmp_path):
    write_images(tmp_path)
    (tmp_path / "overlays").mkdir()
    (tmp_path / "overlays" / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / "bgm.mp3").write_bytes(b"")
    script = write_script(
        tmp_path,
        [_scene(1, overlay="overlays/01.png"), _scene(2)],
        bgm="bgm.mp3",
    )
    assert lint_script(script).issues == []


def test_duplicate_scene_id_is_an_error(tmp_path):
    write_images(tmp_path, 3)
    script = write_script(tmp_path, [_scene(1, id="01"), _scene(2, id="01"), _scene(3)])
    report = lint_script(script)
    assert report.ok is False
    duplicate = [issue for issue in report.errors if issue.code == "duplicate-id"]
    assert len(duplicate) == 1
    assert duplicate[0].scene == 2
    assert "already used by scene 1" in duplicate[0].message
    assert "--audio-dir" in duplicate[0].message


def test_unsupported_characters_are_reported(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, text="오늘의 혜택 🔥 딱 3가지!"), _scene(2)])
    report = lint_script(script)
    assert codes(report) == ["unsupported-chars"]
    issue = report.warnings[0]
    assert "🔥" in issue.message
    assert 'the subtitle will read "오늘의 혜택 딱 3가지!"' in issue.message
    assert issue.scene == 1


def test_unsupported_characters_in_narration_only(tmp_path):
    write_images(tmp_path)
    script = write_script(
        tmp_path,
        [_scene(1, narration="숫자 하나, 둘, 셋 😀"), _scene(2)],
    )
    report = lint_script(script)
    assert codes(report) == ["unsupported-chars"]
    message = report.warnings[0].message
    assert "narration loses 1 character" in message
    assert "the subtitle will read" not in message


def test_unsupported_characters_in_badge(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, badge="저장 필수 ⭐️"), _scene(2)])
    report = lint_script(script)
    assert codes(report) == ["unsupported-chars"]
    assert report.warnings[0].message.startswith("badge loses")


def test_full_width_digits_are_not_reported(tmp_path):
    # NFKC turns ３ into 3, which every Korean font draws.
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, text="딱 ３가지만!"), _scene(2)])
    assert lint_script(script).issues == []


def test_duration_below_the_minimum_is_clamped(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, duration=0.2), _scene(2)])
    report = lint_script(script)
    assert codes(report) == ["clamped-duration"]
    assert report.warnings[0].message == (
        "duration 0.2s is below the 0.6s minimum; it will render as 0.6s"
    )
    # The estimate uses the clamped length, like the renderer does.
    assert report.estimated_duration == pytest.approx(0.6 + 3.0)


def test_duration_at_the_minimum_is_fine(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, duration=0.6), _scene(2)])
    assert lint_script(script).issues == []


def test_long_subtitle_is_reported_as_overflow(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, text=LONG_TEXT), _scene(2)])
    report = lint_script(script)
    assert codes(report) == ["caption-overflow"]
    assert "wraps to" in report.warnings[0].message
    assert "split the scene" in report.warnings[0].message


def test_short_subtitle_is_not_reported(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    assert lint_script(script).issues == []


def test_hidden_subtitle_is_not_checked_for_overflow(tmp_path):
    write_images(tmp_path)
    script = write_script(
        tmp_path,
        [_scene(1, text=LONG_TEXT, subtitle=False), _scene(2)],
    )
    assert lint_script(script).issues == []


def test_caption_width_and_line_limit_are_configurable(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, text=LONG_TEXT), _scene(2)])
    wide = lint_script(script, caption_width=60, max_caption_lines=8)
    assert wide.issues == []
    narrow = lint_script(script, caption_width=6, max_caption_lines=1)
    assert "caption-overflow" in codes(narrow)


def test_audio_dir_checks_narration_files(tmp_path, make_tone):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    audio = tmp_path / "vo"
    audio.mkdir()
    make_tone(audio / "01.wav", seconds=0.5)

    report = lint_script(script, audio_dir=audio)
    assert [issue.code for issue in report.errors] == ["missing-narration"]
    assert report.errors[0].scene == 2
    assert "02.mp3/.wav/.m4a" in report.errors[0].message

    make_tone(audio / "02.wav", seconds=0.5)
    assert lint_script(script, audio_dir=audio).issues == []


def test_check_files_can_be_skipped(tmp_path):
    script = write_script(tmp_path, [_scene(1, overlay="missing.png"), _scene(2)], bgm="bgm.mp3")
    assert lint_script(script, check_files=False).issues == []


def test_cue_count_skips_hidden_scenes_and_empty_text(tmp_path):
    write_images(tmp_path)
    script = write_script(
        tmp_path,
        [_scene(1), _scene(2, subtitle=False), _scene(3, text="세 번째입니다.")],
    )
    report = lint_script(script)
    assert report.scene_count == 3
    assert report.cue_count == 2


def test_estimated_duration_matches_the_build_plan(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, duration=2.5), _scene(2)])
    report = lint_script(script)
    assert report.estimated_duration == pytest.approx(2.5 + 3.0)


def test_issue_format_and_dict():
    issue = Issue("warning", "missing-overlay", "overlay not found: x.png", scene=3, scene_id="03")
    assert issue.format() == "[warning] scene 3 (03): overlay not found: x.png [missing-overlay]"
    assert issue.as_dict() == {
        "level": "warning",
        "code": "missing-overlay",
        "message": "overlay not found: x.png",
        "scene": 3,
        "scene_id": "03",
    }

    script_wide = Issue("error", "missing-bgm", "bgm not found: b.mp3")
    assert script_wide.format() == "[error] bgm not found: b.mp3 [missing-bgm]"


def test_issue_rejects_unknown_level():
    with pytest.raises(ValueError):
        Issue("info", "x", "y")


def test_report_dict_exposes_counts(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, text="오늘의 혜택 🔥"), _scene(2)])
    data = lint_script(script).as_dict()
    assert data["ok"] is True
    assert data["errors"] == 0 and data["warnings"] == 1
    assert data["issues"][0]["code"] == "unsupported-chars"
    assert data["scene_count"] == 2 and data["cue_count"] == 2
    assert data["path"].endswith("script.json")


def test_bad_arguments_raise_value_error(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    with pytest.raises(ValueError):
        lint_script(script, caption_width=0)
    with pytest.raises(ValueError):
        lint_script(script, max_caption_lines=0)


def test_structural_script_errors_propagate(tmp_path):
    write_images(tmp_path)
    empty = write_script(tmp_path, [])
    with pytest.raises(ScriptError):
        lint_script(empty)
    missing = tmp_path / "nope.json"
    with pytest.raises(ScriptError):
        lint_script(missing)


def test_audio_dir_makes_the_estimate_match_the_build(tmp_path, make_tone):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    make_tone(audio / "01.wav", seconds=1.0)
    script = write_script(tmp_path, [_scene(1), _scene(2, duration=1.2)])
    report = lint_script(script, audio_dir=audio)
    # 1.0s narration + 0.35s tail_pad + the 1.2s scene, like build_video.
    assert report.estimated_duration == pytest.approx(1.0 + 0.35 + 1.2)
    assert lint_script(script).estimated_duration == pytest.approx(3.0 + 1.2)


def test_unreadable_narration_does_not_crash_the_estimate(tmp_path):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not really audio")
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    assert lint_script(script, audio_dir=audio).estimated_duration == pytest.approx(3.0 + 3.0)


def _audio_dir(tmp_path, make_tone, **lengths):
    audio = tmp_path / "vo"
    audio.mkdir(exist_ok=True)
    for scene_id, seconds in lengths.items():
        make_tone(audio / f"{scene_id}.wav", seconds=seconds)
    return audio


def test_narration_longer_than_duration_is_flagged(tmp_path, make_tone):
    # pad_audio() trims narration to the scene duration: 1 s of a 2 s line is lost.
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 2.0, "02": 1.0})
    script = write_script(tmp_path, [_scene(1, duration=1.0), _scene(2, duration=2.0)])
    report = lint_script(script, audio_dir=audio)
    assert codes(report) == ["narration-truncated"]
    issue = report.warnings[0]
    assert issue.scene == 1 and issue.scene_id == "01"
    assert "narration is 2.00s" in issue.message
    assert "duration is 1s" in issue.message
    assert "1.00s of speech is cut off" in issue.message
    assert "at least 2.00s" in issue.message
    # The explicit duration still decides the timeline.
    assert report.estimated_duration == pytest.approx(1.0 + 2.0)


def test_narration_shorter_than_duration_is_quiet(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 1.0, "02": 1.0})
    script = write_script(tmp_path, [_scene(1, duration=2.0), _scene(2, duration=1.0)])
    assert lint_script(script, audio_dir=audio).issues == []


def test_narration_within_tolerance_is_quiet(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 1.0, "02": 1.0})
    # 0.02 s is encoder rounding, not a cut sentence.
    script = write_script(tmp_path, [_scene(1, duration=0.98), _scene(2, duration=1.0)])
    assert lint_script(script, audio_dir=audio).issues == []
    # 0.10 s is real.
    script = write_script(tmp_path, [_scene(1, duration=0.9), _scene(2, duration=1.0)])
    assert codes(lint_script(script, audio_dir=audio)) == ["narration-truncated"]
    assert "0.10s of speech" in lint_script(script, audio_dir=audio).warnings[0].message


def test_narration_without_duration_is_not_flagged(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 2.0, "02": 1.0})
    script = write_script(tmp_path, [_scene(1), _scene(2, duration=2.0)])
    report = lint_script(script, audio_dir=audio)
    assert report.issues == []
    assert report.estimated_duration == pytest.approx(2.0 + 0.35 + 2.0)


def test_truncation_check_needs_the_audio_dir(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, duration=0.7), _scene(2)])
    assert lint_script(script).issues == []


def test_unreadable_narration_with_duration_does_not_warn(tmp_path):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not really audio")
    script = write_script(tmp_path, [_scene(1, duration=1.0), _scene(2, duration=1.0)])
    report = lint_script(script, audio_dir=audio)
    assert "narration-truncated" not in codes(report)
    assert report.estimated_duration == pytest.approx(1.0 + 1.0)


def test_truncated_narration_warns_even_when_subtitle_is_hidden(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 2.0, "02": 1.0})
    script = write_script(
        tmp_path,
        [_scene(1, duration=1.0, subtitle=False), _scene(2, duration=2.0)],
    )
    assert codes(lint_script(script, audio_dir=audio)) == ["narration-truncated"]


def test_truncation_check_uses_the_clamped_minimum_duration(tmp_path, make_tone):
    # duration 0.3s is clamped to 0.6s when rendered, so a 0.5s narration fits
    # and must not be reported as cut (it used to warn "0.20s cut off").
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 0.5, "02": 1.0})
    script = write_script(tmp_path, [_scene(1, duration=0.3), _scene(2, duration=2.0)])
    report = lint_script(script, audio_dir=audio)
    assert codes(report) == ["clamped-duration"]
    assert report.estimated_duration == pytest.approx(0.6 + 2.0)


def test_truncation_cut_is_measured_from_the_rendered_minimum(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 0.8, "02": 1.0})
    script = write_script(tmp_path, [_scene(1, duration=0.3), _scene(2, duration=2.0)])
    report = lint_script(script, audio_dir=audio)
    truncated = [issue for issue in report.warnings if issue.code == "narration-truncated"]
    assert len(truncated) == 1
    assert "duration is 0.3s" in truncated[0].message
    assert "0.20s of speech is cut off" in truncated[0].message


def test_utf8_bom_script_is_linted(tmp_path):
    write_images(tmp_path)
    data = {"title": "테스트 영상", "scenes": [_scene(1, text="오늘의 혜택 🔥"), _scene(2)]}
    path = tmp_path / "bom.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
    report = lint_script(path)
    assert codes(report) == ["unsupported-chars"]
    assert "🔥" in report.warnings[0].message


def test_unknown_top_level_key_is_a_warning_with_a_suggestion(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2)], titel="오타")
    report = lint_script(script)
    assert report.ok is True
    assert codes(report) == ["unknown-key"]
    issue = report.warnings[0]
    assert issue.scene is None
    assert "unknown top-level key 'titel'" in issue.message
    assert "did you mean 'title'?" in issue.message
    assert "ignored" in issue.message


def test_unknown_scene_key_is_reported_on_that_scene(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2, durtion=2.0)])
    report = lint_script(script)
    assert codes(report) == ["unknown-key"]
    issue = report.warnings[0]
    assert issue.scene == 2 and issue.scene_id == "02"
    assert "did you mean 'duration'?" in issue.message


def test_unknown_key_without_a_close_match_has_no_suggestion(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1), _scene(2, completely_new_field="x")])
    report = lint_script(script)
    assert codes(report) == ["unknown-key"]
    message = report.warnings[0].message
    assert "completely_new_field" in message
    assert "did you mean" not in message


def test_multiple_unknown_keys_are_each_reported(tmp_path):
    write_images(tmp_path)
    script = write_script(tmp_path, [_scene(1, foo=1, bar=2), _scene(2)])
    report = lint_script(script)
    assert codes(report) == ["unknown-key", "unknown-key"]
    assert {issue.scene for issue in report.warnings} == {1}


def test_every_known_key_is_accepted_quietly(tmp_path, make_tone):
    write_images(tmp_path)
    audio = _audio_dir(tmp_path, make_tone, **{"01": 0.5, "02": 0.5})
    (tmp_path / "overlays").mkdir()
    (tmp_path / "overlays" / "01.png").write_bytes(b"")
    (tmp_path / "bgm.wav").write_bytes(b"")
    scenes = [
        {
            "id": "01",
            "text": "첫 장면입니다.",
            "image": "images/01.jpg",
            "duration": 1.0,
            "badge": "배지",
            "subtitle": True,
            "subtitle_position": "top",
            "narration": "첫 장면입니다.",
            "overlay": "overlays/01.png",
        },
        {"id": "02", "text": "둘째 장면입니다.", "image": "images/02.jpg", "duration": 1.0},
    ]
    script = write_script(
        tmp_path,
        scenes,
        voice="ko-KR-SunHiNeural",
        rate="-7%",
        bgm="bgm.wav",
        bgm_volume=0.2,
        fps=30,
        fade=0.3,
        tail_pad=0.2,
        subtitle_position="bottom",
    )
    assert codes(lint_script(script, audio_dir=audio)) == []


def test_unreadable_narration_is_an_error(tmp_path):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not audio")
    (audio / "02.mp3").write_bytes(b"not audio")
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    report = lint_script(script, audio_dir=audio)
    assert report.ok is False
    assert [issue.code for issue in report.errors] == [
        "unreadable-narration",
        "unreadable-narration",
    ]
    assert "could not read narration audio" in report.errors[0].message
    assert report.errors[0].scene == 1 and report.errors[0].scene_id == "01"


def test_unreadable_narration_with_duration_still_reports_and_uses_duration(tmp_path):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "01.mp3").write_bytes(b"not audio")
    script = write_script(tmp_path, [_scene(1, duration=1.0)])
    report = lint_script(script, audio_dir=audio)
    assert codes(report) == ["unreadable-narration"]
    assert report.estimated_duration == pytest.approx(1.0)


def test_readable_narration_is_quiet(tmp_path, make_tone):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    make_tone(audio / "01.wav", seconds=0.5)
    make_tone(audio / "02.wav", seconds=0.5)
    script = write_script(tmp_path, [_scene(1), _scene(2)])
    assert lint_script(script, audio_dir=audio).issues == []


def test_missing_narration_is_not_reported_as_unreadable(tmp_path):
    write_images(tmp_path)
    audio = tmp_path / "vo"
    audio.mkdir()
    script = write_script(tmp_path, [_scene(1)])
    report = lint_script(script, audio_dir=audio)
    assert codes(report) == ["missing-narration"]
