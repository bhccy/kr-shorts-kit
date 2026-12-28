"""Single-file HTML preflight report for ``script.json``.

``kr-shorts lint`` prints its findings to the terminal, which is fine while a
creator sits at it. Before rendering a batch of shorts it helps to *see* the
result: where each subtitle lands on the 9:16 canvas, whether it stays inside
the profile-grid crop, and which scenes still carry warnings.

:func:`collect_report` gathers everything (the lint result, per-scene caption
frames on the render layout, cue timings and the safe-zone geometry) and
:func:`render_report_html` turns it into one self-contained HTML file — CSS
and a little JavaScript are inline, no ``<script src>``, ``<link>``,
``<iframe>``, ``@import``, ``url(...)`` or remote URL — so the report opens
from disk without a server, a CDN or a login.

Two line counts are shown per scene:

* ``caption_lines`` — the lint rule (``--caption-width`` Hangul characters per
  line, 2 lines by default), and
* ``overlay_lines`` — the width the overlay renderer actually uses
  (``(width - 2 * margin) / font_size`` Hangul units: about 12.8 per line on
  9:16 and 14.9 on 4:5). A caption can pass the 20-character lint rule and
  still wrap past two lines when drawn; :data:`ReportData`-style dicts from
  :func:`collect_report` flag those with ``overlay_overflow``.

Example::

    from kr_shorts_kit import collect_report, write_report_html

    data = collect_report("script.json")
    write_report_html(data, "output/report.html")
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Optional

from .lint import (
    DEFAULT_CAPTION_WIDTH,
    DEFAULT_MAX_CAPTION_LINES,
    Issue,
    LintReport,
    lint_script,
)
from .render import MIN_SCENE_DURATION, RenderError, probe_duration, scene_duration
from .script import Scene, Script, find_narration, load_script
from .subtitle import (
    RATIO_SIZES,
    find_unsupported_chars,
    strip_unsupported_chars,
    wrap_korean_lines,
)

__all__ = [
    "DEFAULT_REPORT_PATH",
    "GRID_RATIO",
    "SAFE_GUIDES",
    "collect_report",
    "overlay_layout",
    "render_report_html",
    "safe_guides",
    "write_report_html",
]

#: Where ``kr-shorts report`` writes when no ``-o`` is given.
DEFAULT_REPORT_PATH = "output/report.html"

#: Profile-grid crop shape (width : height).
GRID_RATIO = (3, 4)

#: Approximate UI strips the platforms draw over a vertical video, as a
#: fraction of the canvas height. Shorts/Reels/TikTok put their caption and
#: action buttons in the bottom quarter and a title bar at the top; an
#: Instagram feed video (4:5) has much thinner overlays.
SAFE_GUIDES = {
    "9:16": {"top": 0.10, "bottom": 0.25},
    "4:5": {"top": 0.06, "bottom": 0.12},
}

def overlay_layout(ratio: str) -> dict:
    """Canvas, font, margin and line width (Hangul units) of an overlay.

    Mirrors :func:`kr_shorts_kit.subtitle.render_overlay`: 9:16 draws 72 px
    text with 80 px margins on 1080x1920, 4:5 draws 64 px text with 64 px
    margins on 1080x1350.
    """
    try:
        width, height = RATIO_SIZES[ratio]
    except KeyError as exc:
        raise ValueError(
            f"unknown ratio {ratio!r}; use one of {sorted(RATIO_SIZES)}"
        ) from exc
    font_size = 64 if ratio == "4:5" else 72
    margin = 64 if ratio == "4:5" else 80
    return {
        "ratio": ratio,
        "width": width,
        "height": height,
        "font_size": font_size,
        "margin": margin,
        "wrap_width": round((width - 2 * margin) / font_size, 6),
    }


def safe_guides(ratio: str) -> dict:
    """Safe-zone fractions for ``ratio``: UI strips and the 3:4 grid crop.

    Returns ``{"top", "bottom", "grid": {"left", "top", "width", "height"}}``
    with every value a fraction of the canvas width or height. The grid box
    is the largest centred 3:4 rectangle inside the canvas — the part
    Instagram's profile grid keeps for a 9:16 or 4:5 video.
    """
    if ratio not in RATIO_SIZES:
        raise ValueError(f"unknown ratio {ratio!r}; use one of {sorted(RATIO_SIZES)}")
    width, height = RATIO_SIZES[ratio]
    grid_w, grid_h = GRID_RATIO
    # Largest centred 3:4 box inside width x height.
    if width * grid_h <= height * grid_w:  # canvas is narrower than 3:4 (9:16)
        box_w = float(width)
        box_h = width * grid_h / grid_w
    else:  # canvas is wider than 3:4 (4:5)
        box_h = float(height)
        box_w = height * grid_w / grid_h
    strip = SAFE_GUIDES[ratio]
    return {
        "top": strip["top"],
        "bottom": strip["bottom"],
        "grid": {
            "left": round((width - box_w) / 2 / width, 6),
            "top": round((height - box_h) / 2 / height, 6),
            "width": round(box_w / width, 6),
            "height": round(box_h / height, 6),
        },
    }


def _read_raw(path: Path) -> dict:
    """The raw JSON object, so the report can show original text and paths."""
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):  # pragma: no cover - load_script ran first
        return {}
    return data if isinstance(data, dict) else {}


def _estimate_seconds(scene: Scene, audio_dir: Optional[Path], tail_pad: float) -> float:
    """Length of one scene on the build timeline (same rules as ``lint``)."""
    if audio_dir is not None:
        audio = find_narration(scene.id, audio_dir)
        if audio is not None:
            try:
                audio_seconds: Optional[float] = probe_duration(audio)
            except RenderError:
                audio_seconds = None
            if audio_seconds is not None:
                if scene.duration is not None:
                    value = float(scene.duration)
                else:
                    value = audio_seconds + tail_pad
                return max(MIN_SCENE_DURATION, round(value, 3))
    return scene_duration(scene, tail_pad=tail_pad)


def _issue_dict(issue: Issue) -> dict:
    return issue.as_dict()


def collect_report(
    script_path: str | Path,
    *,
    check_files: bool = True,
    audio_dir: Optional[str | Path] = None,
    caption_width: float = DEFAULT_CAPTION_WIDTH,
    max_caption_lines: int = DEFAULT_MAX_CAPTION_LINES,
) -> dict:
    """Collect the lint result and per-scene frame data for the HTML report.

    Raises :class:`~kr_shorts_kit.script.ScriptError` for a broken script and
    :class:`ValueError` for a non-positive ``caption_width`` or
    ``max_caption_lines`` below 1 — the same errors ``lint_script`` raises.
    """
    path = Path(script_path)
    script: Script = load_script(path)
    raw = _read_raw(path)
    report: LintReport = lint_script(
        path,
        check_files=check_files,
        audio_dir=audio_dir,
        caption_width=caption_width,
        max_caption_lines=max_caption_lines,
    )
    layout = overlay_layout(script.ratio)
    guides = safe_guides(script.ratio)
    audio_root = Path(audio_dir) if audio_dir is not None else None
    raw_scenes = raw.get("scenes") if isinstance(raw.get("scenes"), list) else []

    issues_by_scene: dict[int, list[dict]] = {}
    global_issues: list[dict] = []
    for issue in report.issues:
        if issue.scene is None:
            global_issues.append(_issue_dict(issue))
        else:
            issues_by_scene.setdefault(issue.scene, []).append(_issue_dict(issue))

    scenes: list[dict] = []
    clock = 0.0
    cue_count = 0
    total = 0.0
    overlay_overflows = 0
    for index, scene in enumerate(script.scenes, start=1):
        raw_scene = raw_scenes[index - 1] if index - 1 < len(raw_scenes) else {}
        if not isinstance(raw_scene, dict):
            raw_scene = {}
        raw_text = raw_scene.get("text") if isinstance(raw_scene.get("text"), str) else ""
        raw_badge = raw_scene.get("badge") if isinstance(raw_scene.get("badge"), str) else ""
        raw_narration = (
            raw_scene.get("narration") if isinstance(raw_scene.get("narration"), str) else None
        )
        duration = _estimate_seconds(scene, audio_root, script.tail_pad)
        start = round(clock, 3)
        end = round(clock + duration, 3)
        clock = end
        total += duration

        cue = None
        if scene.subtitle and scene.text:
            cue_count += 1
            cue = {"index": cue_count, "start": start, "end": end}

        badge = strip_unsupported_chars(scene.badge) if scene.badge else ""
        position = scene.subtitle_position or script.subtitle_position
        caption_lines: list[str] = []
        overlay_lines: list[str] = []
        if scene.subtitle and scene.text:
            caption_lines = wrap_korean_lines(scene.text, caption_width).split("\n")
            overlay_lines = wrap_korean_lines(scene.text, layout["wrap_width"]).split("\n")
        overlay_overflow = len(overlay_lines) > max_caption_lines
        if overlay_overflow:
            overlay_overflows += 1

        image_value = raw_scene.get("image")
        overlay_value = raw_scene.get("overlay")
        scenes.append(
            {
                "index": index,
                "id": scene.id,
                "raw_text": raw_text,
                "text": scene.text,
                "raw_badge": raw_badge,
                "badge": badge,
                "raw_narration": raw_narration,
                "narration": scene.narration,
                "subtitle": scene.subtitle,
                "duration": duration,
                "start": start,
                "end": end,
                "cue": cue,
                "position": position,
                "image": image_value if isinstance(image_value, str) else str(scene.image),
                "overlay": overlay_value if isinstance(overlay_value, str) else None,
                "overlay_exists": bool(scene.overlay and scene.overlay.exists()),
                "caption_lines": caption_lines,
                "overlay_lines": overlay_lines,
                "overlay_overflow": overlay_overflow,
                "dropped_text": find_unsupported_chars(raw_text),
                "dropped_badge": find_unsupported_chars(raw_badge) if raw_badge else [],
                "dropped_narration": find_unsupported_chars(raw_narration or "")
                if raw_narration
                else [],
                "issues": issues_by_scene.get(index, []),
            }
        )

    title = script.title or path.name
    return {
        "script": str(path),
        "title": title,
        "ratio": script.ratio,
        "ok": report.ok,
        "errors": len(report.errors),
        "warnings": len(report.warnings),
        "overlay_overflows": overlay_overflows,
        "scene_count": len(script.scenes),
        "cue_count": cue_count,
        "estimated_duration": round(total, 3),
        "caption_width": caption_width,
        "max_caption_lines": max_caption_lines,
        "overlay_layout": layout,
        "guides": guides,
        "issues": [_issue_dict(issue) for issue in report.issues],
        "global_issues": global_issues,
        "scenes": scenes,
    }


def _e(value: Any) -> str:
    """Escape text for HTML content and quoted attributes."""
    return html.escape(str(value), quote=True)


def _pct(value: float) -> str:
    return f"{value * 100:.4f}%"


_CSS = """
:root {
  color-scheme: dark;
  --bg: #0b1220;
  --panel: #121b2e;
  --panel-2: #18233a;
  --line: #27344f;
  --text: #e8eef9;
  --muted: #9fb0cc;
  --accent: #6ea8ff;
  --ok: #38d39f;
  --warn: #ffc857;
  --err: #ff6b6b;
  --badge: #ffc700;
  --badge-text: #181818;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: "Noto Sans KR", "Apple SD Gothic Neo", "Malgun Gothic", "Nanum Gothic", sans-serif;
  line-height: 1.5;
}
.report { max-width: 1180px; margin: 0 auto; padding: 28px 20px 60px; }
.hero { border: 1px solid var(--line); background: linear-gradient(180deg, #162238, #121b2e); border-radius: 18px; padding: 22px 24px; }
.kicker { font-size: 12px; letter-spacing: .08em; color: var(--accent); font-weight: 700; text-transform: uppercase; }
.hero h1 { margin: 4px 0 10px; font-size: 26px; line-height: 1.25; }
.meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.chip { display: inline-block; border: 1px solid var(--line); background: var(--panel-2); border-radius: 999px; padding: 3px 11px; font-size: 13px; color: var(--muted); }
.status { border-radius: 999px; padding: 4px 13px; font-size: 13px; font-weight: 700; }
.status.ok { background: rgba(56, 211, 159, .15); color: var(--ok); border: 1px solid rgba(56, 211, 159, .45); }
.status.warn { background: rgba(255, 200, 87, .15); color: var(--warn); border: 1px solid rgba(255, 200, 87, .45); }
.status.err { background: rgba(255, 107, 107, .15); color: var(--err); border: 1px solid rgba(255, 107, 107, .45); }
.controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 16px; font-size: 13px; color: var(--muted); }
.controls button { border: 1px solid var(--line); background: var(--panel-2); color: var(--text); border-radius: 9px; padding: 5px 12px; font: inherit; cursor: pointer; }
.controls button.on { border-color: var(--accent); background: rgba(110, 168, 255, .18); color: #fff; font-weight: 700; }
.stats { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; margin: 16px 0; }
.stat { border: 1px solid var(--line); background: var(--panel); border-radius: 13px; padding: 12px 14px; }
.stat .label { font-size: 12px; color: var(--muted); }
.stat .value { font-size: 22px; font-weight: 800; margin-top: 2px; }
.stat .value.err { color: var(--err); }
.stat .value.warn { color: var(--warn); }
.stat .value.ok { color: var(--ok); }
.section-title { font-size: 15px; color: var(--muted); margin: 22px 0 10px; font-weight: 700; }
.issue-card { border: 1px solid var(--line); background: var(--panel); border-radius: 13px; padding: 12px 16px; margin-bottom: 10px; }
.issue-list { list-style: none; margin: 0; padding: 0; }
.issue { display: flex; gap: 8px; padding: 4px 0; font-size: 14px; align-items: baseline; }
.issue .tag { flex: none; font-size: 11px; font-weight: 800; border-radius: 6px; padding: 1px 7px; letter-spacing: .02em; }
.issue.error .tag { background: rgba(255, 107, 107, .18); color: var(--err); border: 1px solid rgba(255, 107, 107, .45); }
.issue.warning .tag { background: rgba(255, 200, 87, .16); color: var(--warn); border: 1px solid rgba(255, 200, 87, .45); }
.issue .code { color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
.timeline { display: flex; border-radius: 12px; overflow: hidden; border: 1px solid var(--line); height: 40px; background: var(--panel); }
.seg { display: flex; flex-direction: column; justify-content: center; padding: 0 9px; border-right: 1px solid var(--bg); background: rgba(110, 168, 255, .16); font-size: 11px; color: var(--text); min-width: 0; }
.seg:last-child { border-right: 0; }
.seg.err { background: rgba(255, 107, 107, .22); }
.seg.warn { background: rgba(255, 200, 87, .2); }
.seg .sid { font-weight: 800; font-size: 12px; }
.scenes { display: grid; gap: 18px; }
.scene { border: 1px solid var(--line); background: var(--panel); border-radius: 18px; padding: 18px; }
.scene-head { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }
.scene-head h2 { margin: 0; font-size: 17px; }
.scene-head .sid { color: var(--accent); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.scene-body { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 20px; align-items: start; }
.stage { position: relative; width: 100%; border-radius: 14px; overflow: hidden; background: #1c2a44; border: 1px solid var(--line); container-type: inline-size; aspect-ratio: 9 / 16; }
.stage[data-ratio="4:5"] { aspect-ratio: 4 / 5; }
.stage[data-ratio="9:16"] { --fs: 6.6667cqw; --pad: 7.4074cqw; }
.stage[data-ratio="4:5"] { --fs: 5.9259cqw; --pad: 5.9259cqw; }
.guides { position: absolute; inset: 0; pointer-events: none; }
.hide-guides .guides { display: none; }
.g-zone { position: absolute; left: 0; right: 0; background: rgba(255, 107, 107, .14); border: 0 dashed rgba(255, 107, 107, .65); font-size: 8px; color: rgba(255, 180, 180, .9); padding: 2px 5px; }
.g-zone.top { top: 0; border-bottom-width: 1px; }
.g-zone.bottom { bottom: 0; border-top-width: 1px; }
.g-grid { position: absolute; border: 1px dashed rgba(110, 168, 255, .8); background: rgba(110, 168, 255, .07); font-size: 8px; color: rgba(190, 220, 255, .9); padding: 2px 5px; }
.ui { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; padding: var(--pad); }
.stage[data-pos="top"] .ui { justify-content: flex-start; }
.stage[data-pos="center"] .ui { justify-content: center; }
.stage[data-pos="bottom"] .ui { justify-content: flex-end; }
.frame-badge { font-size: calc(var(--fs) * 0.52); font-weight: 800; background: var(--badge); color: var(--badge-text); border-radius: 999px; padding: .22em .78em; margin-bottom: .6em; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.caption { font-size: var(--fs); font-weight: 800; color: #fff; text-align: center; line-height: 1.3; text-shadow: 0 0 .18em #000, 0 0 .05em #000, .04em .04em 0 rgba(0,0,0,.9); }
.caption .line { display: block; }
.stage-tag { position: absolute; top: 6px; left: 6px; font-size: 10px; font-weight: 700; background: rgba(0, 0, 0, .5); color: #fff; border-radius: 6px; padding: 1px 7px; }
.stage-note { position: absolute; bottom: 6px; left: 6px; right: 6px; text-align: center; font-size: 10px; background: rgba(0, 0, 0, .62); color: #e8eef9; border-radius: 6px; padding: 4px 6px; }
.kv { display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 4px 12px; font-size: 13px; margin: 0 0 12px; }
.kv dt { color: var(--muted); }
.kv dd { margin: 0; word-break: break-all; }
.ba { display: grid; gap: 8px; margin-bottom: 12px; }
.ba-box { border: 1px solid var(--line); border-radius: 11px; padding: 9px 12px; background: var(--panel-2); font-size: 14px; }
.ba-box .ba-label { font-size: 11px; color: var(--muted); display: block; margin-bottom: 2px; }
.ba-box.after { border-color: rgba(56, 211, 159, .4); }
mark { background: rgba(255, 107, 107, .3); color: #ffd9d9; border-radius: 3px; padding: 0 2px; }
.line-list { margin: 0; padding: 0; list-style: none; }
.line-list li { display: inline-block; border: 1px solid var(--line); border-radius: 7px; padding: 1px 7px; margin: 2px 4px 2px 0; font-size: 12px; color: var(--muted); }
.line-list li.over { border-color: rgba(255, 200, 87, .6); color: var(--warn); }
.muted { color: var(--muted); }
.foot { margin-top: 26px; color: var(--muted); font-size: 12px; }
@media (max-width: 760px) {
  .stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .scene-body { grid-template-columns: 1fr; }
  .stage { max-width: 260px; margin: 0 auto; }
}
""".strip()


_JS = """
(function () {
  var root = document.getElementById("report");
  if (!root) return;
  var buttons = root.querySelectorAll("[data-pos-btn]");
  var stages = root.querySelectorAll(".stage");
  function setOverride(mode) {
    for (var i = 0; i < buttons.length; i++) {
      var on = buttons[i].getAttribute("data-pos-btn") === mode;
      buttons[i].className = on ? "on" : "";
      buttons[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
    for (var j = 0; j < stages.length; j++) {
      var stage = stages[j];
      var value = mode === "scene" ? stage.getAttribute("data-default-pos") : mode;
      stage.setAttribute("data-pos", value);
    }
  }
  for (var b = 0; b < buttons.length; b++) {
    (function (btn) {
      btn.addEventListener("click", function () {
        setOverride(btn.getAttribute("data-pos-btn"));
      });
    })(buttons[b]);
  }
  var guideBtn = document.getElementById("toggle-guides");
  if (guideBtn) {
    guideBtn.addEventListener("click", function () {
      var hidden = root.className.indexOf("hide-guides") !== -1;
      root.className = hidden
        ? root.className.replace(/\\s*hide-guides/g, "")
        : root.className + " hide-guides";
      guideBtn.textContent = hidden ? "안전 영역 숨기기" : "안전 영역 보기";
      guideBtn.setAttribute("aria-pressed", hidden ? "true" : "false");
    });
  }
})();
""".strip()


def _issue_html(issue: dict) -> str:
    level = _e(issue.get("level", "warning"))
    label = "오류" if issue.get("level") == "error" else "경고"
    where = ""
    if issue.get("scene") is not None:
        sid = f" ({issue['scene_id']})" if issue.get("scene_id") else ""
        where = f'<span class="muted">장면 {_e(issue["scene"])}{_e(sid)}</span> '
    return (
        f'<li class="issue {level}"><span class="tag">{label}</span>'
        f'<span>{where}{_e(issue.get("message", ""))}</span>'
        f'<span class="code">{_e(issue.get("code", ""))}</span></li>'
    )


def _before_after_html(scene: dict) -> str:
    raw_text = scene.get("raw_text", "")
    text = scene.get("text", "")
    dropped = scene.get("dropped_text", [])
    if not scene.get("subtitle"):
        return ""
    if raw_text and raw_text != text:
        marked = []
        for ch in raw_text:
            if ch in dropped:
                marked.append(f"<mark>{_e(ch)}</mark>")
            else:
                marked.append(_e(ch))
        before = "".join(marked)
        return (
            '<div class="ba">'
            f'<div class="ba-box"><span class="ba-label">Before — 대본에 쓴 그대로</span>{before}</div>'
            f'<div class="ba-box after"><span class="ba-label">After — 자막에 실제로 그려지는 글자</span>{_e(text)}</div>'
            "</div>"
        )
    return (
        '<div class="ba"><div class="ba-box after">'
        f'<span class="ba-label">자막 텍스트</span>{_e(text)}'
        "</div></div>"
    )


def _scene_html(scene: dict, data: dict) -> str:
    layout = data["overlay_layout"]
    guides = data["guides"]
    grid = guides["grid"]
    ratio = _e(data["ratio"])
    sid = _e(scene["id"])
    position = _e(scene["position"])
    position_label = {"top": "위", "center": "가운데", "bottom": "아래"}.get(
        scene["position"], scene["position"]
    )
    overlay_lines = scene["overlay_lines"]
    caption_lines = scene["caption_lines"]

    badge_html = ""
    if scene["badge"]:
        badge_html = f'<div class="frame-badge">{_e(scene["badge"])}</div>'
    if overlay_lines:
        lines_html = "".join(f'<span class="line">{_e(line)}</span>' for line in overlay_lines)
        caption_html = f'<div class="caption">{lines_html}</div>'
    elif not scene["subtitle"]:
        caption_html = ""
    else:
        caption_html = ""

    notes: list[str] = []
    if not scene["subtitle"]:
        notes.append("이 장면은 자막 숨김(subtitle: false)")
    if scene.get("overlay"):
        state = "" if scene.get("overlay_exists") else " (파일 없음 — 자막으로 대체)"
        notes.append(f"미리 만든 오버레이 사용: {scene['overlay']}{state}")
    if scene["overlay_overflow"]:
        notes.append(
            f"렌더 폭 기준 자막이 {len(overlay_lines)}줄입니다 (권장 {data['max_caption_lines']}줄)"
        )
    note_html = (
        f'<div class="stage-note">{_e(" · ".join(notes))}</div>' if notes else ""
    )

    cue = scene.get("cue")
    cue_text = (
        f"{cue['index']}번 큐 · {cue['start']:.2f}s – {cue['end']:.2f}s" if cue else "자막 없음"
    )
    line_chips = "".join(
        f'<li class="{"over" if i + 1 > data["max_caption_lines"] else ""}">'
        f"{i + 1}줄 · {len(line)}자</li>"
        for i, line in enumerate(overlay_lines)
    )
    line_chips_html = f'<ul class="line-list">{line_chips}</ul>' if line_chips else '<span class="muted">—</span>'

    issues_html = ""
    if scene["issues"]:
        issues_html = (
            '<ul class="issue-list">'
            + "".join(_issue_html(issue) for issue in scene["issues"])
            + "</ul>"
        )
    else:
        issues_html = '<span class="muted">문제 없음</span>'

    dropped_chips = ""
    dropped_all = scene["dropped_text"] + scene["dropped_badge"] + scene["dropped_narration"]
    if dropped_all:
        unique: list[str] = []
        for ch in dropped_all:
            if ch not in unique:
                unique.append(ch)
        dropped_chips = (
            '<li>제거된 문자: ' + " ".join(_e(ch) for ch in unique) + "</li>"
        )

    return f"""
    <article class="scene" data-scene="{scene['index']}">
      <div class="scene-head">
        <h2>장면 {scene['index']} · <span class="sid">{sid}</span></h2>
        <span class="chip">{scene['duration']:g}s</span>
        <span class="chip">자막 위치 {_e(position_label)}</span>
        <span class="chip">{_e(cue_text)}</span>
        {f'<span class="chip">{len(overlay_lines)}줄</span>' if overlay_lines else ''}
      </div>
      <div class="scene-body">
        <div class="stage" data-ratio="{ratio}" data-pos="{position}" data-default-pos="{position}">
          <div class="stage-tag">{sid}</div>
          <div class="guides">
            <div class="g-zone top" style="height: {_pct(guides['top'])}">상단 UI</div>
            <div class="g-zone bottom" style="height: {_pct(guides['bottom'])}">하단 UI · 캡션·버튼</div>
            <div class="g-grid" style="left: {_pct(grid['left'])}; top: {_pct(grid['top'])}; width: {_pct(grid['width'])}; height: {_pct(grid['height'])}">프로필 그리드 3:4</div>
          </div>
          <div class="ui">
            {badge_html}
            {caption_html}
          </div>
          {note_html}
        </div>
        <div class="scene-info">
          <dl class="kv">
            <dt>이미지</dt><dd>{_e(scene['image'])}</dd>
            <dt>자막 위치</dt><dd>{_e(position_label)} ({position})</dd>
            <dt>배지</dt><dd>{_e(scene['badge']) if scene['badge'] else '—'}</dd>
            <dt>내레이션</dt><dd>{_e(scene['narration']) if scene.get('narration') else '자막 텍스트 그대로'}</dd>
            <dt>글자 수 / 줄</dt><dd>{len(scene['text'])}자 · 렌더 기준 {len(overlay_lines)}줄 · 점검 기준 {len(caption_lines)}줄</dd>
            <dt>한 줄 폭</dt><dd>{layout['wrap_width']:g}자 (렌더 폭 기준, {layout['width']}×{layout['height']} · 글자 {layout['font_size']}px)</dd>
          </dl>
          {_before_after_html(scene)}
          <div class="kv"><dt>렌더 기준 줄</dt><dd>{line_chips_html}</dd></div>
          <div class="kv"><dt>장면 점검</dt><dd>{issues_html}</dd></div>
        </div>
      </div>
    </article>"""


def render_report_html(data: dict, *, title: Optional[str] = None) -> str:
    """Render the report dict from :func:`collect_report` as one HTML file."""
    heading = title or data.get("title") or "kr-shorts report"
    ratio = data["ratio"]
    ok = data["ok"]
    errors = int(data.get("errors", 0))
    warnings = int(data.get("warnings", 0))
    if errors:
        status_class, status_text = "err", f"오류 {errors}건 · 확인 필요"
    elif warnings:
        status_class, status_text = "warn", f"경고 {warnings}건"
    else:
        status_class, status_text = "ok", "통과"

    stats = [
        ("장면", str(data["scene_count"]), ""),
        ("자막 큐", str(data["cue_count"]), ""),
        ("예상 길이", f"~{data['estimated_duration']:.1f}s", ""),
        ("오류", str(errors), "err" if errors else "ok"),
        ("경고", str(warnings), "warn" if warnings else "ok"),
        (
            "렌더 줄 넘침",
            str(data.get("overlay_overflows", 0)),
            "warn" if data.get("overlay_overflows") else "ok",
        ),
    ]
    stats_html = "".join(
        f'<div class="stat"><div class="label">{_e(label)}</div>'
        f'<div class="value {cls}">{_e(value)}</div></div>'
        for label, value, cls in stats
    )

    total = data["estimated_duration"] or 1.0
    timeline = []
    for scene in data["scenes"]:
        levels = {issue["level"] for issue in scene["issues"]}
        cls = " err" if "error" in levels else (" warn" if "warning" in levels else "")
        width = max(4.0, scene["duration"] / total * 100.0)
        timeline.append(
            f'<div class="seg{cls}" style="width: {width:.3f}%" title="장면 {scene["index"]} ({_e(scene["id"])})">'
            f'<span class="sid">{_e(scene["id"])}</span><span>{scene["duration"]:g}s</span></div>'
        )
    timeline_html = "".join(timeline)

    global_issues = data.get("global_issues", [])
    global_html = ""
    if global_issues:
        global_html = (
            '<h2 class="section-title">스크립트 전체</h2>'
            '<div class="issue-card"><ul class="issue-list">'
            + "".join(_issue_html(issue) for issue in global_issues)
            + "</ul></div>"
        )

    scenes_html = "".join(_scene_html(scene, data) for scene in data["scenes"])
    layout = data["overlay_layout"]
    guides = data["guides"]

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(heading)} — kr-shorts report</title>
<style>
{_CSS}
</style>
</head>
<body>
<div class="report" id="report">
  <header class="hero">
    <div class="kicker">kr-shorts report · 렌더 전 점검 리포트</div>
    <h1>{_e(heading)}</h1>
    <div class="meta">
      <span class="status {status_class}">{_e(status_text)}</span>
      <span class="chip">{_e(ratio)}</span>
      <span class="chip">{data['scene_count']} scenes</span>
      <span class="chip">{data['cue_count']} cues</span>
      <span class="chip">~{data['estimated_duration']:.1f}s</span>
      <span class="chip">자막 폭 {_e(data['caption_width'])}자 · 최대 {_e(data['max_caption_lines'])}줄</span>
    </div>
    <div class="controls">
      <span>전체 자막 위치</span>
      <button type="button" data-pos-btn="scene" class="on" aria-pressed="true">장면별</button>
      <button type="button" data-pos-btn="top" aria-pressed="false">위</button>
      <button type="button" data-pos-btn="center" aria-pressed="false">가운데</button>
      <button type="button" data-pos-btn="bottom" aria-pressed="false">아래</button>
      <button type="button" id="toggle-guides" aria-pressed="false">안전 영역 숨기기</button>
    </div>
  </header>

  <section class="stats">
    {stats_html}
  </section>

  {global_html}

  <h2 class="section-title">타임라인</h2>
  <div class="timeline">{timeline_html}</div>

  <h2 class="section-title">장면별 미리보기</h2>
  <main class="scenes">
    {scenes_html}
  </main>

  <p class="foot">
    캔버스 {layout['width']}×{layout['height']} · 글자 {layout['font_size']}px · 여백 {layout['margin']}px ·
    한 줄 {layout['wrap_width']:g}자(렌더 폭 기준). 안전 영역은 상단 UI {int(guides['top'] * 100)}%,
    하단 UI {int(guides['bottom'] * 100)}%, 프로필 그리드 3:4 중앙 영역(가로 {int(guides['grid']['width'] * 100)}% × 세로 {int(guides['grid']['height'] * 100)}%)입니다.
    이 파일은 외부 요청 없이 열립니다.
  </p>
</div>
<script>
{_JS}
</script>
</body>
</html>
"""


def write_report_html(data: dict, path: str | Path, *, title: Optional[str] = None) -> Path:
    """Write the report HTML to ``path`` (creating parent folders) and return it."""
    path = Path(path)
    body = render_report_html(data, title=title)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path
