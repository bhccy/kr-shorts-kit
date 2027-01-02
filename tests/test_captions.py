"""Caption export tests: SRT/VTT text, the build timeline and the CLI.

Nothing here touches the network; ffmpeg is used only in the timeline test.
"""

from __future__ import annotations

import json
import re

import pytest

from kr_shorts_kit.captions import (
    Cue,
    CaptionScene,
    build_cues,
    detect_cue_format,
    escape_vtt_text,
    format_timestamp,
    to_srt,
    to_webvtt,
    write_captions,
)
from kr_shorts_kit.cli import main
from kr_shorts_kit.render import RenderScene, build_video
from kr_shorts_kit.script import load_script
from kr_shorts_kit.subtitle import measure_text_width


class TestFormatTimestamp:
    def test_srt_uses_comma(self):
        assert format_timestamp(0) == "00:00:00,000"
        assert format_timestamp(65.5) == "00:01:05,500"
        assert format_timestamp(3600) == "01:00:00,000"

    def test_vtt_uses_dot(self):
        assert format_timestamp(1.25, vtt=True) == "00:00:01.250"
        assert format_timestamp(3725.007, vtt=True) == "01:02:05.007"

    def test_rounding_carries_into_the_next_second(self):
        assert format_timestamp(59.9996) == "00:01:00,000"

    def test_negative_is_rejected(self):
        with pytest.raises(ValueError):
            format_timestamp(-0.1)


