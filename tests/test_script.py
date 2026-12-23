"""Tests for ``script.json`` loading and validation (no media, no network)."""

from __future__ import annotations

import json
from pathlib import Path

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


def write_raw(tmp_path, text: str, *, encoding: str = "utf-8") -> Path:
    path = tmp_path / "raw_script.json"
    path.write_text(text, encoding=encoding)
    return path


def test_utf8_bom_script_is_read(tmp_path):
    # Windows Notepad saves UTF-8 with a BOM; it used to fail as "not valid JSON".
    path = tmp_path / "bom.json"
    data = {"title": "보멍", "scenes": [SCENE]}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
    script = load_script(path)
    assert script.title == "보멍"
    assert script.scenes[0].text == "첫 장면입니다."
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_non_utf8_script_is_rejected(tmp_path):
    # A CP949/EUC-KR save from an old Korean Windows editor.
    path = tmp_path / "cp949.json"
    path.write_bytes(json.dumps({"title": "제목", "scenes": [SCENE]}, ensure_ascii=False).encode("cp949"))
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "not UTF-8" in str(excinfo.value)


def test_boolean_duration_is_rejected(tmp_path):
    # ``float(True)`` is 1.0: a stray flag used to become a one-second scene.
    path = write_script(tmp_path, [dict(SCENE, duration=True)])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "scene 1 'duration' must be a number" in str(excinfo.value)


@pytest.mark.parametrize(
    "raw,message",
    [
        ('{"title": "t", "fps": NaN, "scenes": [{"text": "가", "image": "a.jpg"}]}', "not valid JSON"),
        ('{"title": "t", "fade": Infinity, "scenes": [{"text": "가", "image": "a.jpg"}]}', "not valid JSON"),
        ('{"title": "t", "tail_pad": -Infinity, "scenes": [{"text": "가", "image": "a.jpg"}]}', "not valid JSON"),
        ('{"title": "t", "fps": 1e999, "scenes": [{"text": "가", "image": "a.jpg"}]}', "'fps' must be a finite number"),
        ('{"title": "t", "fade": 1e999, "scenes": [{"text": "가", "image": "a.jpg"}]}', "'fade' must be a finite number"),
        ('{"title": "t", "bgm_volume": 1e999, "scenes": [{"text": "가", "image": "a.jpg"}]}', "'bgm_volume'"),
        ('{"title": "t", "scenes": [{"text": "가", "image": "a.jpg", "duration": 1e999}]}', "'duration' must be a finite number"),
        ('{"title": "t", "scenes": [{"text": "가", "image": "a.jpg", "duration": "1e999"}]}', "'duration' must be a finite number"),
    ],
)
def test_non_finite_numbers_are_script_errors(tmp_path, raw, message):
    # NaN/Infinity literals and overflowing numbers used to reach int()/
    # ffmpeg as a traceback instead of a clean script error (exit 2).
    path = write_raw(tmp_path, raw)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert message in str(excinfo.value)


def test_non_finite_top_level_numbers_are_script_errors(tmp_path):
    for field in ("fps", "fade", "tail_pad"):
        path = write_raw(
            tmp_path,
            '{"title": "t", "%s": 1e999, "scenes": [{"text": "가", "image": "a.jpg"}]}' % field,
        )
        with pytest.raises(ScriptError) as excinfo:
            load_script(path)
        assert f"'{field}' must be a finite number" in str(excinfo.value)


def test_subtitle_position_defaults_to_bottom(tmp_path):
    script = load_script(write_script(tmp_path))
    assert script.subtitle_position == "bottom"
    assert script.scenes[0].subtitle_position is None


@pytest.mark.parametrize("position", ["top", "center", "bottom"])
def test_subtitle_position_is_read(tmp_path, position):
    path = write_script(
        tmp_path,
        [dict(SCENE, subtitle_position=position)],
        subtitle_position=position,
    )
    script = load_script(path)
    assert script.subtitle_position == position
    assert script.scenes[0].subtitle_position == position


def test_scene_subtitle_position_can_be_null(tmp_path):
    path = write_script(tmp_path, [dict(SCENE, subtitle_position=None)], subtitle_position="top")
    script = load_script(path)
    assert script.subtitle_position == "top"
    assert script.scenes[0].subtitle_position is None


