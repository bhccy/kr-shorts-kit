"""``kr-shorts build --captions``: captions on the exact rendered timeline.

The point of the flag is that cue times come from the clips that were just
rendered (trimmed narration included), not from a second guess over the
script. These tests render real 1~2 s videos with ffmpeg; nothing touches the
network because narration comes from ``--audio-dir``.
"""

from __future__ import annotations

import json
import re

import pytest

from kr_shorts_kit.captions import resolve_caption_output
from kr_shorts_kit.cli import main
from kr_shorts_kit.render import probe_duration

#: 01 has narration text different from its subtitle, 02 is hidden, 03 is fixed.
SCENES = [
    {
        "id": "01",
        "text": "첫 번째 자막입니다.",
        "narration": "다르게 읽는 문장입니다.",
        "image": "images/01.jpg",
    },
    {
        "id": "02",
        "text": "자막 없이 지나가는 장면",
        "image": "images/02.jpg",
        "subtitle": False,
    },
    {
        "id": "03",
        "text": "세 번째 자막입니다.",
        "image": "images/03.jpg",
        "duration": 1.0,
    },
]

#: 01 -> 0.9 s + 0.35 s tail pad = 1.25 s, 02 -> 0.8 s + 0.35 s = 1.15 s,
#: 03 -> its explicit 1.0 s. Total 3.4 s.
AUDIO_LENGTHS = {"01": 0.9, "02": 0.8, "03": 1.0}

TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.>](\d{3}) --> (\d{2}):(\d{2}):(\d{2})[,.>](\d{3})"
)


def cue_times(body: str) -> list[tuple[float, float]]:
    def seconds(hours, minutes, secs, millis) -> float:
        return int(hours) * 3600 + int(minutes) * 60 + int(secs) + int(millis) / 1000

    return [(seconds(*match[:4]), seconds(*match[4:])) for match in TIME_RE.findall(body)]


def write_script(tmp_path, *, scenes=None, **extra):
    data = {"title": "캡션 빌드", "tail_pad": 0.35, "scenes": SCENES if scenes is None else scenes}
    data.update(extra)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def prepare(tmp_path, make_image, make_tone, *, scenes=None, **extra):
    """Script + images + narration folder, i.e. everything ``build`` needs."""
    for name in ("01", "02", "03"):
        make_image(tmp_path / "images" / f"{name}.jpg")
    script = write_script(tmp_path, scenes=scenes, **extra)
    audio_dir = tmp_path / "vo"
    audio_dir.mkdir()
    for scene_id, seconds in AUDIO_LENGTHS.items():
        make_tone(audio_dir / f"{scene_id}.wav", seconds=seconds)
    return script, audio_dir


def build_args(script, audio_dir, out, *extra: str) -> list[str]:
    return [
        "build",
        str(script),
        "-o",
        str(out),
        "--audio-dir",
        str(audio_dir),
        "--ratio",
        "4:5",
        "--fps",
        "24",
        *extra,
    ]


class TestResolveCaptionOutput:
    def test_suffix_picks_the_format(self, tmp_path):
        assert resolve_caption_output(tmp_path / "cap.srt", "제목") == (tmp_path / "cap.srt", "srt")
        assert resolve_caption_output(tmp_path / "cap.VTT", "제목") == (tmp_path / "cap.VTT", "vtt")

    def test_format_wins_and_rewrites_the_suffix(self, tmp_path):
        path, fmt = resolve_caption_output(tmp_path / "cap.srt", "제목", format="vtt")
        assert (path, fmt) == (tmp_path / "cap.vtt", "vtt")

    def test_folder_takes_the_slug_and_defaults_to_srt(self, tmp_path):
        folder = tmp_path / "captions"
        folder.mkdir()
        assert resolve_caption_output(folder, "산책_코스") == (folder / "산책_코스.srt", "srt")

    def test_name_without_suffix_is_treated_as_a_folder(self, tmp_path):
        path, fmt = resolve_caption_output(tmp_path / "captions", "산책", format="vtt")
        assert (path, fmt) == (tmp_path / "captions" / "산책.vtt", "vtt")

    def test_unknown_suffix_raises(self, tmp_path):
        with pytest.raises(ValueError):
            resolve_caption_output(tmp_path / "cap.txt", "제목")

    def test_unknown_suffix_with_format_is_rewritten(self, tmp_path):
        path, fmt = resolve_caption_output(tmp_path / "cap.txt", "제목", format="srt")
        assert (path, fmt) == (tmp_path / "cap.srt", "srt")

    def test_unknown_format_raises(self, tmp_path):
        with pytest.raises(ValueError):
            resolve_caption_output(tmp_path / "cap.srt", "제목", format="ass")


