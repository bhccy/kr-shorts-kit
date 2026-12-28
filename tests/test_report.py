"""Tests for ``kr-shorts report`` — the single-file HTML preflight report."""

from __future__ import annotations

import json
import re
from html import unescape

import pytest

from kr_shorts_kit import (
    collect_report,
    overlay_layout,
    render_report_html,
    safe_guides,
    write_report_html,
)
from kr_shorts_kit.script import ScriptError
from kr_shorts_kit.subtitle import wrap_korean_lines

SHORT_TEXT = "첫 번째 장면 자막입니다."
LONG_TEXT = (
    "주말에 걸을 만한 우리 동네 산책 코스 세 곳을 골라 봤습니다. "
    "첫 번째는 물길을 따라 이어지는 완만한 길이고, 두 번째는 나무 그늘이 많은 숲길입니다."
)
THREE_LINE_TEXT = "주말에 걸을 만한 우리 동네 산책 코스, 세 곳만 골라 봤습니다."


def write_script(tmp_path, scenes=None, **overrides):
    data = {
        "title": "점검 리포트 테스트",
        "ratio": "9:16",
        "scenes": scenes
        if scenes is not None
        else [
            {"id": "01", "text": SHORT_TEXT, "image": "images/01.jpg", "duration": 3.0},
            {"id": "02", "text": "두 번째 장면 자막입니다.", "image": "images/02.jpg"},
        ],
    }
    data.update(overrides)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def write_images(tmp_path, count=2):
    folder = tmp_path / "images"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(1, count + 1):
        (folder / f"{index:02d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")


class TestGeometry:
    def test_overlay_layout_matches_the_renderer(self):
        tall = overlay_layout("9:16")
        assert tall["width"] == 1080 and tall["height"] == 1920
        assert tall["font_size"] == 72 and tall["margin"] == 80
        assert tall["wrap_width"] == pytest.approx(920 / 72, abs=1e-6)

        feed = overlay_layout("4:5")
        assert feed["font_size"] == 64 and feed["margin"] == 64
        assert feed["wrap_width"] == pytest.approx(952 / 64, abs=1e-6)

    def test_overlay_layout_rejects_unknown_ratio(self):
        with pytest.raises(ValueError):
            overlay_layout("16:9")

    def test_safe_guides_for_9_16(self):
        guides = safe_guides("9:16")
        assert guides["top"] == 0.10 and guides["bottom"] == 0.25
        grid = guides["grid"]
        assert grid == {"left": 0.0, "top": 0.125, "width": 1.0, "height": 0.75}

    def test_safe_guides_for_4_5(self):
        grid = safe_guides("4:5")["grid"]
        assert grid["left"] == pytest.approx(0.03125)
        assert grid["width"] == pytest.approx(0.9375)
        assert grid["top"] == 0.0 and grid["height"] == 1.0

    def test_safe_guides_rejects_unknown_ratio(self):
        with pytest.raises(ValueError):
            safe_guides("1:1")


