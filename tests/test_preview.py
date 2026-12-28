"""Tests for still-frame previews (``kr-shorts preview``) — Pillow only.

No ffmpeg and no network: a preview is the image scaled/cropped to the canvas
plus the same subtitle overlay ``build`` burns in.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops, ImageDraw

from kr_shorts_kit import preview
from kr_shorts_kit.cli import main
from kr_shorts_kit.preview import PreviewError, fit_image, render_preview, save_preview
from kr_shorts_kit.script import load_script


def write_script(tmp_path, scenes=None, **overrides):
    data = {
        "title": "미리보기 테스트",
        "ratio": "9:16",
        "scenes": scenes
        if scenes is not None
        else [
            {"id": "01", "text": "첫 번째 장면 자막입니다.", "image": "images/01.jpg"},
            {"id": "02", "text": "두 번째 장면 자막입니다.", "image": "images/02.jpg"},
        ],
    }
    data.update(overrides)
    path = tmp_path / "script.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def write_images(tmp_path, make_image, count=2):
    for index in range(1, count + 1):
        make_image(tmp_path / "images" / f"{index:02d}.jpg")


def flat_image(path: Path, size=(540, 960), color=(20, 30, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG", quality=95)
    return path


def differs(first: Image.Image, second: Image.Image) -> bool:
    return ImageChops.difference(first, second).getbbox() is not None


class TestFitImage:
    def test_fills_the_canvas_for_any_aspect(self, tmp_path, make_image):
        for name, size in (("square", (600, 600)), ("wide", (1200, 400)), ("tall", (400, 1200))):
            path = make_image(tmp_path / f"{name}.jpg", size=size)
            fitted = fit_image(path, (1080, 1920))
            assert fitted.size == (1080, 1920)
            assert fitted.mode == "RGB"

    def test_wide_image_is_center_cropped(self, tmp_path):
        image = Image.new("RGB", (1000, 500), (0, 200, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle([200, 0, 799, 499], fill=(220, 20, 20))
        draw.rectangle([800, 0, 999, 499], fill=(20, 20, 220))
        path = tmp_path / "wide.jpg"
        image.save(path, format="JPEG", quality=95)

        fitted = fit_image(path, (400, 400))
        # The crop takes the middle 500 px of 1000 (x 250..750), all red.
        for point in ((0, 0), (200, 200), (399, 399)):
            r, g, b = fitted.getpixel(point)
            assert r > 180 and g < 80 and b < 80

    def test_missing_image_raises_preview_error(self, tmp_path):
        with pytest.raises(PreviewError) as excinfo:
            fit_image(tmp_path / "nope.jpg", (400, 400))
        assert "image not found" in str(excinfo.value)

    def test_unreadable_file_raises_preview_error(self, tmp_path):
        path = tmp_path / "broken.jpg"
        path.write_bytes(b"this is not an image")
        with pytest.raises(PreviewError) as excinfo:
            fit_image(path, (400, 400))
        assert "could not read image" in str(excinfo.value)

    def test_exif_orientation_is_applied(self, tmp_path):
        # A landscape photo whose EXIF tag says "rotate 90° CW": the top half
        # (red) ends up on the right after the tag is applied.
        image = Image.new("RGB", (800, 400), (0, 0, 255))
        ImageDraw.Draw(image).rectangle([0, 0, 799, 199], fill=(255, 0, 0))
        exif = Image.Exif()
        exif[0x0112] = 6
        path = tmp_path / "rotated.jpg"
        image.save(path, format="JPEG", quality=95, exif=exif)

        fitted = fit_image(path, (400, 800))
        left = fitted.getpixel((100, 400))
        right = fitted.getpixel((300, 400))
        assert left[2] > 180 and left[0] < 80   # blue on the left
        assert right[0] > 180 and right[2] < 80  # red on the right

    def test_non_positive_size_is_rejected(self, tmp_path):
        path = flat_image(tmp_path / "a.jpg")
        with pytest.raises(PreviewError):
            fit_image(path, (0, 100))


class TestRenderPreview:
    def test_canvas_size_and_mode(self, tmp_path, make_image):
        image = make_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(image=image, text="자막", subtitle=True)
        assert render_preview(scene, ratio="9:16").size == (1080, 1920)
        assert render_preview(scene, ratio="4:5").size == (1080, 1350)
        assert render_preview(scene, ratio="4:5").mode == "RGB"

    def test_unknown_ratio(self, tmp_path, make_image):
        scene = SimpleNamespace(image=make_image(tmp_path / "01.jpg"), text="자막")
        with pytest.raises(PreviewError):
            render_preview(scene, ratio="1:1")

    def test_subtitle_is_drawn_on_top_of_the_image(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(image=image, text="자막이 그려집니다", subtitle=True)
        plain = render_preview(scene, subtitles=False)
        with_text = render_preview(scene)
        assert differs(plain, with_text)
        assert not differs(plain, fit_image(image, (1080, 1920)))

    def test_hidden_subtitle_scene_is_the_plain_image(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(image=image, text="숨긴 자막", subtitle=False)
        assert not differs(render_preview(scene), fit_image(image, (1080, 1920)))

    def test_badge_changes_the_overlay(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        plain = SimpleNamespace(image=image, text="본문 자막", subtitle=True)
        badged = SimpleNamespace(image=image, text="본문 자막", subtitle=True, badge="저장 필수")
        assert differs(render_preview(plain), render_preview(badged))

    def test_scene_overlay_png_is_composited_and_resized(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        overlay = tmp_path / "overlay.png"
        Image.new("RGBA", (10, 10), (255, 0, 0, 255)).save(overlay)
        scene = SimpleNamespace(image=image, text="자막", overlay=overlay)
        result = render_preview(scene, ratio="4:5")
        assert result.size == (1080, 1350)
        r, g, b = result.getpixel((540, 600))
        assert r > 230 and g < 30 and b < 30

    def test_overlay_wins_over_generated_subtitle_like_build(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        overlay = tmp_path / "overlay.png"
        Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(overlay)
        scene = SimpleNamespace(image=image, text="자막 무시", overlay=overlay)
        # An empty transparent overlay means the frame stays plain.
        assert not differs(render_preview(scene), fit_image(image, (1080, 1920)))

    def test_missing_overlay_falls_back_to_the_generated_subtitle(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(
            image=image, text="대체 자막", overlay=tmp_path / "missing.png"
        )
        expected = SimpleNamespace(image=image, text="대체 자막")
        assert not differs(render_preview(scene), render_preview(expected))

    def test_position_argument_changes_the_frame(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(image=image, text="위쪽 자막")
        top = render_preview(scene, position="top")
        bottom = render_preview(scene, position="bottom")
        assert differs(top, bottom)

    def test_scene_subtitle_position_is_used_by_default(self, tmp_path, monkeypatch):
        image = flat_image(tmp_path / "01.jpg")
        calls = []
        real = preview.render_overlay

        def spy(text, **kwargs):
            calls.append(kwargs)
            return real(text, **kwargs)

        monkeypatch.setattr(preview, "render_overlay", spy)
        scene = SimpleNamespace(image=image, text="자막", subtitle_position="top")
        render_preview(scene)
        assert calls[-1]["position"] == "top"

        render_preview(scene, position="center")
        assert calls[-1]["position"] == "center"

    def test_position_defaults_to_bottom(self, tmp_path, monkeypatch):
        image = flat_image(tmp_path / "01.jpg")
        positions = []
        real = preview.render_overlay

        def spy(text, **kwargs):
            positions.append(kwargs["position"])
            return real(text, **kwargs)

        monkeypatch.setattr(preview, "render_overlay", spy)
        render_preview(SimpleNamespace(image=image, text="자막"))
        assert positions == ["bottom"]

    def test_loaded_script_scene_works_directly(self, tmp_path, make_image):
        write_images(tmp_path, make_image, 1)
        script = load_script(
            write_script(tmp_path, scenes=[{"id": "01", "text": "대본 장면", "image": "images/01.jpg"}])
        )
        frame = render_preview(script.scenes[0])
        assert frame.size == (1080, 1920)


class TestSavePreview:
    def test_png_and_jpg(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        scene = SimpleNamespace(image=image, text="저장")
        png = save_preview(scene, tmp_path / "out" / "a.png")
        jpg = save_preview(scene, tmp_path / "out" / "b.JPG")
        assert png.exists() and jpg.exists()
        with Image.open(png) as opened:
            assert opened.format == "PNG" and opened.size == (1080, 1920)
        with Image.open(jpg) as opened:
            assert opened.format == "JPEG" and opened.size == (1080, 1920)

    def test_unknown_extension_is_rejected(self, tmp_path):
        image = flat_image(tmp_path / "01.jpg")
        with pytest.raises(PreviewError):
            save_preview(SimpleNamespace(image=image, text="저장"), tmp_path / "a.webp")

    def test_missing_image_is_not_created(self, tmp_path):
        scene = SimpleNamespace(image=tmp_path / "nope.jpg", text="저장")
        with pytest.raises(PreviewError):
            save_preview(scene, tmp_path / "a.png")
        assert not (tmp_path / "a.png").exists()


class TestPreviewCli:
    def test_default_writes_every_scene_to_output_previews(
        self, tmp_path, make_image, monkeypatch, capsys
    ):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        monkeypatch.chdir(tmp_path)
        assert main(["preview", str(script)]) == 0
        folder = tmp_path / "output" / "previews"
        first = folder / "미리보기_테스트_01.png"
        second = folder / "미리보기_테스트_02.png"
        assert first.exists() and second.exists()
        out = capsys.readouterr().out
        assert f"preview: output/previews/미리보기_테스트_01.png  (scene 1 (01), 1080x1920)" in out
        assert f"preview: output/previews/미리보기_테스트_02.png  (scene 2 (02), 1080x1920)" in out

    def test_scene_flag_writes_only_that_scene(self, tmp_path, make_image, monkeypatch, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        monkeypatch.chdir(tmp_path)
        assert main(["preview", str(script), "--scene", "2", "-q"]) == 0
        folder = tmp_path / "output" / "previews"
        assert not (folder / "미리보기_테스트_01.png").exists()
        written = folder / "미리보기_테스트_02.png"
        assert written.exists()
        assert capsys.readouterr().out.strip() == "output/previews/미리보기_테스트_02.png"

    def test_single_scene_to_an_image_file(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        target = tmp_path / "shot.jpg"
        assert main(["preview", str(script), "--scene", "1", "-o", str(target), "-q"]) == 0
        assert target.exists()
        with Image.open(target) as opened:
            assert opened.format == "JPEG" and opened.size == (1080, 1920)
        assert capsys.readouterr().out.strip() == str(target)

    def test_image_output_without_scene_is_rejected(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        target = tmp_path / "shot.png"
        assert main(["preview", str(script), "-o", str(target)]) == 2
        assert "--scene" in capsys.readouterr().err
        assert not target.exists()

    def test_folder_output_gets_slug_and_ids(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        folder = tmp_path / "shots"
        assert main(["preview", str(script), "-o", str(folder), "-q"]) == 0
        assert (folder / "미리보기_테스트_01.png").exists()
        assert (folder / "미리보기_테스트_02.png").exists()
        capsys.readouterr()

    def test_existing_folder_named_with_a_dot_still_takes_files(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        folder = tmp_path / "shots.v2"
        folder.mkdir()
        assert main(["preview", str(script), "-o", str(folder), "--scene", "1", "-q"]) == 0
        assert (folder / "미리보기_테스트_01.png").exists()
        capsys.readouterr()

    def test_unknown_output_extension_is_rejected(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        assert main(["preview", str(script), "--scene", "1", "-o", str(tmp_path / "a.webp")]) == 2
        assert "unsupported preview extension" in capsys.readouterr().err

    def test_json_report(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        assert main(["preview", str(script), "--json", "--ratio", "4:5"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["ratio"] == "4:5" and data["size"] == [1080, 1350]
        assert [item["scene"] for item in data["previews"]] == [1, 2]
        assert [item["id"] for item in data["previews"]] == ["01", "02"]
        with Image.open(data["previews"][0]["path"]) as opened:
            assert opened.size == (1080, 1350)

    @pytest.mark.parametrize("scene", [0, 3, -1])
    def test_scene_out_of_range_returns_2(self, tmp_path, make_image, capsys, scene):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        assert main(["preview", str(script), "--scene", str(scene)]) == 2
        assert "out of range" in capsys.readouterr().err

    def test_missing_image_returns_2(self, tmp_path, capsys):
        script = write_script(tmp_path)
        assert main(["preview", str(script)]) == 2
        assert "image not found" in capsys.readouterr().err

    def test_missing_bgm_does_not_block_a_preview(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path, bgm="assets/missing.mp3")
        target = tmp_path / "shot.png"
        assert main(["preview", str(script), "--scene", "1", "-o", str(target), "-q"]) == 0
        assert target.exists()
        capsys.readouterr()

    def test_bad_script_returns_2(self, tmp_path, capsys):
        path = tmp_path / "broken.json"
        path.write_text("{nope", encoding="utf-8")
        assert main(["preview", str(path)]) == 2
        assert "not valid JSON" in capsys.readouterr().err

    def test_no_subtitles_matches_the_plain_fit(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        target = tmp_path / "plain.png"
        assert main(["preview", str(script), "--scene", "1", "--no-subtitles", "-o", str(target), "-q"]) == 0
        capsys.readouterr()
        loaded = load_script(script)
        with Image.open(target) as opened:
            written = opened.convert("RGB")
        expected = render_preview(loaded.scenes[0], subtitles=False)
        assert not differs(written, expected)

    def test_script_subtitle_position_reaches_the_preview(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path, subtitle_position="top")
        target = tmp_path / "top.png"
        assert main(["preview", str(script), "--scene", "1", "-o", str(target), "-q"]) == 0
        capsys.readouterr()
        loaded = load_script(script)
        with Image.open(target) as opened:
            written = opened.convert("RGB")
        assert not differs(written, render_preview(loaded.scenes[0], position="top"))

    def test_scene_subtitle_position_overrides_the_top_level(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        scenes = [
            {"id": "01", "text": "첫 장면", "image": "images/01.jpg", "subtitle_position": "center"},
            {"id": "02", "text": "둘째 장면", "image": "images/02.jpg"},
        ]
        script = write_script(tmp_path, scenes=scenes, subtitle_position="top")
        folder = tmp_path / "shots"
        assert main(["preview", str(script), "-o", str(folder), "-q"]) == 0
        capsys.readouterr()
        loaded = load_script(script)
        with Image.open(folder / "미리보기_테스트_01.png") as opened:
            first = opened.convert("RGB")
        with Image.open(folder / "미리보기_테스트_02.png") as opened:
            second = opened.convert("RGB")
        assert not differs(first, render_preview(loaded.scenes[0], position="center"))
        assert not differs(second, render_preview(loaded.scenes[1], position="top"))

    def test_scene_id_is_made_file_name_safe(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image, 1)
        scenes = [{"id": "intro/1", "text": "첫 장면", "image": "images/01.jpg"}]
        script = write_script(tmp_path, scenes=scenes)
        folder = tmp_path / "shots"
        assert main(["preview", str(script), "-o", str(folder), "-q"]) == 0
        assert (folder / "미리보기_테스트_intro1.png").exists()
        capsys.readouterr()

    def test_duplicate_scene_ids_get_distinct_files(self, tmp_path, make_image, capsys):
        # Two scenes with the same id used to write the same PNG twice and
        # silently overwrite the first preview.
        write_images(tmp_path, make_image, 2)
        scenes = [
            {"id": "01", "text": "첫 번째 장면", "image": "images/01.jpg"},
            {"id": "01", "text": "두 번째 장면", "image": "images/02.jpg"},
        ]
        script = write_script(tmp_path, scenes=scenes)
        folder = tmp_path / "shots"
        code = main(["preview", str(script), "-o", str(folder), "--json"])
        assert code == 0
        report = json.loads(capsys.readouterr().out)
        paths = [item["path"] for item in report["previews"]]
        assert len(set(paths)) == 2
        assert (folder / "미리보기_테스트_01.png").exists()
        assert (folder / "미리보기_테스트_01_2.png").exists()
        assert differs(*[Image.open(path).convert("RGB") for path in paths])

    def test_help_lists_preview(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["preview", "--help"])
        assert excinfo.value.code == 0
        out = capsys.readouterr().out
        assert "--scene" in out and "--no-subtitles" in out and "--json" in out

    def test_main_help_lists_preview(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["--help"])
        assert excinfo.value.code == 0
        assert "preview" in capsys.readouterr().out

    def test_subtitle_position_flag_overrides_scene_and_script(self, tmp_path, make_image, capsys):
        write_images(tmp_path, make_image)
        scenes = [
            {
                "id": "01",
                "text": "첫 장면",
                "image": "images/01.jpg",
                "subtitle_position": "center",
            },
            {"id": "02", "text": "둘째 장면", "image": "images/02.jpg"},
        ]
        script = write_script(tmp_path, scenes=scenes, subtitle_position="bottom")
        folder = tmp_path / "shots"
        assert main(
            ["preview", str(script), "-o", str(folder), "--subtitle-position", "top", "-q"]
        ) == 0
        capsys.readouterr()
        loaded = load_script(script)
        targets = (
            (0, folder / "미리보기_테스트_01.png"),
            (1, folder / "미리보기_테스트_02.png"),
        )
        for index, path in targets:
            with Image.open(path) as opened:
                written = opened.convert("RGB")
            assert not differs(written, render_preview(loaded.scenes[index], position="top"))

    def test_preview_help_lists_subtitle_position(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["preview", "--help"])
        assert excinfo.value.code == 0
        assert "--subtitle-position" in capsys.readouterr().out

    @pytest.mark.parametrize("position", ["middle", "upper"])
    def test_preview_rejects_unknown_subtitle_position(
        self, tmp_path, make_image, capsys, position
    ):
        write_images(tmp_path, make_image)
        script = write_script(tmp_path)
        with pytest.raises(SystemExit) as excinfo:
            main(["preview", str(script), "--subtitle-position", position])
        assert excinfo.value.code == 2
