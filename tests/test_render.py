"""Render pipeline tests: ffmpeg runs locally, nothing touches the network."""

from __future__ import annotations

import pytest

from kr_shorts_kit.render import (
    RATIO_PRESETS,
    RenderError,
    RenderScene,
    build_video,
    concat_audio,
    dry_run_report,
    ffmpeg_bin,
    pad_audio,
    probe_duration,
    render_scene_clip,
)
from kr_shorts_kit.subtitle import save_overlay


def test_ffmpeg_is_available():
    assert ffmpeg_bin()


def test_ratio_presets():
    assert RATIO_PRESETS == {"9:16": (1080, 1920), "4:5": (1080, 1350)}


def test_probe_and_pad(tmp_path, make_tone):
    tone = make_tone(tmp_path / "tone.wav", seconds=1.0)
    assert probe_duration(tone) == pytest.approx(1.0, abs=0.1)

    padded = pad_audio(tone, tmp_path / "padded.wav", duration=2.0)
    assert probe_duration(padded) == pytest.approx(2.0, abs=0.1)


def test_pad_audio_without_narration(tmp_path):
    silence = pad_audio(None, tmp_path / "silence.wav", duration=1.5)
    assert probe_duration(silence) == pytest.approx(1.5, abs=0.1)


def test_concat_audio(tmp_path, make_tone):
    first = pad_audio(make_tone(tmp_path / "a.wav", seconds=0.6), tmp_path / "a_p.wav", duration=1.0)
    second = pad_audio(make_tone(tmp_path / "b.wav", seconds=0.6), tmp_path / "b_p.wav", duration=1.0)
    joined = concat_audio([first, second], tmp_path / "joined.wav")
    assert probe_duration(joined) == pytest.approx(2.0, abs=0.15)


def test_render_scene_clip_with_overlay(tmp_path, make_image):
    image = make_image(tmp_path / "scene.jpg")
    overlay = save_overlay(tmp_path / "overlay.png", "첫 장면 자막", badge="테스트")
    scene = RenderScene(image=image, overlay=overlay, label="01")
    clip = render_scene_clip(scene, tmp_path / "clip.mp4", size=(540, 960), duration=1.0)
    assert clip.exists() and clip.stat().st_size > 1000
    assert probe_duration(clip) == pytest.approx(1.0, abs=0.2)


def test_build_video_end_to_end(tmp_path, make_image, make_tone):
    scenes = [
        RenderScene(
            image=make_image(tmp_path / "01.jpg", size=(600, 800)),
            audio=make_tone(tmp_path / "01.wav", seconds=0.8, frequency=440),
            label="01",
        ),
        RenderScene(
            image=make_image(tmp_path / "02.jpg", size=(800, 600), color=(60, 20, 20)),
            audio=make_tone(tmp_path / "02.wav", seconds=1.0, frequency=660),
            label="02",
        ),
    ]
    output = tmp_path / "out.mp4"
    result = build_video(scenes, output, ratio="4:5", fps=24)

    assert output.exists() and output.stat().st_size > 5000
    assert (result.width, result.height) == (1080, 1350)
    assert result.scene_count == 2
    # 0.35 s tail padding per scene
    assert result.duration == pytest.approx(0.8 + 0.35 + 1.0 + 0.35, abs=0.05)
    assert probe_duration(output) == pytest.approx(result.duration, abs=0.3)


def test_build_video_with_bgm(tmp_path, make_image, make_tone):
    scenes = [
        RenderScene(image=make_image(tmp_path / "01.jpg"), audio=make_tone(tmp_path / "01.wav", seconds=0.8))
    ]
    bgm = make_tone(tmp_path / "bgm.wav", seconds=0.5, frequency=220)
    output = tmp_path / "with_bgm.mp4"
    result = build_video(scenes, output, ratio="4:5", fps=24, bgm=bgm, bgm_volume=0.13)
    assert output.exists() and output.stat().st_size > 5000
    assert probe_duration(output) == pytest.approx(result.duration, abs=0.3)


def test_build_video_keeps_temp_when_asked(tmp_path, make_image, make_tone):
    scenes = [RenderScene(image=make_image(tmp_path / "01.jpg"), duration=0.8)]
    work = tmp_path / "work"
    build_video(scenes, tmp_path / "keep.mp4", ratio="4:5", fps=24, temp_dir=work, keep_temp=True)
    assert (work / "clip_001.mp4").exists()


def test_build_video_rejects_unknown_ratio(tmp_path, make_image):
    scene = RenderScene(image=make_image(tmp_path / "01.jpg"))
    with pytest.raises(RenderError):
        build_video([scene], tmp_path / "x.mp4", ratio="1:1")


def test_build_video_requires_scenes(tmp_path):
    with pytest.raises(RenderError):
        build_video([], tmp_path / "x.mp4")


def test_build_video_reports_missing_image(tmp_path):
    scene = RenderScene(image=tmp_path / "missing.jpg", duration=1.0)
    with pytest.raises(RenderError) as excinfo:
        build_video([scene], tmp_path / "x.mp4", ratio="4:5", fps=24)
    assert "image not found" in str(excinfo.value)


def test_dry_run_report(tmp_path, make_image):
    image = make_image(tmp_path / "01.jpg")
    scenes = [
        RenderScene(image=image, duration=2.5, label="01"),
        RenderScene(image=tmp_path / "02.jpg", label="02"),
    ]
    report = dry_run_report(scenes, tmp_path / "out.mp4", ratio="9:16", bgm=tmp_path / "bgm.mp3")
    assert report["size"] == [1080, 1920]
    assert report["scene_count"] == 2
    assert report["scenes"][0]["missing"] == []
    assert report["scenes"][1]["missing"] == [str(tmp_path / "02.jpg")]
    assert report["total_duration"] == pytest.approx(2.5 + 3.0)
    assert len(report["steps"]) == 4