class TestCollectReport:
    def test_clean_script_collects_frames_and_timeline(self, tmp_path):
        write_images(tmp_path)
        script = write_script(tmp_path)
        data = collect_report(script)
        assert data["ok"] is True
        assert data["errors"] == 0 and data["warnings"] == 0
        assert data["title"] == "점검 리포트 테스트"
        assert data["ratio"] == "9:16"
        assert data["scene_count"] == 2 and data["cue_count"] == 2
        assert data["estimated_duration"] == pytest.approx(3.0 + 3.0)
        assert data["overlay_overflows"] == 0
        assert data["issues"] == [] and data["global_issues"] == []

        first, second = data["scenes"]
        assert first["index"] == 1 and first["id"] == "01"
        assert first["text"] == SHORT_TEXT and first["raw_text"] == SHORT_TEXT
        assert first["duration"] == 3.0 and first["start"] == 0.0 and first["end"] == 3.0
        assert first["cue"] == {"index": 1, "start": 0.0, "end": 3.0}
        assert first["position"] == "bottom"
        assert first["caption_lines"] and first["overlay_lines"]
        assert "\n".join(first["overlay_lines"]) == wrap_korean_lines(
            SHORT_TEXT, data["overlay_layout"]["wrap_width"]
        )
        assert second["start"] == 3.0 and second["end"] == 6.0
        assert second["cue"]["index"] == 2

    def test_issues_are_attached_to_their_scene_and_script(self, tmp_path):
        write_images(tmp_path)
        scenes = [
            {"id": "01", "text": "혜택 🔥", "image": "images/01.jpg", "durtion": 2, "duration": 0.2},
            {"id": "01", "text": SHORT_TEXT, "image": "images/02.jpg"},
        ]
        script = write_script(tmp_path, scenes=scenes, titel="오타")
        data = collect_report(script)
        assert data["ok"] is False and data["errors"] == 1
        global_codes = [issue["code"] for issue in data["global_issues"]]
        assert global_codes == ["unknown-key"]
        assert "did you mean 'title'?" in data["global_issues"][0]["message"]
        first_codes = [issue["code"] for issue in data["scenes"][0]["issues"]]
        assert first_codes == ["unknown-key", "unsupported-chars", "clamped-duration"]
        second_codes = [issue["code"] for issue in data["scenes"][1]["issues"]]
        assert second_codes == ["duplicate-id"]
        assert data["scenes"][0]["duration"] == 0.6  # clamped like the renderer
        assert data["scenes"][0]["dropped_text"] == ["🔥"]
        assert [issue["code"] for issue in data["issues"]].count("unknown-key") == 2

    def test_overlay_overflow_is_flagged_beyond_the_lint_rule(self, tmp_path):
        write_images(tmp_path, 1)
        script = write_script(tmp_path, scenes=[{"id": "01", "text": THREE_LINE_TEXT, "image": "images/01.jpg"}])
        data = collect_report(script)
        # 20-char lint width fits in 2 lines; the 12.78-char render width does not.
        assert data["warnings"] == 0 and data["issues"] == []
        scene = data["scenes"][0]
        assert len(scene["caption_lines"]) <= 2
        assert len(scene["overlay_lines"]) == 3
        assert scene["overlay_overflow"] is True
        assert data["overlay_overflows"] == 1

    def test_long_text_has_both_lint_and_overlay_overflow(self, tmp_path):
        write_images(tmp_path, 1)
        script = write_script(tmp_path, scenes=[{"id": "01", "text": LONG_TEXT, "image": "images/01.jpg"}])
        data = collect_report(script)
        assert [issue["code"] for issue in data["issues"]] == ["caption-overflow"]
        assert data["scenes"][0]["overlay_overflow"] is True

    def test_scene_positions_hidden_subtitles_and_badges(self, tmp_path):
        write_images(tmp_path, 2)
        scenes = [
            {
                "id": "01",
                "text": SHORT_TEXT,
                "badge": "저장 필수 🌟",
                "image": "images/01.jpg",
                "subtitle_position": "center",
                "duration": 2.5,
            },
            {"id": "02", "text": "숨긴 장면입니다.", "image": "images/02.jpg", "subtitle": False},
        ]
        script = write_script(tmp_path, scenes=scenes, subtitle_position="top", ratio="4:5")
        data = collect_report(script)
        first, second = data["scenes"]
        assert first["position"] == "center" and second["position"] == "top"
        assert first["badge"] == "저장 필수"
        assert first["raw_badge"] == "저장 필수 🌟"
        assert first["dropped_badge"] == ["🌟"]
        assert second["subtitle"] is False
        assert second["caption_lines"] == [] and second["overlay_lines"] == []
        assert second["cue"] is None and second["overlay_overflow"] is False
        assert data["cue_count"] == 1
        assert data["guides"] == safe_guides("4:5")

    def test_audio_dir_measures_narration_like_the_build(self, tmp_path, make_tone):
        write_images(tmp_path)
        script = write_script(
            tmp_path,
            scenes=[
                {"id": "01", "text": SHORT_TEXT, "image": "images/01.jpg"},
                {"id": "02", "text": "두 번째 장면입니다.", "image": "images/02.jpg", "duration": 1.2},
            ],
        )
        audio = tmp_path / "vo"
        audio.mkdir()
        make_tone(audio / "01.wav", seconds=1.0)
        make_tone(audio / "02.wav", seconds=1.0)
        data = collect_report(script, audio_dir=audio)
        first, second = data["scenes"]
        assert first["duration"] == pytest.approx(1.0 + 0.35)
        assert first["end"] == pytest.approx(1.35)
        assert second["duration"] == 1.2
        assert data["estimated_duration"] == pytest.approx(1.35 + 1.2)

    def test_missing_files_become_lint_errors_unless_skipped(self, tmp_path):
        script = write_script(tmp_path)
        data = collect_report(script)
        assert data["ok"] is False
        assert [issue["code"] for issue in data["issues"]].count("missing-image") == 2
        skipped = collect_report(script, check_files=False)
        assert skipped["ok"] is True and skipped["issues"] == []

    def test_overlay_path_is_reported(self, tmp_path):
        write_images(tmp_path, 1)
        (tmp_path / "overlays").mkdir()
        (tmp_path / "overlays" / "01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        scenes = [{"id": "01", "text": SHORT_TEXT, "image": "images/01.jpg", "overlay": "overlays/01.png"}]
        data = collect_report(write_script(tmp_path, scenes=scenes), check_files=False)
        assert data["scenes"][0]["overlay"] == "overlays/01.png"
        assert data["scenes"][0]["overlay_exists"] is True

    def test_broken_script_and_bad_arguments_raise(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{nope", encoding="utf-8")
        with pytest.raises(ScriptError):
            collect_report(bad)
        script = write_script(tmp_path)
        with pytest.raises(ValueError):
            collect_report(script, check_files=False, caption_width=0)
        with pytest.raises(ValueError):
            collect_report(script, check_files=False, max_caption_lines=0)


class TestReportHtml:
    def _html(self, tmp_path, **kwargs):
        write_images(tmp_path)
        script = write_script(tmp_path, **kwargs)
        return render_report_html(collect_report(script))

    def test_html_is_self_contained(self, tmp_path):
        body = self._html(tmp_path)
        assert body.startswith("<!DOCTYPE html>")
        for pattern in ("<script src", "<link", "<iframe", "@import", "url(", "http://", "https://"):
            assert pattern not in body, pattern
        assert "<style>" in body and "<script>" in body
        assert 'id="report"' in body and 'id="toggle-guides"' in body
        assert 'data-pos-btn="top"' in body and 'data-pos-btn="scene"' in body

    def test_html_shows_frames_guides_and_scene_data(self, tmp_path):
        scenes = [
            {
                "id": "01",
                "text": THREE_LINE_TEXT,
                "badge": "주말 산책",
                "image": "images/01.jpg",
                "subtitle_position": "top",
                "duration": 3.4,
            }
        ]
        body = self._html(tmp_path, scenes=scenes)
        assert 'class="stage" data-ratio="9:16" data-pos="top"' in body
        assert "height: 10.0000%" in body and "height: 25.0000%" in body
        assert "top: 12.5000%" in body and "height: 75.0000%" in body
        assert "프로필 그리드 3:4" in body and "하단 UI" in body
        assert "주말 산책" in body
        assert "렌더 폭 기준 자막이 3줄입니다" in body
        assert "렌더 줄 넘침" in body
        assert "3.4000%" not in body and "scene-check" not in body

    def test_html_shows_issues_and_stats(self, tmp_path):
        scenes = [
            {"id": "01", "text": "혜택 🔥", "image": "images/01.jpg", "durtion": 2, "duration": 0.2},
            {"id": "01", "text": LONG_TEXT, "image": "images/02.jpg"},
        ]
        write_images(tmp_path)
        script = write_script(tmp_path, scenes=scenes, titel="오타")
        data = collect_report(script)
        body = unescape(render_report_html(data))
        assert "오류 1건 · 확인 필요" in body
        assert "unknown-key" in body and "did you mean 'title'?" in body
        assert "unsupported-chars" in body and "clamped-duration" in body
        assert "duplicate-id" in body and "caption-overflow" in body
        assert "<mark>🔥</mark>" in body
        assert "After — 자막에 실제로 그려지는 글자" in body
        assert "스크립트 전체" in body
        assert 'class="seg err"' in body

    def test_html_escapes_user_text_everywhere(self, tmp_path):
        evil = '<script>alert("x")</script> & "quote"'
        scenes = [
            {
                "id": "<b>id</b>",
                "text": f"안녕 {evil} 끝",
                "badge": "<img src=x onerror=alert(1)>",
                "image": "images/01.jpg",
                "duration": 2.0,
            }
        ]
        write_images(tmp_path, 1)
        script = write_script(tmp_path, scenes=scenes)
        body = render_report_html(collect_report(script), title=evil)
        assert "<script>alert" not in body
        assert "<img src=x" not in body
        assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in body
        assert "&lt;img src=x onerror=alert(1)&gt;" in body
        assert "&lt;b&gt;id&lt;/b&gt;" in body

    def test_title_override_and_4_5_guide(self, tmp_path):
        write_images(tmp_path)
        script = write_script(tmp_path, ratio="4:5")
        body = render_report_html(collect_report(script), title="내 점검표")
        assert "<h1>내 점검표</h1>" in body
        assert 'data-ratio="4:5"' in body
        assert "left: 3.1250%" in body and "width: 93.7500%" in body
        assert "5.9259cqw" in body
        assert "<h1>점검 리포트 테스트</h1>" not in body

    def test_write_report_html_creates_parent_folders(self, tmp_path):
        write_images(tmp_path)
        script = write_script(tmp_path)
        data = collect_report(script)
        target = tmp_path / "nested" / "deeper" / "report.html"
        written = write_report_html(data, target)
        assert written == target and target.exists()
        assert target.read_text(encoding="utf-8") == render_report_html(data)

    def test_hidden_scene_and_overlay_note(self, tmp_path):
        write_images(tmp_path, 1)
        scenes = [
            {"id": "01", "text": SHORT_TEXT, "image": "images/01.jpg", "subtitle": False},
            {"id": "02", "text": SHORT_TEXT, "image": "images/02.jpg", "overlay": "overlays/02.png"},
        ]
        write_images(tmp_path, 2)
        body = render_report_html(collect_report(write_script(tmp_path, scenes=scenes)))
        assert "subtitle: false" in body
        assert "미리 만든 오버레이 사용: overlays/02.png (파일 없음" in body
        assert re.search(r"자막 없음", body)
