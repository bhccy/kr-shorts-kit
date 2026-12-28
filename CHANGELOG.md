# Changelog

All notable changes to `kr-shorts-kit` are recorded here. Versions follow the
`0.x` line in `pyproject.toml` and `kr_shorts_kit.__version__`.

## [0.7.0] — 2026-12-28

### Added

- `kr-shorts report script.json [-o report.html] [--title 제목] [--audio-dir DIR]
  [--caption-width N] [--max-caption-lines N] [--no-files] [--strict] [--json]`
  and new module `kr_shorts_kit.report` (`collect_report`, `render_report_html`,
  `write_report_html`, `overlay_layout`, `safe_guides`; exported from the package)
  — a single, self-contained HTML preflight report. Each scene shows a 9:16/4:5
  frame with the caption and badge wrapped at the overlay renderer's own width
  and placed at the scene's subtitle position, over the top/bottom UI strips and
  the 3:4 profile-grid safe area. Inline CSS/JS only: no `<script src>`, `<link>`,
  `<iframe>`, `@import`, `url(...)` or remote URL. Buttons switch the caption
  position for every frame and hide the guides. Every user string is
  HTML-escaped. Exits 1 when the report has errors (the file is still written),
  `--strict` exits 1 on warnings too.
- Overlay-width line count per scene (`overlay_lines`, `overlay_overflow`) —
  the width `render_overlay()` really wraps at, `(width - 2 * margin) / font_size`
  (about 12.8 Hangul characters on 9:16, 14.9 on 4:5). A 43-character caption
  passes the 20-character lint rule (2 lines) but renders as 3 lines; the report
  flags it as `렌더 줄 넘침`.
- Static offline demo `docs/index.html` — a single HTML file with no external
  requests that runs the `lint --no-files` checks in the browser: paste a
  `script.json` or pick one of four examples (clean, problems, 4:5 feed, broken
  structure), see issue counts, issue list, Before → After text, and per-scene
  9:16/4:5 frames with the subtitle wrap, badge, UI strips and 3:4 safe area.
  The in-page JavaScript mirrors `wrap_korean_lines`, `strip_unsupported_chars`,
  `find_unsupported_chars`, `difflib.get_close_matches` and the loader/lint
  rules so example results match Python (`tests/test_docs.py` checks the
  embedded constants and expectations against Python).
- `docs/preview.png` (1200×800) preview of the demo, linked from the top of
  `README.md`.

### Fixed

- `lint` `narration-truncated` false positive for a `duration` below the 0.6 s
  minimum: the renderer clamps the clip to 0.6 s, so a 0.5 s narration with
  `duration: 0.3` is not cut. The check now compares against the clamped length
  (0.8 s narration still reports the 0.20 s cut).
- `build` leaked its temporary audio/overlay folder when `_render_scenes` failed
  (missing `--audio-dir` narration, TTS error). The folder is now removed on
  every exit unless `--keep-audio` was given.
- `preview` with duplicate scene ids wrote the same `<slug>_<id>.png` twice and
  silently overwrote the first scene. The later scene now gets `_<scene number>`
  in its file name.

### Changed

- `README.md`: value summary, `docs/preview.png`, `docs/index.html` link and a
  Before → After table moved directly below the badge block (the 「첫선 제1회
  출품작」 badge line is kept), plus `kr-shorts report` and browser-demo
  sections, version 0.7.0 and updated test count.
- `tests/test_report.py` and `tests/test_docs.py` added; `tests/test_lint.py`,
  `tests/test_cli.py` and `tests/test_preview.py` gained regression tests.

## [0.6.0] — 2026-12-23

### Added

- `lint` `unknown-key` warning with a `did you mean …?` hint for misspelled
  top-level and scene keys (`TOP_LEVEL_KEYS`, `SCENE_KEYS` exported from
  `script.py`).
- `lint` `unreadable-narration` error when a `--audio-dir` narration file exists
  but ffmpeg cannot read its length.
- `build --subtitle-position {top,center,bottom}` and
  `preview --subtitle-position {top,center,bottom}` overriding every scene.
- `preview`/`render_overlay()` badge auto-fit: long badges shrink down to 30% of
  the subtitle size and are cut with `…` instead of running off the 1080 px
  canvas; `align` is validated against `SUBTITLE_ALIGNS`.
- Script and flag validation for `rate` (`+0%`/`-7%`), `voice`, `title`, scene
  `id`; `find_narration()` rejects paths that leave `--audio-dir`.
- `python -m kr_shorts_kit` entry point (`src/kr_shorts_kit/__main__.py`) and a
  root `conftest.py` that puts this checkout's `src/` first for pytest.

### Fixed

- `subtitles --audio-dir` no longer dies with a traceback on an unreadable
  narration file for a scene without `duration` (exits 4 with `[error] …`).

## [0.5.0] — 2026-12-18

### Added

- `kr-shorts preview` (`preview.py`) — still frames rendered with Pillow only
  (image scale/crop, EXIF rotation, subtitle/badge overlay or scene `overlay`).
- `subtitle_position` (top-level and per scene) with `render_overlay()`
  position support.
- `lint` `narration-truncated` warning when `--audio-dir` narration is longer
  than the scene `duration`.
- UTF-8 BOM scripts accepted; non-finite numbers and boolean `duration` rejected;
  `build --dry-run` reports `missing_narration`.

### Fixed

- `"subtitle": false` scenes no longer get a subtitle overlay burned in.

## [0.4.0] — 2026-12-14

### Added

- `kr-shorts lint` (`lint.py`) with `missing-image`, `missing-bgm`,
  `missing-narration`, `duplicate-id`, `unsupported-chars`, `clamped-duration`,
  `caption-overflow`, `missing-overlay` and `--strict`/`--json`/`--no-files`.
- Stricter `script.json` validation (booleans, string fields, `fps`/`fade`/
  `tail_pad` ranges); `find_narration()` shared by CLI and lint.

### Fixed

- Quoted `"subtitle": "false"` and non-string `narration` are rejected at load
  time (exit 2) instead of rendering wrong or crashing in TTS.

## [0.3.0] — 2026-12-10

### Added

- `kr-shorts build --captions PATH [--captions-format {srt,vtt}]` writing
  captions on the exact rendered timeline; `resolve_caption_output()` exported.
- Pre-render validation for `--fps`/`--fade`/`--bgm-volume`.

### Fixed

- Script `fps`/`fade`/`bgm_volume` were overwritten by argparse defaults.
- `kr-shorts build --help` crashed on an unescaped `%` in `--rate` help.

## [0.2.0] — 2026-12-09

### Added

- `kr-shorts subtitles` (`captions.py`): SRT/WebVTT export on the build timeline
  with `--format`, `--audio-dir`, `--wrap`, `--include-hidden`.

## [0.1.0] — 2026-12-08

### Added

- Initial pipeline: `script.json` loader, `edge-tts` narration with silence
  trimming, Pillow subtitle/badge overlays (emoji filter, Korean word wrapping
  with orphan guard), per-clip fade + concat video build, BGM mixing, `--dry-run`
  and `check-font`.
