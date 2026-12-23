"""Unit tests for Korean text cleanup, line wrapping and overlay PNGs."""

from __future__ import annotations

import pytest
from PIL import Image

from kr_shorts_kit.subtitle import (
    RATIO_SIZES,
    find_unsupported_chars,
    has_unsupported_chars,
    measure_text_width,
    render_overlay,
    save_overlay,
    strip_unsupported_chars,
    wrap_korean_lines,
)


class TestStripUnsupportedChars:
    def test_removes_emoji(self):
        assert strip_unsupported_chars("오늘의 혜택 🔥 3가지!") == "오늘의 혜택 3가지!"
        assert strip_unsupported_chars("좋아요😍😍") == "좋아요"
        assert strip_unsupported_chars("가족👨‍👩‍👧사진") == "가족사진"

    def test_normalises_fullwidth_forms(self):
        assert strip_unsupported_chars("１２３！") == "123!"
        assert strip_unsupported_chars("미터\u00a0표기") == "미터 표기"

    def test_keeps_hangul_ascii_and_allowed_punctuation(self):
        text = "가나다 A-Z 0~9, (괄호) “따옴표” ·가운뎃점· → ₩1,000"
        cleaned = strip_unsupported_chars(text)
        for token in ("가나다", "A-Z", "0~9", "“따옴표”", "·가운뎃점·", "→", "₩1,000"):
            assert token in cleaned

    def test_collapses_whitespace_and_keeps_newlines(self):
        assert strip_unsupported_chars("  첫 줄  \n\n  둘째 줄 ") == "첫 줄\n\n둘째 줄"

    def test_empty_input(self):
        assert strip_unsupported_chars("") == ""
        assert strip_unsupported_chars("   ") == ""

    def test_replacement_per_run(self):
        assert strip_unsupported_chars("좋아요😍🔥최고", replacement=" ") == "좋아요 최고"

    def test_find_unsupported_chars(self):
        assert find_unsupported_chars("좋아요😍🔥") == ["😍", "🔥"]
        assert has_unsupported_chars("평범한 문장") is False


class TestMeasure:
    def test_hangul_is_one_unit(self):
        assert measure_text_width("가나다") == pytest.approx(3.0)
        assert measure_text_width("abc") == pytest.approx(3 * 0.58)
        assert measure_text_width("") == 0


class TestWrapKoreanLines:
    TEXT = "12월에 놓치면 그냥 사라지는 청년 혜택, 딱 세 가지입니다."

    def test_wraps_by_word_and_keeps_content(self):
        wrapped = wrap_korean_lines(self.TEXT, 12)
        lines = wrapped.split("\n")
        assert len(lines) >= 2
        assert all(measure_text_width(line) <= 12 * 1.02 for line in lines)
        assert "".join(lines).replace(" ", "") == self.TEXT.replace(" ", "")

    def test_no_mid_word_break_when_it_fits(self):
        text = "청년 혜택 세 가지를 정리했습니다"
        wrapped = wrap_korean_lines(text, 8)
        assert " ".join(wrapped.split("\n")) == text

    def test_orphan_single_character_is_rebalanced(self):
        # Naive greedy wrapping leaves "아" alone on the second line here.
        wrapped = wrap_korean_lines("가나다라 마바사 아", 8, orphan_guard=False)
        assert wrapped.split("\n")[-1] == "아"

        guarded = wrap_korean_lines("가나다라 마바사 아", 8)
        assert len(guarded.split("\n")[-1]) > 1

    def test_long_word_is_hard_split(self):
        wrapped = wrap_korean_lines("https://example.com/very/long/path", 10)
        lines = wrapped.split("\n")
        assert len(lines) > 1
        assert all(measure_text_width(line) <= 10.1 for line in lines)

    def test_max_lines_truncates_with_ellipsis(self):
        wrapped = wrap_korean_lines(self.TEXT, 10, max_lines=2)
        lines = wrapped.split("\n")
        assert len(lines) == 2
        assert lines[-1].endswith("…")

    def test_explicit_newlines_start_new_paragraph(self):
        wrapped = wrap_korean_lines("첫 문단\n둘째 문단", 20)
        assert wrapped.split("\n") == ["첫 문단", "둘째 문단"]

    def test_blank_text(self):
        assert wrap_korean_lines("", 10) == ""
        assert wrap_korean_lines("   ", 10) == ""

    def test_invalid_width(self):
        with pytest.raises(ValueError):
            wrap_korean_lines("문장", 0)