@pytest.mark.parametrize("position", ["middle", "", 3, True])
def test_bad_subtitle_position_is_rejected(tmp_path, position):
    path = write_script(tmp_path, [SCENE], subtitle_position=position)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'subtitle_position' must be one of top, center, bottom" in str(excinfo.value)


@pytest.mark.parametrize("position", ["upper", "", 1])
def test_bad_scene_subtitle_position_is_rejected(tmp_path, position):
    path = write_script(tmp_path, [dict(SCENE, subtitle_position=position)])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    message = str(excinfo.value)
    assert "scene 1 'subtitle_position' must be one of" in message
    assert "not " in message


@pytest.mark.parametrize("rate", ["+0%", "-7%", "+20%"])
def test_valid_rate_is_stored(tmp_path, rate):
    script = load_script(write_script(tmp_path, rate=rate))
    assert script.rate == rate


def test_rate_is_stripped(tmp_path):
    script = load_script(write_script(tmp_path, rate=" -7% "))
    assert script.rate == "-7%"


@pytest.mark.parametrize("rate", ["fast", "7%", "-7", "+7.5%", "0%", "-7 %"])
def test_bad_rate_is_rejected(tmp_path, rate):
    # edge-tts raises ValueError for these only after overlays were rendered.
    path = write_script(tmp_path, rate=rate)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'rate' must look like" in str(excinfo.value)


def test_default_voice_matches_the_edge_tts_pattern(tmp_path):
    script = load_script(write_script(tmp_path))
    assert script.voice == "ko-KR-SunHiNeural"
    assert load_script(write_script(tmp_path, voice="ko-KR-SunHiNeural")).voice == "ko-KR-SunHiNeural"


def test_full_microsoft_voice_name_is_accepted(tmp_path):
    full = "Microsoft Server Speech Text to Speech Voice (ko-KR, SunHiNeural)"
    assert load_script(write_script(tmp_path, voice=full)).voice == full


@pytest.mark.parametrize(
    "voice", ["SunHiNeural", "ko-KR-SunHi", "ko-kr-sunhineural", "ko-KR-SunHiNeural!"]
)
def test_bad_voice_is_rejected(tmp_path, voice):
    path = write_script(tmp_path, voice=voice)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'voice' is not an edge-tts voice name" in str(excinfo.value)


@pytest.mark.parametrize("title", [123, ["제목"], {"a": 1}])
def test_non_string_title_is_rejected(tmp_path, title):
    path = write_script(tmp_path, title=title)
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "'title' must be a string" in str(excinfo.value)


def test_null_title_becomes_empty(tmp_path):
    path = write_script(tmp_path, title=None)
    assert load_script(path).title == ""


def test_non_string_scene_id_is_rejected(tmp_path):
    path = write_script(tmp_path, [dict(SCENE, id=5)])
    with pytest.raises(ScriptError) as excinfo:
        load_script(path)
    assert "scene 1 'id' must be a string" in str(excinfo.value)


def test_scene_id_is_stripped(tmp_path):
    script = load_script(write_script(tmp_path, [dict(SCENE, id=" 07 ")]))
    assert script.scenes[0].id == "07"


def test_blank_scene_id_falls_back_to_the_index(tmp_path):
    script = load_script(write_script(tmp_path, [dict(SCENE, id="   ")]))
    assert script.scenes[0].id == "01"


def test_find_narration_does_not_escape_the_audio_dir(tmp_path):
    audio = tmp_path / "vo"
    audio.mkdir()
    (tmp_path / "outside.wav").write_bytes(b"")
    assert find_narration("../outside", audio) is None
    assert find_narration(str(tmp_path / "outside"), audio) is None


def test_find_narration_allows_a_subfolder_inside_the_audio_dir(tmp_path):
    audio = tmp_path / "vo"
    (audio / "intro").mkdir(parents=True)
    (audio / "intro" / "01.wav").write_bytes(b"")
    assert find_narration("intro/01", audio).name == "01.wav"


def test_version_matches_pyproject():
    import re
    from kr_shorts_kit import __version__

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    match = re.search(r'^version = "([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None
    assert match.group(1) == __version__
