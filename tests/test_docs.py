"""Tests for the offline demo (``docs/index.html``) and README top section."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PIL import Image

from kr_shorts_kit import __version__, build_cues, collect_report, load_script, to_srt, to_webvtt
from kr_shorts_kit.captions import CUE_FORMATS
from kr_shorts_kit.lint import (
    DEFAULT_CAPTION_WIDTH,
    DEFAULT_MAX_CAPTION_LINES,
    lint_script,
)
from kr_shorts_kit.render import (
    DEFAULT_BGM_VOLUME,
    DEFAULT_FADE,
    DEFAULT_FPS,
    DEFAULT_SCENE_DURATION,
    DEFAULT_TAIL_PAD,
    MIN_SCENE_DURATION,
)
from kr_shorts_kit.report import GRID_RATIO, overlay_layout, safe_guides
from kr_shorts_kit.script import (
    RATE_PATTERN,
    SCENE_KEYS,
    TOP_LEVEL_KEYS,
    VOICE_PATTERN,
    ScriptError,
    load_script,
)
from kr_shorts_kit.subtitle import (
    BADGE_FONT_RATIO,
    BADGE_MIN_FONT_RATIO,
    RATIO_SIZES,
    SUBTITLE_POSITIONS,
    _ALLOWED_SYMBOLS,
)
from kr_shorts_kit.tts import DEFAULT_RATE, DEFAULT_VOICE

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "index.html"
PREVIEW = ROOT / "docs" / "preview.png"
README = ROOT / "README.md"
CHANGELOG = ROOT / "CHANGELOG.md"


def demo_html() -> str:
    return DEMO.read_text(encoding="utf-8")


def demo_data() -> dict:
    html = demo_html()
    match = re.search(
        r'<script id="ksk-data" type="application/json">(.*?)</script>', html, re.S
    )
    assert match, "embedded ksk-data JSON block missing"
    return json.loads(match.group(1).replace("<\\/", "</"))


def demo_script() -> str:
    blocks = re.findall(r"<script>(.*?)</script>", demo_html(), re.S)
    assert len(blocks) == 1
    return blocks[0]


class TestDemoFile:
    def test_single_file_demo_exists(self):
        assert DEMO.exists()
        html = demo_html()
        assert html.startswith("<!DOCTYPE html>") and html.rstrip().endswith("</html>")
        assert '<meta charset="utf-8">' in html

    def test_no_external_resources(self):
        html = demo_html()
        for pattern in (
            "<script src",
            "<link",
            "<iframe",
            "@import",
            "url(",
            "http://",
            "https://",
            "src=",
            "href=",
            "fetch(",
            "XMLHttpRequest",
            "WebSocket",
            "eval(",
            "document.write",
        ):
            assert pattern not in html, pattern

    def test_no_personal_data_or_workspace_paths(self):
        html = demo_html()
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", html)
        assert not re.search(r"01[016789]-?\d{3,4}-?\d{4}", html)
        for needle in ("/" + "work" + "space", "/home/", "C:\\Users", "/Users/"):
            assert needle not in html

    def test_ui_hooks_and_value_copy(self):
        html = demo_html()
        for hook in (
            'id="script-input"',
            'id="run-btn"',
            'id="status"',
            'id="stats"',
            'id="issues"',
            'id="scenes"',
            'id="caption-width"',
            'id="max-lines"',
            'id="toggle-guides"',
            'id="ksk-data"',
            'id="caption-export"',
            'id="caption-out"',
            'id="caption-meta"',
            'id="wrap-cues"',
            'id="cap-srt"',
            'id="cap-vtt"',
            'id="cap-copy"',
            'id="cap-download"',
            "오프라인 데모",
            "외부 요청 0건",
            "프로필 그리드 3:4",
            "상단 UI",
            "하단 UI",
        ):
            assert hook in html, hook
        script = demo_script()
        for fn in (
            "function stripUnsupportedChars",
            "function findUnsupportedChars",
            "function measureTextWidth",
            "function wrapKoreanLines",
            "function getCloseMatches",
            "function validateScript",
            "function buildReport",
            "function escapeVttText",
            "function formatTimestamp",
            "function buildCues",
            "function toSrt",
            "function toWebVtt",
            "function buildCaptions",
        ):
            assert fn in script, fn

    def test_cases_cover_lint_codes(self):
        data = demo_data()
        ids = [case["id"] for case in data["cases"]]
        assert ids == ["clean", "problems", "feed45", "broken"]
        all_codes = {
            issue["code"]
            for case in data["cases"]
            for issue in case["expect"].get("issues", [])
        }
        assert {
            "unknown-key",
            "unsupported-chars",
            "clamped-duration",
            "duplicate-id",
            "caption-overflow",
        } <= all_codes
        clean = next(case for case in data["cases"] if case["id"] == "clean")
        assert clean["expect"]["issues"] == [] and clean["expect"]["ok"] is True
        problems = next(case for case in data["cases"] if case["id"] == "problems")
        assert problems["expect"]["overlayOverflows"] >= 1
        assert problems["expect"]["positions"] == ["bottom", "bottom", "bottom"]


class TestDemoDataMatchesPython:
    def test_constants_match_python(self):
        const = demo_data()["constants"]
        assert const["version"] == __version__
        assert const["ratioSizes"] == {k: list(v) for k, v in RATIO_SIZES.items()}
        assert const["subtitlePositions"] == list(SUBTITLE_POSITIONS)
        assert const["topLevelKeys"] == list(TOP_LEVEL_KEYS)
        assert const["sceneKeys"] == list(SCENE_KEYS)
        assert const["defaults"] == {
            "ratio": "9:16",
            "voice": DEFAULT_VOICE,
            "rate": DEFAULT_RATE,
            "bgmVolume": DEFAULT_BGM_VOLUME,
            "fps": DEFAULT_FPS,
            "fade": DEFAULT_FADE,
            "tailPad": DEFAULT_TAIL_PAD,
            "subtitlePosition": "bottom",
        }
        assert const["ratePattern"] == RATE_PATTERN.pattern
        assert const["voicePattern"] == VOICE_PATTERN.pattern
        assert set(const["allowedSymbols"]) == _ALLOWED_SYMBOLS
        assert const["minSceneDuration"] == MIN_SCENE_DURATION
        assert const["defaultSceneDuration"] == DEFAULT_SCENE_DURATION
        assert const["defaultCaptionWidth"] == DEFAULT_CAPTION_WIDTH
        assert const["defaultMaxCaptionLines"] == DEFAULT_MAX_CAPTION_LINES
        assert const["cueFormats"] == list(CUE_FORMATS)
        assert const["overlay"] == {r: overlay_layout(r) for r in RATIO_SIZES}
        assert const["guides"] == {r: safe_guides(r) for r in RATIO_SIZES}
        assert const["gridRatio"] == list(GRID_RATIO)
        assert const["badgeFontRatio"] == BADGE_FONT_RATIO
        assert const["badgeMinFontRatio"] == BADGE_MIN_FONT_RATIO

    @pytest.mark.parametrize(
        "case_id",
        ["clean", "problems", "feed45", "broken"],
    )
    def test_case_expectations_match_python(self, tmp_path, case_id):
        case = next(c for c in demo_data()["cases"] if c["id"] == case_id)
        script = tmp_path / "script.json"
        script.write_text(json.dumps(case["script"], ensure_ascii=False), encoding="utf-8")
        expect = case["expect"]
        if "fatalContains" in expect:
            with pytest.raises(ScriptError) as excinfo:
                load_script(script)
            assert expect["fatalContains"] in str(excinfo.value)
            return
        report = lint_script(script, check_files=False)
        data = collect_report(script, check_files=False)
        loaded = load_script(script)
        cues = build_cues(loaded.scenes, tail_pad=loaded.tail_pad)
        report_script_slug = loaded.slug
        expected_srt = to_srt(cues)
        expected_vtt = to_webvtt(cues)
        assert expect["ok"] == report.ok
        assert expect["errors"] == len(report.errors)
        assert expect["warnings"] == len(report.warnings)
        assert expect["sceneCount"] == report.scene_count
        assert expect["cueCount"] == report.cue_count
        assert expect["estimatedDuration"] == report.estimated_duration
        assert expect["overlayOverflows"] == data["overlay_overflows"]
        assert expect["issues"] == data["issues"]
        assert expect["overlayLineCounts"] == [len(s["overlay_lines"]) for s in data["scenes"]]
        assert expect["captionLineCounts"] == [len(s["caption_lines"]) for s in data["scenes"]]
        assert expect["positions"] == [s["position"] for s in data["scenes"]]
        assert expect["captionSlug"] == report_script_slug
        assert expect["srt"] == expected_srt
        assert expect["vtt"] == expected_vtt


class TestPreviewAndBadges:
    def test_preview_png_is_1200x800(self):
        assert PREVIEW.exists()
        with Image.open(PREVIEW) as image:
            assert image.size == (1200, 800)
            assert image.format == "PNG"

    def test_preview_png_is_not_blank(self):
        with Image.open(PREVIEW) as image:
            assert image.convert("RGB").getbbox() is not None

    def test_readme_keeps_the_firstseon_badge_line(self):
        text = README.read_text(encoding="utf-8")
        head = text[:1500]
        assert "[![Python]" in head
        assert "[![License: MIT]" in head
        assert "[![첫선 제1회 출품작](https://cheotseon.com/assets/expo/badge-1st.svg?v=2)]" in head
        assert "https://cheotseon.com/?booth=entry-mxtqfa4y-3x0ga&utm_source=badge&utm_medium=embed" in head
        assert head.index("[![Python]") < head.index("[![License: MIT]") < head.index("첫선 제1회 출품작")

    def test_readme_top_puts_value_summary_preview_and_links_first(self):
        text = README.read_text(encoding="utf-8")
        badge = text.index("첫선 제1회 출품작")
        preview = text.index("docs/preview.png")
        demo = text.index("docs/index.html")
        before_after = text.index("| Before")
        install = text.index("## 설치")
        assert badge < preview < install
        assert badge < demo < install
        assert badge < before_after < install
        top = text[badge:install]
        assert "3초 요약" in top
        assert "kr-shorts report" in top
        assert "kr-shorts lint" in top
        assert "**대본 JSON 하나 붙여 넣으면" in top

    def test_readme_and_changelog_match_the_version_and_test_count(self):
        text = README.read_text(encoding="utf-8")
        assert f"kr-shorts {__version__}" in text
        assert __version__ in text
        assert "0.6.0" not in text
        assert "325" not in text
        assert "## 렌더 전 점검 리포트" in text
        assert "## 브라우저 데모" in text
        assert "docs/index.html" in text

        changelog = CHANGELOG.read_text(encoding="utf-8")
        assert f"## [{__version__}]" in changelog or f"## {__version__}" in changelog
        assert "0.7.0" in changelog

    def test_pyproject_and_package_versions_agree(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE)
        assert match and match.group(1) == __version__ == "0.8.0"
        const = demo_data()["constants"]
        assert const["version"] == __version__