class TestOverlay:
    def test_ratio_sizes(self):
        assert RATIO_SIZES["9:16"] == (1080, 1920)
        assert RATIO_SIZES["4:5"] == (1080, 1350)

    @pytest.mark.parametrize("ratio,expected", [("9:16", (1080, 1920)), ("4:5", (1080, 1350))])
    def test_overlay_size_and_mode(self, ratio, expected):
        image = render_overlay("12월 청년 혜택 3가지", ratio=ratio)
        assert isinstance(image, Image.Image)
        assert image.size == expected
        assert image.mode == "RGBA"
        assert image.getextrema()[3][1] > 0  # something is drawn

    def test_text_is_actually_drawn(self):
        empty = render_overlay("", scrim=False)
        assert empty.getbbox() is None
        with_text = render_overlay("자막", scrim=False)
        assert with_text.getbbox() is not None

    def test_text_stays_inside_the_canvas(self):
        # Regression: the last line must not be clipped by the bottom edge.
        text = "첫 번째 줄은 길게 쓰고 두 번째 줄도 길게 쓰고 마지막 줄까지 넣습니다"
        image = render_overlay(text, scrim=False, max_lines=4)
        assert image.crop((0, 1908, 1080, 1920)).getbbox() is None

    def test_badge_and_top_position(self):
        image = render_overlay("본문 자막", badge="저장 필수", position="top")
        assert image.getbbox() is not None

    def test_save_overlay_png(self, tmp_path):
        path = save_overlay(tmp_path / "overlay.png", "테스트 자막", ratio="4:5")
        assert path.exists()
        with Image.open(path) as opened:
            assert opened.size == (1080, 1350)

    def test_unknown_ratio(self):
        with pytest.raises(ValueError):
            render_overlay("문장", ratio="1:1")

    def test_unknown_position_is_rejected(self):
        # "middle" used to fall through to bottom without telling anyone.
        with pytest.raises(ValueError) as excinfo:
            render_overlay("문장", position="middle")
        assert "top, center, bottom" in str(excinfo.value)

    def test_all_positions_render(self):
        from kr_shorts_kit.subtitle import SUBTITLE_POSITIONS

        assert SUBTITLE_POSITIONS == ("top", "center", "bottom")
        for position in SUBTITLE_POSITIONS:
            assert render_overlay("문장", position=position).getbbox() is not None

    def test_font_optional(self):
        # No Hangul font on a bare CI box: rendering must still succeed.
        assert find_unsupported_chars("자막") == []
        image = render_overlay("자막", font_path=None)
        assert image.size == (1080, 1920)


class TestBadgeFit:
    def test_long_badge_stays_inside_the_side_margins(self):
        # Regression: a 40-syllable badge was drawn wider than the 1080 px
        # canvas and clipped at both edges.
        image = render_overlay("본문", badge="가" * 40, position="top", scrim=False)
        alpha = image.getchannel("A")
        assert alpha.crop((0, 0, 80, image.height)).getbbox() is None
        assert alpha.crop((1000, 0, 1080, image.height)).getbbox() is None
        assert image.getbbox() is not None

    def test_long_badge_is_shrunk_not_dropped(self):
        short = render_overlay("본문", badge="짧은 배지", position="top", scrim=False)
        long = render_overlay("본문", badge="가" * 30, position="top", scrim=False)
        short_box = short.getbbox()
        long_box = long.getbbox()
        assert long_box[2] - long_box[0] > short_box[2] - short_box[0]
        assert long_box[3] - long_box[1] > 0

    def test_very_long_badge_is_truncated_to_fit(self):
        image = render_overlay("본문", badge="가" * 300, position="top", scrim=False)
        alpha = image.getchannel("A")
        assert alpha.crop((0, 0, 80, image.height)).getbbox() is None
        assert alpha.crop((1000, 0, 1080, image.height)).getbbox() is None
        assert image.getbbox() is not None

    def test_long_badge_fits_in_bottom_position(self):
        image = render_overlay("본문", badge="가" * 40, position="bottom", scrim=False)
        alpha = image.getchannel("A")
        assert alpha.crop((0, 0, 80, image.height)).getbbox() is None
        assert alpha.crop((1000, 0, 1080, image.height)).getbbox() is None

    def test_long_badge_fits_the_4_5_canvas(self):
        image = render_overlay("본문", badge="가" * 40, ratio="4:5", position="top", scrim=False)
        alpha = image.getchannel("A")
        assert alpha.crop((0, 0, 64, image.height)).getbbox() is None
        assert alpha.crop((1016, 0, 1080, image.height)).getbbox() is None

    def test_short_badge_keeps_its_margin(self):
        image = render_overlay("본문", badge="저장", position="top", scrim=False)
        alpha = image.getchannel("A")
        assert alpha.crop((0, 0, 80, image.height)).getbbox() is None

    @pytest.mark.parametrize("align", ["middle", "justify", ""])
    def test_unknown_align_is_rejected(self, align):
        with pytest.raises(ValueError) as excinfo:
            render_overlay("문장", align=align)
        assert "left, center, right" in str(excinfo.value)

    def test_every_alignment_renders(self):
        for align in ("left", "center", "right"):
            assert render_overlay("문장", align=align, scrim=False).getbbox() is not None