class TestBuildCaptions:
    def test_cues_end_with_the_rendered_video(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        video = tmp_path / "out.mp4"
        caps = tmp_path / "cap.srt"

        code = main(build_args(script, audio_dir, video, "--captions", str(caps)))
        assert code == 0
        printed = capsys.readouterr().out
        assert "done:" in printed
        assert f"captions: {caps}" in printed

        times = cue_times(caps.read_text(encoding="utf-8"))
        assert len(times) == 2  # the hidden scene is not captioned
        assert times[0][0] == pytest.approx(0.0)
        assert times[0][1] == pytest.approx(1.25, abs=0.05)
        # the hidden scene still holds its 1.15 s, so cue 2 starts at 2.40 s
        assert times[1][0] == pytest.approx(2.4, abs=0.05)
        assert times[1][1] == pytest.approx(3.4, abs=0.05)

        assert times[-1][1] == pytest.approx(probe_duration(video), abs=0.05)

    def test_caption_text_is_the_subtitle_not_the_narration(
        self, tmp_path, make_image, make_tone, capsys
    ):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        caps = tmp_path / "cap.srt"
        assert main(build_args(script, audio_dir, tmp_path / "out.mp4", "--captions", str(caps))) == 0
        capsys.readouterr()
        body = caps.read_text(encoding="utf-8")
        assert "첫 번째 자막입니다." in body
        assert "다르게 읽는 문장입니다." not in body
        assert "자막 없이 지나가는 장면" not in body

    def test_vtt_suffix_writes_webvtt(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        caps = tmp_path / "cap.vtt"
        code = main(build_args(script, audio_dir, tmp_path / "out.mp4", "--captions", str(caps)))
        assert code == 0
        capsys.readouterr()
        body = caps.read_text(encoding="utf-8")
        assert body.startswith("WEBVTT\n\n")
        assert "00:00:00.000 --> 00:00:01.250" in body

    def test_folder_target_uses_the_title_slug(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        folder = tmp_path / "captions"
        code = main(build_args(script, audio_dir, tmp_path / "out.mp4", "--captions", str(folder)))
        assert code == 0
        capsys.readouterr()
        assert (folder / "캡션_빌드.srt").exists()

    def test_captions_format_rewrites_the_suffix(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        target = tmp_path / "cap.srt"
        code = main(
            build_args(
                script,
                audio_dir,
                tmp_path / "out.mp4",
                "--captions",
                str(target),
                "--captions-format",
                "vtt",
            )
        )
        assert code == 0
        capsys.readouterr()
        written = tmp_path / "cap.vtt"
        assert written.exists() and not target.exists()
        assert written.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_unknown_suffix_fails_before_rendering(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        video = tmp_path / "out.mp4"
        code = main(build_args(script, audio_dir, video, "--captions", str(tmp_path / "cap.txt")))
        assert code == 2
        assert "cannot tell the caption format" in capsys.readouterr().err
        assert not video.exists()

    def test_captions_format_without_captions_is_rejected(self, tmp_path, capsys):
        script = write_script(tmp_path)
        code = main(["build", str(script), "--dry-run", "--captions-format", "vtt"])
        assert code == 2
        assert "--captions-format needs --captions" in capsys.readouterr().err

    def test_all_hidden_scenes_fail_before_rendering(
        self, tmp_path, make_image, make_tone, capsys
    ):
        hidden = [
            {"id": "01", "text": "숨김", "image": "images/01.jpg", "subtitle": False},
            {"id": "02", "text": "숨김", "image": "images/02.jpg", "subtitle": False},
        ]
        for name in ("01", "02"):
            make_image(tmp_path / "images" / f"{name}.jpg")
        script = write_script(tmp_path, scenes=hidden)
        audio_dir = tmp_path / "vo"
        audio_dir.mkdir()
        make_tone(audio_dir / "01.wav", seconds=0.9)
        make_tone(audio_dir / "02.wav", seconds=0.9)
        video = tmp_path / "out.mp4"
        code = main(build_args(script, audio_dir, video, "--captions", str(tmp_path / "cap.srt")))
        assert code == 2
        assert "nothing to caption" in capsys.readouterr().err
        assert not video.exists()

    def test_quiet_prints_only_the_video_path(self, tmp_path, make_image, make_tone, capsys):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        video = tmp_path / "out.mp4"
        code = main(
            build_args(
                script,
                audio_dir,
                video,
                "--captions",
                str(tmp_path / "cap.srt"),
                "--quiet",
            )
        )
        assert code == 0
        assert capsys.readouterr().out.strip() == str(video)
        assert (tmp_path / "cap.srt").exists()

    def test_dry_run_plans_the_captions_without_writing_them(
        self, tmp_path, make_image, make_tone, capsys
    ):
        script, audio_dir = prepare(tmp_path, make_image, make_tone)
        caps = tmp_path / "cap.vtt"
        code = main(
            ["build", str(script), "--dry-run", "--audio-dir", str(audio_dir),
             "--captions", str(caps)]
        )
        assert code == 0
        out = capsys.readouterr().out
        report = json.loads(out[out.index("{") :])
        assert report["captions"] == {"path": str(caps), "format": "vtt", "include_hidden": False}
        assert not caps.exists()
        assert f"[plan] captions: {caps} (vtt)" in out

    def test_dry_run_report_has_no_captions_key_by_default(self, tmp_path, capsys):
        script = write_script(tmp_path)
        assert main(["build", str(script), "--dry-run", "--quiet"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert "captions" not in report
