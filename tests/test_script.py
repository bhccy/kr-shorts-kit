"""Tests for ``script.json`` loading and validation (no media, no network)."""

from __future__ import annotations

import json

import pytest

from kr_shorts_kit.script import (
    DEFAULT_TAIL_PAD,
    Scene,
    ScriptError,
    find_narration,
    load_script,
)

SCENE = {"id": "01", "text": "첫 장면입니다.", "image": "images/01.jpg"}


def write_script(tmp_path, scenes=None, **overrides):
    data = {"title": "테스트", "scenes": [SCENE] if scenes is None else scenes}
    data.update(overrides)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_defaults(tmp_path):
    script = load_script(write_script(tmp_path))
    assert script.ratio == "9:16"
    assert script.fps == 30
    assert script.fade == pytest.approx(0.4)
    assert script.tail_pad == pytest.approx(DEFAULT_TAIL_PAD)
    assert script.scenes[0].subtitle is True


def test_scene_fields_are_read(tmp_path):
    path = write_script(
        tmp_path,
        [
            {
                "id": "intro",
                "text": "안녕하세요 🔥",
                "image": "images/01.jpg",
                "duration": "2.5",
                "badge": "저장",
                "narration": "안녕하세요.",
                "subtitle": False,
            }
        ],
    )
    scene = load_script(path).scenes[0]
    assert scene.id == "intro"
    assert scene.text == "안녕하세요"  # emoji dropped on load
    assert scene.duration == pytest.approx(2.5)
    assert scene.badge == "저장"
    assert scene.spoken_text == "안녕하세요."
    assert scene.subtitle is False


def test_subtitle_accepts_0_and_1(tmp_path):
    path = write_script(tmp_path, [dict(SCENE, subtitle=0)])
    assert load_script(path).scenes[0].subtitle is False
    path = write_script(tmp_path, [dict(SCENE, subtitle=1)])
    assert load_script(path).scenes[0].subtitle is True


def test_quoted_subtitle_string_is_rejected(tmp_path):
    # bool("false") is True: this used to keep a hidden scene visible.
    path = write_script(tmp_path, [dict(SCENE, subtitle="false")])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'subtitle' must be true or false" in str(excinfo.value)


def test_non_string_narration_is_rejected(tmp_path):
    # Used to reach TTS as an int and fail with AttributeError (exit 4).
    path = write_script(tmp_path, [dict(SCENE, narration=3)])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'narration' must be a string" in str(excinfo.value)


def test_non_string_badge_is_rejected(tmp_path):
    path = write_script(tmp_path, [dict(SCENE, badge=7)])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'badge' must be a string" in str(excinfo.value)


def test_non_string_text_is_rejected(tmp_path):
    path = write_script(tmp_path, [dict(SCENE, text=["가", "나"])])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'text' must be a string" in str(excinfo.value)


@pytest.mark.parametrize("fps", [0, -10, 29.5, "빠르게", True, None])
def test_bad_fps_is_rejected(tmp_path, fps):
    path = write_script(tmp_path, fps=fps)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'fps'" in str(excinfo.value)


@pytest.mark.parametrize("fps", [24, 30, "60"])
def test_good_fps_is_accepted(tmp_path, fps):
    assert load_script(write_script(tmp_path, fps=fps)).fps == int(fps)


def test_negative_fade_is_rejected(tmp_path):
    path = write_script(tmp_path, fade=-0.4)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'fade' must be zero or a positive" in str(excinfo.value)


def test_negative_tail_pad_is_rejected(tmp_path):
    path = write_script(tmp_path, tail_pad=-1)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'tail_pad' must be zero or a positive" in str(excinfo.value)


def test_non_numeric_fade_is_rejected(tmp_path):
    path = write_script(tmp_path, fade="느리게")
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'fade' must be a number" in str(excinfo.value)


def test_non_string_voice_is_rejected(tmp_path):
    path = write_script(tmp_path, voice=1)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'voice' must be a non-empty string" in str(excinfo.value)


def test_empty_rate_is_rejected(tmp_path):
    path = write_script(tmp_path, rate="  ")
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'rate' must be a non-empty string" in str(excinfo.value)


def test_numeric_strings_for_numbers_are_accepted(tmp_path):
    script = load_script(write_script(tmp_path, fps="24", fade="0.2", bgm_volume="0.3"))
    assert script.fps == 24
    assert script.fade == pytest.approx(0.2)
    assert script.bgm_volume == pytest.approx(0.3)


def test_missing_image_only_checked_when_required(tmp_path):
    path = write_script(tmp_path)
    assert load_script(path).scenes[0].image.name == "01.jpg"
    with pytest.raises(ScriptError) as excinfo:
        load_script(path, require_images=True)
    assert "image not found" in str(excinfo.value)


def test_find_narration_prefers_mp3(tmp_path):
    audio = tmp_path / "vo"
    audio.mkdir()
    assert find_narration("01", audio) is None
    (audio / "01.m4a").write_bytes(b"")
    assert find_narration("01", audio).suffix == ".m4a"
    (audio / "01.wav").write_bytes(b"")
    assert find_narration("01", audio).suffix == ".wav"
    (audio / "01.mp3").write_bytes(b"")
    assert find_narration("01", audio).name == "01.mp3"


def test_find_narration_accepts_a_string_path(tmp_path):
    audio = tmp_path / "vo"
    audio.mkdir()
    (audio / "02.wav").write_bytes(b"")
    assert find_narration("02", str(audio)).name == "02.wav"


def test_scene_spoken_text_falls_back_to_text():
    scene = Scene(text="자막 문장", image="a.jpg")
    assert scene.spoken_text == "자막 문장"
    assert Scene(text="자막", image="a.jpg", narration="읽는 문장").spoken_text == "읽는 문장"