class TestBuildCues:
    def test_cues_follow_the_scene_durations(self):
        cues = build_cues(
            [CaptionScene("첫 장면", duration=2.0), CaptionScene("둘째 장면", duration=1.5)]
        )
        assert [(cue.start, cue.end) for cue in cues] == [(0.0, 2.0), (2.0, 3.5)]
        assert [cue.index for cue in cues] == [1, 2]
        assert cues[1].duration == 1.5

    def test_missing_duration_uses_the_render_default(self):
        cues = build_cues([CaptionScene("길이 미지정")])
        assert cues[0].end == pytest.approx(3.0)

    def test_audio_length_plus_tail_pad(self, tmp_path, make_tone):
        tone = make_tone(tmp_path / "01.wav", seconds=1.0)
        cues = build_cues([CaptionScene("내레이션 있음", audio=tone)], tail_pad=0.35)
        assert cues[0].end == pytest.approx(1.35, abs=0.05)

    def test_explicit_duration_wins_over_audio(self, tmp_path, make_tone):
        tone = make_tone(tmp_path / "01.wav", seconds=2.0)
        cues = build_cues([CaptionScene("고정 길이", duration=1.0, audio=tone)])
        assert cues[0].duration == pytest.approx(1.0)

    def test_short_scene_is_clamped_without_overlap(self):
        cues = build_cues(
            [CaptionScene("짧음", duration=0.1), CaptionScene("다음", duration=1.0)],
            min_duration=1.0,
        )
        assert cues[0].duration == pytest.approx(1.0)
        assert cues[1].start == pytest.approx(1.0)

    def test_hidden_scene_is_skipped_but_time_passes(self):
        scenes = [
            CaptionScene("보이는 자막", duration=1.0),
            CaptionScene("자막 없음", duration=2.0, subtitle=False),
            CaptionScene("다시 자막", duration=1.0),
        ]
        cues = build_cues(scenes)
        assert [cue.text for cue in cues] == ["보이는 자막", "다시 자막"]
        assert cues[1].start == pytest.approx(3.0)

        including = build_cues(scenes, include_hidden=True)
        assert [cue.text for cue in including] == ["보이는 자막", "자막 없음", "다시 자막"]

    def test_empty_text_is_skipped_but_time_passes(self):
        cues = build_cues(
            [CaptionScene("   ", duration=2.0), CaptionScene("본문", duration=1.0)]
        )
        assert [cue.text for cue in cues] == ["본문"]
        assert cues[0].start == pytest.approx(2.0)

    def test_wrapping_and_crlf_normalisation(self):
        cues = build_cues([CaptionScene("첫 줄\r\n둘째 줄")], wrap=6)
        assert cues[0].text.split("\n") == ["첫 줄", "둘째 줄"]

        long_cue = build_cues(
            [CaptionScene("12월에 놓치면 그냥 사라지는 청년 혜택 세 가지입니다", duration=4.0)],
            wrap=10,
        )[0]
        assert len(long_cue.text.split("\n")) >= 3
        assert all(
            measure_text_width(line) <= 10.2 for line in long_cue.text.split("\n")
        )
        assert "".join(long_cue.text.split()).replace(" ", "") == "12월에놓치면그냥사라지는청년혜택세가지입니다"

    def test_scene_objects_from_the_script_work_directly(self, tmp_path):
        path = tmp_path / "script.json"
        path.write_text(
            json.dumps(
                {
                    "title": "대본 장면",
                    "scenes": [
                        {"id": "01", "text": "첫 장면", "image": "a.jpg", "duration": 2.0},
                        {"id": "02", "text": "둘째 장면", "image": "b.jpg", "duration": 1.25},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        script = load_script(path)
        cues = build_cues(script.scenes, tail_pad=script.tail_pad)
        assert [cue.end for cue in cues] == [2.0, 3.25]

    def test_no_scenes_gives_no_cues(self):
        assert build_cues([]) == []

    def test_blank_paragraph_never_leaves_an_empty_line_in_a_cue(self):
        # A blank line ends a caption block in SRT/VTT, so the paragraph break
        # a script may carry must be folded away.
        scene = CaptionScene("첫 줄\n\n둘째 줄", duration=2.0)
        assert build_cues([scene])[0].text == "첫 줄\n둘째 줄"
        wrapped = build_cues([scene], wrap=4)[0].text
        assert "" not in wrapped.split("\n")
        assert "".join(wrapped.split()) == "첫줄둘째줄"

    def test_script_paragraph_break_writes_one_srt_block(self):
        cues = build_cues([CaptionScene("첫 문단\n\n둘째 문단", duration=2.5)])
        body = to_srt(cues)
        assert body.count(" --> ") == 1
        assert body.endswith("첫 문단\n둘째 문단\n")

    def test_script_paragraph_break_with_wrap_writes_one_vtt_block(self):
        cues = build_cues([CaptionScene("첫 문단\n\n둘째 문단입니다", duration=2.5)], wrap=4)
        body = to_webvtt(cues)
        assert body.count(" --> ") == 1
        lines = body[len("WEBVTT\n\n"):].rstrip("\n").split("\n")[1:]
        assert lines and all(line.strip() for line in lines)


class TestSerialisation:
    def test_srt_layout(self):
        cues = [Cue(1, 0.0, 1.5, "첫 줄"), Cue(2, 1.5, 3.25, "둘째 줄")]
        assert to_srt(cues) == (
            "1\n00:00:00,000 --> 00:00:01,500\n첫 줄\n\n"
            "2\n00:00:01,500 --> 00:00:03,250\n둘째 줄\n"
        )

    def test_srt_renumbers_and_skips_blank_cues(self):
        body = to_srt([Cue(7, 0.0, 1.0, "  "), Cue(9, 1.0, 2.0, "내용")])
        assert body.startswith("1\n00:00:01,000")
        assert "9\n" not in body

    def test_srt_of_nothing_is_empty(self):
        assert to_srt([]) == ""

    def test_webvtt_header_and_dot_separator(self):
        body = to_webvtt([Cue(1, 0.0, 1.5, "첫 줄")])
        assert body.startswith("WEBVTT\n\n")
        assert "00:00:00.000 --> 00:00:01.500" in body
        assert to_webvtt([]) == "WEBVTT\n\n"

    def test_detect_cue_format(self):
        assert detect_cue_format("a.srt") == "srt"
        assert detect_cue_format("a.VTT") == "vtt"
        assert detect_cue_format("a.webvtt") == "vtt"
        assert detect_cue_format("a.txt") is None


class TestWebVttEscaping:
    def test_escape_vtt_text_escapes_markup_characters(self):
        assert escape_vtt_text("3<5 & A-->B") == "3&lt;5 &amp; A--&gt;B"
        assert escape_vtt_text("<i>italic</i>") == "&lt;i&gt;italic&lt;/i&gt;"
        assert escape_vtt_text("평범한 한글 자막") == "평범한 한글 자막"
        assert escape_vtt_text("A&B<C>D") == "A&amp;B&lt;C&gt;D"

    def test_escape_vtt_text_does_not_double_escape(self):
        # '&' is replaced first, so the '&' of '&lt;' stays part of the entity.
        assert escape_vtt_text("&lt;tag&gt;") == "&amp;lt;tag&amp;gt;"

    def test_escape_vtt_text_keeps_newlines(self):
        assert escape_vtt_text("첫 줄 <x>\n둘째 & 줄") == "첫 줄 &lt;x&gt;\n둘째 &amp; 줄"

    def test_escape_vtt_text_is_exported_from_the_package(self):
        import kr_shorts_kit

        assert kr_shorts_kit.escape_vtt_text is escape_vtt_text
        assert "escape_vtt_text" in kr_shorts_kit.__all__

    def test_webvtt_escapes_cue_payload_but_srt_keeps_it_literal(self):
        cues = [Cue(1, 0.0, 1.5, "3<5 & A-->B")]
        vtt = to_webvtt(cues)
        assert "3&lt;5 &amp; A--&gt;B" in vtt
        assert "3<5 & A-->B" not in vtt
        assert vtt.count(" --> ") == 1
        srt = to_srt(cues)
        assert "3<5 & A-->B" in srt

    def test_webvtt_escapes_every_line_of_a_wrapped_cue(self):
        cues = [Cue(1, 0.0, 2.0, "A&B 줄\n<둘째> 줄")]
        block = to_webvtt(cues)[len("WEBVTT\n\n"):]
        assert "A&amp;B 줄" in block
        assert "&lt;둘째&gt; 줄" in block

    def test_webvtt_still_escapes_after_a_script_round_trip(self, tmp_path):
        # The loader strips emoji but keeps ASCII '<', '>' and '&', so they can
        # reach the caption writer straight from script.json.
        script = tmp_path / "s.json"
        script.write_text(
            json.dumps(
                {
                    "title": "기호 테스트",
                    "scenes": [
                        {"id": "01", "text": "3<5면 A&B로 표시!", "image": "a.jpg", "duration": 1.0}
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        loaded = load_script(script)
        body = to_webvtt(build_cues(loaded.scenes, tail_pad=loaded.tail_pad))
        assert "3&lt;5면 A&amp;B로 표시!" in body


class TestWriteCaptions:
    def test_suffix_picks_the_format(self, tmp_path):
        cues = [Cue(1, 0.0, 1.0, "자막")]
        srt = write_captions(cues, tmp_path / "cap.srt")
        vtt = write_captions(cues, tmp_path / "cap.vtt")
        assert srt.read_text(encoding="utf-8").startswith("1\n")
        assert vtt.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_explicit_format_overrides_suffix(self, tmp_path):
        path = write_captions([Cue(1, 0.0, 1.0, "자막")], tmp_path / "cap.txt", format="vtt")
        assert path.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_unknown_suffix_without_format_raises(self, tmp_path):
        with pytest.raises(ValueError):
            write_captions([Cue(1, 0.0, 1.0, "자막")], tmp_path / "cap.txt")

    def test_unknown_format_raises(self, tmp_path):
        with pytest.raises(ValueError):
            write_captions([Cue(1, 0.0, 1.0, "자막")], tmp_path / "cap.srt", format="ass")

    def test_directories_are_created(self, tmp_path):
        path = write_captions([Cue(1, 0.0, 1.0, "자막")], tmp_path / "deep" / "nest" / "cap.srt")
        assert path.exists()


class TestTimelineMatchesVideo:
    def test_last_cue_ends_with_the_rendered_video(self, tmp_path, make_image, make_tone):
        first = make_tone(tmp_path / "01.wav", seconds=0.8, frequency=440)
        second = make_tone(tmp_path / "02.wav", seconds=1.0, frequency=660)
        scenes = [
            CaptionScene("첫 장면", audio=first),
            CaptionScene("둘째 장면", audio=second),
        ]
        cues = build_cues(scenes)
        result = build_video(
            [
                RenderScene(image=make_image(tmp_path / "01.jpg"), audio=first),
                RenderScene(image=make_image(tmp_path / "02.jpg"), audio=second),
            ],
            tmp_path / "out.mp4",
            ratio="4:5",
            fps=24,
        )
        assert cues[-1].end == pytest.approx(result.duration, abs=0.01)


SCRIPT = {
    "title": "자막 테스트",
    "tail_pad": 0.35,
    "scenes": [
        {"id": "01", "text": "첫 번째 자막입니다.", "image": "images/01.jpg", "duration": 2.0},
        {"id": "02", "text": "두 번째 자막입니다.", "image": "images/02.jpg", "duration": 1.5},
        {"id": "03", "text": "자막 없이 지나가는 장면", "image": "images/03.jpg", "duration": 1.0, "subtitle": False},
    ],
}

#: Scenes without ``duration``: cue lengths then come from the narration audio.
AUDIO_SCRIPT = {
    "title": "내레이션 길이 테스트",
    "tail_pad": 0.35,
    "scenes": [
        {"id": "01", "text": "첫 번째 자막입니다.", "image": "images/01.jpg"},
        {"id": "02", "text": "두 번째 자막입니다.", "image": "images/02.jpg"},
    ],
}


def cue_times(body: str) -> list[tuple[float, float]]:
    """Read ``(start, end)`` seconds out of SRT or VTT text."""
    pattern = (
        r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3}) --> (\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
    )

    def seconds(hours, minutes, secs, millis) -> float:
        return int(hours) * 3600 + int(minutes) * 60 + int(secs) + int(millis) / 1000

    return [
        (seconds(*match[:4]), seconds(*match[4:]))
        for match in re.findall(pattern, body)
    ]


def write_script(tmp_path, data=None):
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data or SCRIPT, ensure_ascii=False), encoding="utf-8")
    return path


class TestSubtitlesCommand:
    def test_writes_srt_next_to_the_requested_output(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out)]) == 0
        body = out.read_text(encoding="utf-8")
        assert "00:00:00,000 --> 00:00:02,000" in body
        assert "첫 번째 자막입니다." in body
        assert "자막 없이" not in body
        printed = capsys.readouterr().out
        assert "3 cues" not in printed  # the hidden scene is not captioned
        assert "2 cues" in printed

    def test_default_output_path_uses_the_title(self, tmp_path, capsys, monkeypatch):
        script = write_script(tmp_path)
        monkeypatch.chdir(tmp_path)
        assert main(["subtitles", str(script), "-q"]) == 0
        out = (tmp_path / "output" / "자막_테스트.srt").read_text(encoding="utf-8")
        assert "00:00:02,000 --> 00:00:03,500" in out
        capsys.readouterr()

    def test_quiet_prints_only_the_path(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.vtt"
        assert main(["subtitles", str(script), "-o", str(out), "-q"]) == 0
        printed = capsys.readouterr().out.strip()
        assert printed == str(out)

    def test_format_flag_rewrites_the_suffix(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--format", "vtt", "-q"]) == 0
        capsys.readouterr()
        written = tmp_path / "cap.vtt"
        assert written.exists() and not out.exists()
        assert written.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_include_hidden_adds_the_silent_scene(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--include-hidden", "-q"]) == 0
        capsys.readouterr()
        assert "자막 없이 지나가는 장면" in out.read_text(encoding="utf-8")

    def test_wrap_option_breaks_long_cues(self, tmp_path, capsys):
        script = write_script(
            tmp_path,
            data={
                "title": "줄바꿈 테스트",
                "scenes": [
                    {
                        "id": "01",
                        "text": "12월에 놓치면 그냥 사라지는 청년 혜택 세 가지입니다",
                        "image": "a.jpg",
                        "duration": 4.0,
                    }
                ],
            },
        )
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--wrap", "12", "-q"]) == 0
        capsys.readouterr()
        lines = [
            line
            for block in out.read_text(encoding="utf-8").split("\n\n")
            for line in block.split("\n")[2:]
        ]
        assert len(lines) >= 2
        assert all(measure_text_width(line) <= 12.2 for line in lines)

    def test_audio_dir_times_cues_to_the_narration(self, tmp_path, capsys, make_tone):
        script = write_script(tmp_path, data=AUDIO_SCRIPT)
        audio_dir = tmp_path / "vo"
        audio_dir.mkdir()
        make_tone(audio_dir / "01.wav", seconds=1.0)
        make_tone(audio_dir / "02.wav", seconds=0.8)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--audio-dir", str(audio_dir), "-q"]) == 0
        capsys.readouterr()
        times = cue_times(out.read_text(encoding="utf-8"))
        assert len(times) == 2
        # 1.0 s audio + 0.35 s tail pad, then 0.8 s + 0.35 s
        assert times[0][0] == 0.0
        assert times[0][1] == pytest.approx(1.35, abs=0.1)
        assert times[1][0] == times[0][1]
        assert times[1][1] == pytest.approx(2.5, abs=0.15)

    def test_audio_dir_without_a_file_still_writes_and_hints(
        self, tmp_path, capsys, make_tone
    ):
        script = write_script(tmp_path, data=AUDIO_SCRIPT)
        audio_dir = tmp_path / "vo"
        audio_dir.mkdir()
        make_tone(audio_dir / "01.wav", seconds=1.0)
        out = tmp_path / "cap.srt"
        code = main(["subtitles", str(script), "-o", str(out), "--audio-dir", str(audio_dir)])
        assert code == 0
        assert "no narration for scene(s): 02" in capsys.readouterr().err

    def test_bad_script_returns_2(self, tmp_path, capsys):
        path = tmp_path / "broken.json"
        path.write_text("{nope", encoding="utf-8")
        assert main(["subtitles", str(path)]) == 2
        assert "not valid JSON" in capsys.readouterr().err

    def test_missing_script_returns_2(self, tmp_path, capsys):
        assert main(["subtitles", str(tmp_path / "none.json")]) == 2
        assert "script not found" in capsys.readouterr().err

    def test_invalid_wrap_returns_2(self, tmp_path, capsys):
        script = write_script(tmp_path)
        assert main(["subtitles", str(script), "--wrap", "0"]) == 2
        assert "--wrap" in capsys.readouterr().err

    def test_script_without_captions_returns_2(self, tmp_path, capsys):
        script = write_script(
            tmp_path,
            data={
                "title": "빈 자막",
                "scenes": [
                    {"id": "01", "text": "숨김", "image": "a.jpg", "subtitle": False}
                ],
            },
        )
        assert main(["subtitles", str(script)]) == 2
        assert "nothing to caption" in capsys.readouterr().err

    def test_help_lists_subtitles(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["--help"])
        assert excinfo.value.code == 0
        assert "subtitles" in capsys.readouterr().out

    def test_existing_folder_output_writes_title_inside_it(self, tmp_path, capsys):
        script = write_script(tmp_path)
        folder = tmp_path / "caps"
        folder.mkdir()
        assert main(["subtitles", str(script), "-o", str(folder), "-q"]) == 0
        written = folder / "자막_테스트.srt"
        assert written.exists()
        assert not (tmp_path / "caps.srt").exists()
        assert capsys.readouterr().out.strip() == str(written)

    def test_trailing_slash_makes_a_folder_even_before_it_exists(self, tmp_path, capsys):
        script = write_script(tmp_path)
        target = str(tmp_path / "newcaps") + "/"
        assert main(["subtitles", str(script), "-o", target, "--format", "vtt", "-q"]) == 0
        written = tmp_path / "newcaps" / "자막_테스트.vtt"
        assert written.exists()
        assert written.read_text(encoding="utf-8").startswith("WEBVTT")
        assert capsys.readouterr().out.strip() == str(written)

    def test_folder_output_with_format_flag_uses_the_format_suffix(self, tmp_path, capsys):
        script = write_script(tmp_path)
        folder = tmp_path / "caps"
        folder.mkdir()
        assert main(["subtitles", str(script), "-o", str(folder), "--format", "vtt", "-q"]) == 0
        assert (folder / "자막_테스트.vtt").exists()
        assert not (folder / "자막_테스트.srt").exists()
        capsys.readouterr()

    def test_suffixless_file_path_still_gets_the_format_appended(self, tmp_path, capsys):
        script = write_script(tmp_path)
        target = tmp_path / "out"
        assert main(["subtitles", str(script), "-o", str(target), "-q"]) == 0
        assert (tmp_path / "out.srt").exists()
        capsys.readouterr()

    def test_json_prints_path_cues_and_totals(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["path"] == str(out)
        assert payload["format"] == "srt"
        assert payload["title"] == "자막 테스트"
        assert payload["cue_count"] == 2
        # The hidden third scene keeps its 1.0 s, so the cues end at 3.5 s.
        assert payload["duration"] == 3.5
        assert payload["wrap"] is None
        assert payload["include_hidden"] is False
        assert payload["cues"] == [
            {"index": 1, "start": 0.0, "end": 2.0, "text": "첫 번째 자막입니다."},
            {"index": 2, "start": 2.0, "end": 3.5, "text": "두 번째 자막입니다."},
        ]
        assert payload["guessed"] == []
        assert payload["missing_audio"] == []

    def test_json_reports_guessed_scenes_without_a_duration(self, tmp_path, capsys):
        script = write_script(tmp_path, data=AUDIO_SCRIPT)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--json"]) == 0
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert payload["guessed"] == ["01", "02"]
        assert payload["duration"] == 6.0
        assert captured.err == ""

    def test_json_with_audio_dir_lists_missing_narration(self, tmp_path, capsys, make_tone):
        script = write_script(tmp_path, data=AUDIO_SCRIPT)
        audio_dir = tmp_path / "vo"
        audio_dir.mkdir()
        make_tone(audio_dir / "01.wav", seconds=1.0)
        out = tmp_path / "cap.vtt"
        assert main(
            ["subtitles", str(script), "-o", str(out), "--audio-dir", str(audio_dir), "--json"]
        ) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["format"] == "vtt"
        assert payload["missing_audio"] == ["02"]
        assert payload["guessed"] == ["02"]
        assert payload["cues"][0]["end"] == pytest.approx(1.35, abs=0.1)
        assert out.read_text(encoding="utf-8").startswith("WEBVTT")

    def test_json_reflects_wrap_and_hidden_flags(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(
            ["subtitles", str(script), "-o", str(out), "--wrap", "6", "--include-hidden", "--json"]
        ) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["wrap"] == 6
        assert payload["include_hidden"] is True
        assert payload["cue_count"] == 3
        assert payload["duration"] == 4.5
        assert all("\n" in cue["text"] or len(cue["text"]) <= 8 for cue in payload["cues"])

    def test_json_quiet_still_prints_json(self, tmp_path, capsys):
        script = write_script(tmp_path)
        out = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(out), "--json", "-q"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["cue_count"] == 2

    def test_help_lists_json_option(self, capsys):
        with pytest.raises(SystemExit):
            main(["subtitles", "--help"])
        assert "--json" in capsys.readouterr().out

    def test_vtt_file_escapes_special_characters_end_to_end(self, tmp_path, capsys):
        script = write_script(
            tmp_path,
            data={
                "title": "기호",
                "scenes": [
                    {"id": "01", "text": "3<5 & A-->B", "image": "a.jpg", "duration": 1.0}
                ],
            },
        )
        out = tmp_path / "cap.vtt"
        assert main(["subtitles", str(script), "-o", str(out), "-q"]) == 0
        body = out.read_text(encoding="utf-8")
        assert "3&lt;5 &amp; A--&gt;B" in body
        assert "3<5" not in body
        # SRT keeps the characters literal.
        srt = tmp_path / "cap.srt"
        assert main(["subtitles", str(script), "-o", str(srt), "-q"]) == 0
        assert "3<5 & A-->B" in srt.read_text(encoding="utf-8")
        capsys.readouterr()
