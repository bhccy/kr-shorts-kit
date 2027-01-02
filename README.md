# kr-shorts-kit

[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![첫선 제1회 출품작](https://cheotseon.com/assets/expo/badge-1st.svg?v=2)](https://cheotseon.com/?booth=entry-mxtqfa4y-3x0ga&utm_source=badge&utm_medium=embed)

**대본 JSON 하나 붙여 넣으면 쇼츠로 만들기 전에 자막이 깨질 곳·가릴 곳을 먼저 잡아 주고, 그대로 영상·자막 파일까지 뽑아 주는 한국어 쇼츠 파이프라인** — 설치 없이 브라우저에서 [docs/index.html](docs/index.html)을 열어 대본을 붙여 넣고 자막 줄과 안전 영역을 바로 확인하고, SRT/VTT 자막 파일로 바로 복사·다운로드할 수 있습니다.

![kr-shorts-kit 오프라인 데모 미리보기](docs/preview.png)

**바로 열어 보기** — [docs/index.html](docs/index.html) (단일 HTML, 외부 요청 0건, 오프라인 동작) · [docs/preview.png](docs/preview.png)

**3초 요약**

| Before | After |
| --- | --- |
| 이모지·특수문자가 자막에서 `□` 네모로 나옴 | `strip_unsupported_chars()` — 한글 폰트가 그릴 수 있는 글자만 남김 |
| `다.` 한 글자만 다음 줄에 남음 | `wrap_korean_lines()` — 어절 단위 줄바꿈 + 외톨이 줄 재배치 |
| 렌더를 끝내고 나서야 자막이 화면을 덮은 걸 발견 | `kr-shorts lint`·`kr-shorts report`가 렌더 전에 장면별로 미리 잡음 |
| 영상과 자막 파일(SRT/VTT)의 타임라인이 어긋남 | `build --captions`가 방금 렌더한 클립 길이로 자막을 함께 저장 |
| 브라우저에서 점검한 뒤 자막 파일은 따로 만들어야 함 | `docs/index.html`에서 점검한 대본을 SRT/VTT로 바로 복사·다운로드 |

```bash
kr-shorts lint examples/sample_script.json --no-files   # 대본만 3초 만에 점검
kr-shorts report examples/sample_script.json --no-files # 장면별 자막·안전 영역·문제를 단일 HTML 리포트로
kr-shorts build examples/sample_script.json -o out.mp4 --ratio 9:16 --bgm bgm.mp3
```

한국어 쇼츠·릴스 영상을 **대본 JSON + 이미지 폴더**만으로 뽑아내는 파이프라인 CLI입니다.
`edge-tts` 한국어 내레이션, 깨지지 않는 자막(이모지 필터 + 어절 단위 줄바꿈), 클립별 안정적인
페이드 전환, 13% 볼륨의 BGM 자동 루프·믹싱을 한 줄 명령으로 처리하고, 영상과 같은 타임라인의
자막 파일(SRT/VTT)까지 함께 뽑습니다. 렌더를 걸기 전에 대본을 점검하는 `kr-shorts lint`와
그 결과를 보기 좋은 단일 HTML로 내보내는 `kr-shorts report`, ffmpeg 없이 한 장면을 정지
화면으로 미리 보는 `kr-shorts preview`도 들어 있습니다.

- 9:16 (1080×1920) — YouTube Shorts · Instagram Reels · TikTok
- 4:5 (1080×1350) — Instagram 피드 영상

---

## 왜 이게 필요한가

쇼츠를 매일 만들다 보면 같은 곳에서 계속 깨집니다.

| 실제로 깨지는 지점 | 이 패키지의 처리 |
| --- | --- |
| 이모지·특수문자가 자막에서 `□` 네모로 나옴 | `strip_unsupported_chars()` — 한글 폰트가 확실히 그릴 수 있는 문자만 남김 |
| 글자 수로 잘라서 `다.` 한 글자만 다음 줄에 남음 | `wrap_korean_lines()` — 어절 단위 줄바꿈 + 외톨이 줄 재배치 |
| `xfade`가 클립 한 프레임 차이에도 실패 | 클립별 `fade in/out` + concat demuxer (재인코딩 없는 결합) |
| 문장마다 앞뒤 무음이 길어 템포가 늘어짐 | ffmpeg `silenceremove` + 150ms 패딩 |
| BGM이 내레이션을 덮거나 갑자기 끊김 | 13% 볼륨 + 자동 루프 + 1.5s/2s 페이드 인·아웃 |

## 주요 기능

- **대본 하나로 영상 완성** — `script.json`의 장면마다 이미지·자막·배지·길이를 지정
- **한국어 TTS** — `edge-tts` (`ko-KR-SunHiNeural` 기본, `--rate=-7%`로 차분하게), 재시도 포함
- **자막 자동 생성** — Pillow로 투명 PNG 오버레이(스크림·외곽선·배지)를 만들어 ffmpeg로 합성. `subtitle_position`으로 자막을 위·가운데·아래에 둘 수 있고, 긴 배지 문구는 캔버스 안에 들어오게 자동으로 줄어듦
- **자막 파일 내보내기** — 영상과 같은 타임라인의 SRT/VTT를 내보내 유튜브 자동 자막 대신 올리거나 CapCut·프리미어에서 다시 편집 (`build --captions`로 렌더와 동시에 뽑으면 큐 시간이 영상과 정확히 일치, WebVTT는 `&`·`<`·`>`를 이스케이프해 특수문자도 그대로 표시, `subtitles --json`으로 큐 목록을 기계용으로 출력)
- **렌더 전 미리보기** — `kr-shorts preview`가 ffmpeg·TTS 없이 장면 이미지와 자막·배지를 Pillow만으로 합쳐 정지 화면(PNG/JPG)으로 저장
- **렌더 전 점검** — `kr-shorts lint`가 이모지 때문에 사라질 글자, 겹친 장면 `id`, 화면을 덮는 자막, `duration`보다 길어 잘리는 내레이션, 오타 낸 키(`unknown-key`), ffmpeg가 읽지 못하는 내레이션 파일(`unreadable-narration`), 없는 파일을 미리 잡음
- **점검 리포트** — `kr-shorts report`가 장면별 자막·배지·안전 영역을 담은 단일 HTML 리포트를 씀 (오프라인, 외부 요청 0건)
- **브라우저 데모** — [docs/index.html](docs/index.html)을 열면 설치 없이 대본을 붙여 넣어 `lint` 점검·자막 안전 영역 미리보기를 바로 해 보고, 같은 대본의 SRT/VTT 자막 파일을 복사하거나 내려받을 수 있음
- **두 가지 프리셋** — 9:16 / 4:5, 어떤 비율의 이미지든 `scale`+`crop`으로 꽉 차게
- **드라이런** — 네트워크·ffmpeg 없이 `--dry-run`으로 장면·길이·누락 파일만 확인
- **오프라인 테스트 394개** — 네트워크 없이 `pytest` 한 번으로 확인 (`kr-shorts check-font`로 환경 점검)

## 설치

```bash
git clone https://github.com/bhccy/kr-shorts-kit.git
cd kr-shorts-kit
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

> 아직 PyPI에는 배포하지 않았습니다. 위처럼 소스에서 설치해 주세요.

**요구사항**

- Python 3.10 이상
- ffmpeg — `imageio-ffmpeg`가 바이너리를 함께 설치하므로 따로 설치할 필요는 없습니다.
  시스템 ffmpeg를 쓰고 싶으면 `KR_SHORTS_FFMPEG=/usr/bin/ffmpeg`로 지정하세요.
- 한글 폰트 — 자막 PNG를 그릴 때 필요합니다. 없으면 자막이 네모로 나옵니다.
  - Ubuntu/Debian: `sudo apt-get install fonts-nanum`
  - macOS: `brew install --cask font-nanum-gothic`
  - Windows: 맑은 고딕이 기본 설치되어 있습니다.

설치 상태는 아래 명령으로 확인합니다.

```bash
kr-shorts check-font
# kr-shorts 0.8.0 (Python 3.12.4)
# ffmpeg : /.../imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2
# font   : /usr/share/fonts/truetype/nanum/NanumGothic.ttf
# overlay: OK
# ratios : 9:16 (1080x1920), 4:5 (1080x1350)
```

## 빠른 시작

1) 대본을 씁니다 (`examples/sample_script.json` 참고).

```json
{
  "title": "우리 동네 가을 산책 코스",
  "ratio": "9:16",
  "voice": "ko-KR-SunHiNeural",
  "rate": "-7%",
  "bgm_volume": 0.13,
  "scenes": [
    {
      "id": "01",
      "text": "주말에 걸을 만한 우리 동네 산책 코스, 세 곳만 골라 봤습니다.",
      "badge": "주말 산책",
      "image": "images/01.jpg",
      "duration": 3.4
    },
    {
      "id": "02",
      "text": "첫 번째는 물길을 따라 이어지는 완만한 길입니다.",
      "image": "images/02.jpg"
    }
  ]
}
```

2) 이미지를 같은 폴더 기준 상대 경로에 둡니다 (`images/01.jpg`, … · 1080×1920 권장).

3) 계획만 먼저 확인하고,

```bash
kr-shorts build examples/sample_script.json --dry-run
```

4) 실제로 렌더링합니다.

```bash
kr-shorts build examples/sample_script.json -o out.mp4 --bgm bgm.mp3
```

```
[tts] 1/5 01: 주말에 걸을 만한 우리 동네 산책 코스...
[clip] 1/5
...
done: out.mp4  (1080x1920, 18.3s, 5 scenes)
```

## CLI

```text
kr-shorts build <script.json> [options]
kr-shorts subtitles <script.json> [options]
kr-shorts lint <script.json> [options]
kr-shorts report <script.json> [options]
kr-shorts preview <script.json> [options]
kr-shorts check-font [--font PATH] [--json]
kr-shorts --version
python -m kr_shorts_kit <command>   # 같은 CLI (설치 없이 PYTHONPATH=src로도 실행)
```

| 옵션 | 설명 |
| --- | --- |
| `-o, --output PATH` | 출력 mp4 (기본: `output/<제목>_9x16.mp4`) |
| `--ratio {9:16,4:5}` | 캔버스 프리셋 (대본 값보다 우선) |
| `--bgm PATH` | 배경음악. 자동 루프 + 페이드 인/아웃 |
| `--bgm-volume 0-1` | BGM 볼륨 (대본 값, 없으면 `0.13`) |
| `--voice NAME` | edge-tts 목소리 (기본 `ko-KR-SunHiNeural`) |
| `--rate "+0%"/"-7%"` | 말 속도 (기본 `-7%`) |
| `--fps N` | 프레임 레이트 (대본 값, 없으면 30) |
| `--fade SEC` | 클립당 페이드 길이 (대본 값, 없으면 0.4) |
| `--captions PATH` | 렌더와 동시에 SRT/VTT 자막 파일 저장 (`.srt`/`.vtt` 파일 또는 폴더) |
| `--captions-format {srt,vtt}` | `--captions` 경로에 확장자가 없을 때 형식 지정 |
| `--dry-run` | TTS·ffmpeg 없이 계획만 JSON으로 출력 |
| `--audio-dir DIR` | 이미 만든 내레이션 재사용 (`<장면 id>.mp3/.wav`) |
| `--no-subtitles` | 자막 오버레이를 굽지 않음 (원본 이미지로만) |
| `--subtitle-position {top,center,bottom}` | 모든 장면의 자막 위치를 이 값으로 덮어씀 (장면별 설정보다 우선) |
| `--no-trim` | 무음 트리밍 생략 |
| `--font PATH` | 자막용 한글 폰트 지정 |
| `--keep-audio DIR` | 생성된 TTS·오버레이 PNG 보관 |
| `--keep-temp` | 중간 클립 보관 (디버깅) |
| `-q, --quiet` | 결과 경로만 출력 |

종료 코드: `0` 성공 · `1` `lint`/`report`가 문제를 찾음 · `2` 대본/인자 오류 · `3` 내레이션(TTS) 실패 · `4` 렌더 실패.
`build --dry-run` 계획 JSON에는 `subtitle_position`이 들어가고, `--audio-dir`를 함께 주면
빠진 내레이션 id 목록(`missing_narration`)이 추가됩니다. `--audio-dir`에 없는 내레이션 파일이
있으면 실제 `build`는 렌더 전에 종료 코드 `2`로 멈춥니다.

`rate`는 `+0%`/`-7%` 형식, `voice`는 `ko-KR-SunHiNeural` 같은 edge-tts 이름이어야 합니다.
대본의 값과 `--voice`/`--rate` 플래그를 렌더 전에 검사해, 어긋나면 TTS 단계(종료 코드 `3`)까지
가지 않고 종료 코드 `2`로 알려 줍니다. `--subtitle-position`은 장면별 `subtitle_position`까지
모두 덮어씁니다.

## 렌더 전 점검 — `kr-shorts lint`

`kr-shorts build`는 대본이 깨져 있으면 바로 멈추지만, 조용히 지나가는 문제가 있습니다.
이모지는 자막에서 말없이 사라지고, 장면 `id`가 겹치면 `--audio-dir`가 두 장면에 같은 음성을
넣고, 0.6초보다 짧은 `duration`은 렌더 단계에서 늘어납니다. `lint`는 ffmpeg도, edge-tts도,
파일 쓰기도 없이 `script.json` 하나만 읽어 이런 것들을 먼저 알려 줍니다.

```bash
kr-shorts lint examples/sample_script.json             # 이미지·BGM 존재까지 확인
kr-shorts lint examples/sample_script.json --no-files  # 미디어 없이 대본만
kr-shorts lint script.json --audio-dir vo/ --strict    # CI용: 경고도 실패로
```

```text
$ kr-shorts lint script.json --no-files
lint: script.json  (12월 청년 혜택 3가지, 9:16)
  2 scenes, 2 cues, ~3.6s
  [warning] scene 1 (01): text loses 1 character a Korean font may not draw (🔥); the subtitle will read "12월에 놓치면 손해인 청년 혜택, 딱 세 가지입니다" [unsupported-chars]
  [warning] scene 1 (01): duration 0.3s is below the 0.6s minimum; it will render as 0.6s [clamped-duration]
  [error] scene 2 (01): id '01' is already used by scene 1; a scene id names its narration file, so --audio-dir would give both scenes the same voice [duplicate-id]
  [warning] scene 2 (01): subtitle wraps to 3 lines at 20 characters (limit 2) and will cover the image; split the scene or shorten the text [caption-overflow]
  1 error(s), 3 warning(s)
```

| 코드 | 수준 | 내용 |
| --- | --- | --- |
| `missing-image` | 오류 | 이미지 파일이 없음 (`build`도 여기서 멈춤) |
| `missing-bgm` | 오류 | `bgm` 파일이 없음 |
| `missing-narration` | 오류 | `--audio-dir`에 `<id>.mp3/.wav/.m4a`가 없음 |
| `unreadable-narration` | 오류 | `--audio-dir`의 내레이션 파일을 ffmpeg가 읽지 못함 — 빌드도 이 파일에서 실패 |
| `duplicate-id` | 오류 | 장면 `id`가 겹침 — `--audio-dir`가 같은 음성을 두 장면에 넣음 |
| `unknown-key` | 경고 | 대본의 모르는 키(오타) — 로더가 무시하므로 가까운 키를 `did you mean …?`로 제안 |
| `unsupported-chars` | 경고 | 한글 폰트가 못 그려 자막에서 사라질 문자 (`text`·`narration`·`badge`) |
| `clamped-duration` | 경고 | `duration`이 0.6초 미만이라 0.6초로 늘어남 |
| `caption-overflow` | 경고 | 자막이 `--caption-width`(기본 20자)에서 `--max-caption-lines`(기본 2줄)를 넘어 화면을 덮음 |
| `missing-overlay` | 경고 | `overlay` PNG가 없어 자막 없이 그냥 진행됨 |
| `narration-truncated` | 경고 | `--audio-dir`의 내레이션이 장면 `duration`보다 길어 문장 끝이 잘림 |

| 옵션 | 설명 |
| --- | --- |
| `--audio-dir DIR` | 장면마다 `<id>.mp3/.wav/.m4a`가 있는지 확인 (`--no-files`여도 확인) |
| `--caption-width N` | 자막 한 줄 기준 한글 글자 수 (기본 20) |
| `--max-caption-lines N` | 허용하는 자막 줄 수 (기본 2) |
| `--no-files` | 이미지·오버레이·BGM 파일 확인 생략 |
| `--strict` | 경고만 있어도 종료 코드 `1` (CI·커밋 훅용) |
| `--json` | 같은 내용을 JSON으로 출력 (`ok`, `errors`, `warnings`, `issues[]`) |

오류가 있으면 종료 코드 `1`, 없으면 `0`입니다. 자막 줄바꿈은 오버레이·`--wrap`과 같은
`wrap_korean_lines()`를 씁니다. 길이는 `build`와 같은 순서로 계산합니다: 장면 `duration` →
`--audio-dir`의 내레이션 실제 길이 + `tail_pad` → 3초 기본. 그래서 `--audio-dir`를 주면 예상
길이가 실제 렌더와 거의 같고, TTS로 내레이션을 새로 만들 때는 아직 길이가 없으므로 `duration`이
없는 장면이 3초로 계산됩니다(`build --dry-run`과 같은 결과).

`--audio-dir`를 주면 내레이션 파일의 실제 길이를 ffmpeg로 재어, 장면 `duration`보다 길면
`narration-truncated` 경고를 냅니다. 렌더는 내레이션을 장면 길이에 맞춰 자르므로(`atrim`),
이때는 문장 끝이 조용히 잘립니다 — `duration`을 내레이션 길이 이상으로 늘리거나 내레이션을
줄이라고 알려 줍니다. `duration`이 0.6초 미만이라 렌더에서 0.6초로 늘어나는 장면은 늘어난
길이를 기준으로 비교하므로, 0.6초 안에 들어가는 내레이션은 잘리지 않습니다.

## 렌더 전 점검 리포트 — `kr-shorts report`

`kr-shorts lint`의 결과를 터미널 글자 대신 **한 장의 오프라인 HTML**로 봅니다. 장면마다
9:16/4:5 캔버스 위에 자막·배지가 실제로 그려질 위치와 줄바꿈을 보여 주고, 상단·하단 UI 가림
영역과 프로필 그리드 3:4 안전 영역을 겹쳐 보여 줍니다. CSS·JavaScript가 파일 안에 인라인으로
들어가고 외부 요청(`<script src>`·`<link>`·`@import`·`url(…)`·원격 URL)이 0건이라 서버나
로그인 없이 파일을 열면 바로 동작합니다.

```bash
kr-shorts report script.json                    # → output/report.html
kr-shorts report script.json -o report.html --title "12월 혜택 점검"
kr-shorts report script.json --no-files --audio-dir vo/ --strict
```

```text
report: output/report.html  (5 scenes, 0 error(s), 2 warning(s), 1 overflow(s))
```

- **장면 프레임** — 대본의 글자를 `render_overlay()`와 같은 여백·글자 크기(9:16 72px·80px,
  4:5 64px·64px)로 줄바꿈해 자막 위치(`top`/`center`/`bottom`)에 그립니다. 프레임 위에서
  전체 자막 위치를 바꿔 보거나 안전 영역 표시를 끌 수 있습니다.
- **안전 영역** — 상단 UI 10%·하단 UI 25%(9:16)와 가운데 3:4 프로필 그리드 영역을 표시합니다.
  4:5는 상단 6%·하단 12%, 가로 93.75%가 3:4 영역입니다.
- **두 가지 자막 줄 수** — 점검 기준 줄(`--caption-width` 20자 기준 `caption-overflow`)과
  **렌더 기준 줄**을 함께 보여 줍니다. 렌더 기준 줄은 오버레이가 실제로 쓰는 한 줄 폭
  (`(가로 - 2×여백) ÷ 글자 크기` = 9:16에서 약 12.8자, 4:5에서 14.9자)으로 감은 줄 수라,
  20자 점검은 통과해도 화면에서 3줄이 되는 자막을 `렌더 줄 넘침`으로 따로 표시합니다.
  (예: 43자 자막은 20자 기준 2줄이지만 9:16 렌더 폭 기준 3줄)
- **Before → After** — 이모지 때문에 제거된 글자를 원문에서 빨갛게 표시하고 실제 자막 글자를
  보여 줍니다.

| 옵션 | 설명 |
| --- | --- |
| `-o, --output PATH` | 출력 `.html` 파일 또는 기존 폴더 (기본: `output/report.html`) |
| `--title 제목` | 리포트 제목 덮어쓰기 (기본: 대본 `title`) |
| `--audio-dir DIR` | 내레이션 길이로 타임라인 계산 (`lint`·`build`와 같은 규칙) |
| `--caption-width N` | 점검 기준 자막 한 줄 글자 수 (기본 20) |
| `--max-caption-lines N` | 허용 자막 줄 수 (기본 2) |
| `--no-files` | 이미지·오버레이·BGM 파일 확인 생략 |
| `--strict` | 경고만 있어도 종료 코드 `1` |
| `--json` | 파일 경로와 요약을 JSON으로 출력 |

리포트는 파일을 쓴 뒤 오류가 있으면 종료 코드 `1`(파일은 남음), 없으면 `0`입니다. 대본이
잘못됐으면 `2`입니다.

## 브라우저 데모 — `docs/index.html`

저장소의 [`docs/index.html`](docs/index.html)은 `kr-shorts lint --no-files`와 같은 대본 점검을
브라우저 안에서 실행하는 **단일 HTML 오프라인 데모**입니다. 파일을 열기만 하면 설치·로그인·
인터넷 없이 동작하고 외부로 요청을 보내지 않습니다.

- 예시 버튼 4종(정상 대본 · 문제 대본 · 4:5 피드 · 구조 오류) 또는 `script.json` 붙여넣기
- 사전 점검: `unknown-key`(오타 키 + `did you mean` 제안) · `duplicate-id` ·
  `unsupported-chars` · `clamped-duration` · `caption-overflow`
- 장면별 9:16/4:5 프레임에 자막·배지·상단/하단 UI·프로필 그리드 3:4 안전 영역 미리보기,
  자막 위치(장면별/위/가운데/아래) 전환, 렌더 폭 기준 줄 수 표시
- **자막 파일 내보내기** — 점검한 대본을 같은 화면에서 SRT/VTT로 만들어 미리 보기·복사·다운로드
  (`자막 폭으로 줄바꿈`을 켜면 현재 자막 폭 기준으로 줄을 나눔, 파일명은 `<제목>.srt`/`.vtt`)
- 줄바꿈(`wrap_korean_lines`)·이모지 필터·오타 키 제안·SRT/VTT 타임코드(`build_cues`·`to_srt`·
  `to_webvtt`)를 Python 코드와 같은 규칙·같은 글자 폭으로 옮겨, 예시의 점검 결과와 자막 파일이
  Python `lint_script(check_files=False)`·`collect_report(check_files=False)`·`kr-shorts subtitles`에
  일치합니다(`tests/test_docs.py`가 확인)

브라우저 데모는 파일 존재 확인(`missing-image` 등)과 ffmpeg 기반 내레이션 길이 측정을 하지
않습니다. 자막 파일의 큐 길이도 `kr-shorts subtitles`와 같은 규칙(장면 `duration` → 없으면 3초,
0.6초 최소)으로 계산하므로 내레이션 길이로 맞추려면 `kr-shorts subtitles --audio-dir vo/`를
쓰세요. 전체 점검은 `kr-shorts lint`·`kr-shorts report`로 하세요.

## 렌더 전 미리보기 — `kr-shorts preview`

전체 렌더는 TTS와 ffmpeg를 거쳐야 해서, 자막이 쇼츠 하단 UI에 가리는지·배지가 너무 긴지
확인하기에는 느립니다. `preview`는 장면 이미지를 ffmpeg와 같은 방식(`scale`+중앙 `crop`,
EXIF 회전 반영)으로 캔버스에 맞추고, `build`가 굽는 것과 같은 자막·배지 오버레이(또는 장면의
`overlay` PNG)를 Pillow만으로 합쳐 정지 화면으로 저장합니다. 네트워크도 ffmpeg도 필요 없습니다.

```bash
kr-shorts preview script.json                     # 모든 장면 → output/previews/<제목>_01.png …
kr-shorts preview script.json --scene 2           # 두 번째 장면만
kr-shorts preview script.json --scene 2 -o shot.jpg
kr-shorts preview script.json -o previews/ --ratio 4:5
kr-shorts preview script.json --scene 1 -q --json  # 기계용 JSON
```

```text
preview: output/previews/산책_코스_01.png  (scene 1 (01), 1080x1920)
preview: output/previews/산책_코스_02.png  (scene 2 (02), 1080x1920)
```

| 옵션 | 설명 |
| --- | --- |
| `-o, --output PATH` | 이미지 파일(`.png`/`.jpg`/`.jpeg`, 장면 하나) 또는 폴더(기본: `output/previews/`) |
| `--scene N` | 1부터 세는 장면 번호. 없으면 모든 장면 |
| `--ratio {9:16,4:5}` | 캔버스 프리셋 (대본 값보다 우선) |
| `--font PATH` | 자막용 한글 폰트 지정 |
| `--no-subtitles` | 자막 오버레이를 그리지 않음 (장면 `overlay`는 그대로 적용) |
| `--subtitle-position {top,center,bottom}` | 모든 장면의 자막 위치를 이 값으로 덮어씀 (장면별 설정보다 우선) |
| `--json` | 저장한 경로 목록을 JSON으로 출력 |
| `-q, --quiet` | 저장한 경로만 출력 |

`-o`에 이미지 확장자가 붙으면 장면 하나만 저장하고(`--scene` 필요), 폴더·확장자 없음이면
`<제목>_<장면 id>.png`로 저장합니다. 장면 `id`가 겹치면 나중 장면 파일명에 `_<장면 번호>`를
붙여 앞 장면을 덮어쓰지 않습니다. `"subtitle": false` 장면은 미리보기에서도 자막이 빠지고,
자막 위치는 `--subtitle-position` → 장면 `subtitle_position` → 최상위 `subtitle_position` →
`bottom` 순서로 정합니다.
종료 코드는 `0` 성공 · `2` 대본/인자 오류(없는 이미지 포함) · `4` 이미지를 읽거나 쓰지 못함.

## 자막 파일 내보내기 (SRT · VTT)

영상에 구워 넣은 자막은 끌 수 없고 번역도 안 됩니다. 한국어 자동 자막은 여전히 오탈자가
많아서, 같은 대본을 **영상과 똑같은 타임라인**의 자막 파일로 뽑아 올리는 편이 낫습니다.
유튜브 자막 업로드, CapCut·프리미어 자막 트랙, 번역본 제작에 그대로 씁니다.

```bash
kr-shorts subtitles examples/sample_script.json -o out/산책코스.srt
kr-shorts subtitles examples/sample_script.json --format vtt --wrap 18
kr-shorts subtitles examples/sample_script.json --audio-dir vo/ -q   # 내레이션 실제 길이로
kr-shorts subtitles examples/sample_script.json -o out/captions/     # 폴더 → <제목>.srt
kr-shorts subtitles examples/sample_script.json --json               # 큐 목록까지 JSON으로
```

```text
captions: out/산책코스.srt  (5 cues, 17.6s, srt)
```

```text
1
00:00:00,000 --> 00:00:03,400
주말에 걸을 만한 우리 동네 산책 코스,
세 곳만 골라 봤습니다.
```

| 옵션 | 설명 |
| --- | --- |
| `-o, --output PATH` | 출력 `.srt`/`.vtt` 파일, 또는 폴더(기존 폴더이거나 `/`로 끝나면 `<폴더>/<제목>.<형식>`). 기본: `output/<제목>.srt` |
| `--format {srt,vtt}` | 형식. 없으면 출력 확장자로 판단 (`.srt`/`.vtt`) |
| `--audio-dir DIR` | 이미 만든 내레이션(`<장면 id>.mp3/.wav`) 길이로 큐 시간 계산 |
| `--wrap N` | 큐 한 줄을 한글 N자 기준으로 줄바꿈 |
| `--include-hidden` | `"subtitle": false` 장면도 자막에 포함 |
| `--json` | 출력 경로·형식·큐 목록(`index`·`start`·`end`·`text`)·길이·힌트(`guessed`, `missing_audio`)를 JSON으로 출력 |
| `-q, --quiet` | 결과 경로만 출력 (`--json`이 있으면 JSON을 출력) |

큐 하나가 장면 하나이고, 길이는 `kr-shorts build`와 같은 규칙을 씁니다: 장면 `duration` →
없으면 내레이션 길이 + `tail_pad`(`--audio-dir`가 있을 때) → 그것도 없으면 3초.
그래서 같은 대본으로 만든 영상과 자막 파일의 끝 시간이 일치합니다. `duration`도
`--audio-dir`도 없는 장면은 3초로 계산되며, 실행할 때 어느 장면인지 힌트로 알려 줍니다.
`"subtitle": false` 장면은 화면에도 자막이 없으므로 기본적으로 빠지지만 시간은 그대로
비워 둬서 뒤 큐가 밀리지 않습니다. 대본 문단 사이 빈 줄(`"첫 줄\n\n둘째 줄"`)은
`--wrap` 여부와 상관없이 큐 안에서 접어 한 큐로 유지합니다(빈 줄은 SRT/VTT에서 큐 구분).

`.vtt`는 WebVTT 규칙대로 큐 안의 `&`·`<`·`>`를 각각 `&amp;`·`&lt;`·`&gt;`로 이스케이프해
`3<5 & A-->B` 같은 자막도 글자 그대로 표시됩니다(`-->`는 `--&gt;`). `.srt`는 글자를 그대로
씁니다.

### 렌더와 동시에 뽑기 — `build --captions`

TTS로 내레이션을 새로 만들면 장면 길이는 **무음이 잘린 실제 오디오**에서 나옵니다.
그래서 렌더가 끝난 뒤 `subtitles`를 따로 돌리면 `--audio-dir` 없이는 3초 기본값으로
계산되어 영상과 어긋날 수 있습니다. `--captions`는 방금 렌더한 클립의 길이를 그대로
써서 자막을 함께 저장합니다.

```bash
kr-shorts build examples/sample_script.json -o out.mp4 --captions out/산책코스.srt
kr-shorts build examples/sample_script.json -o out.mp4 --captions out/captions/   # 폴더 → <제목>.srt
kr-shorts build examples/sample_script.json -o out.mp4 --captions out/cap.txt --captions-format vtt
```

```text
done: out.mp4  (1080x1920, 17.6s, 5 scenes)
captions: out/산책코스.srt  (5 cues, 17.6s, srt)
```

경로가 폴더이거나 확장자가 없으면 `<제목>.<형식>`으로 저장되고, 형식은 확장자 →
`--captions-format` → `srt` 순서로 정합니다. `.txt`처럼 알 수 없는 확장자는 렌더 전에
오류(종료 코드 `2`)로 막습니다. `"subtitle": false` 장면은 여기서도 빠지고 시간만
비워 둡니다.

## `script.json` 스키마

**최상위**

| 키 | 타입 | 기본값 | 설명 |
| --- | --- | --- | --- |
| `title` | string | `""` | 영상 제목. 기본 출력 파일명에 사용 |
| `ratio` | `"9:16"` \| `"4:5"` | `"9:16"` | 캔버스 비율 |
| `voice` | string | `ko-KR-SunHiNeural` | edge-tts 목소리 |
| `rate` | string | `-7%` | 말 속도 |
| `bgm` | string | 없음 | 배경음악 경로 |
| `bgm_volume` | number | `0.13` | BGM 볼륨 |
| `fps` | number | `30` | 프레임 레이트 |
| `fade` | number | `0.4` | 클립 페이드 초 |
| `tail_pad` | number | `0.35` | 내레이션 뒤 여유(초) |
| `subtitle_position` | `"top"` \| `"center"` \| `"bottom"` | `"bottom"` | 자막 위치. 쇼츠·릴스 하단 UI에 가리지 않게 `top`이 유용 |
| `scenes` | 배열 | **필수** | 장면 목록 (1개 이상) |

**장면(scene)**

| 키 | 타입 | 기본값 | 설명 |
| --- | --- | --- | --- |
| `text` | string | **필수** | 자막이자 기본 내레이션. 이모지·미지원 문자는 자동 제거 |
| `image` | string | **필수** | 이미지 경로 (스크립트 기준 상대 경로) |
| `id` | string | `01`, `02`… | 장면 ID. `--audio-dir` 파일명으로 사용 |
| `duration` | number | 자동 | 장면 길이(초). 없으면 내레이션 길이 + `tail_pad` |
| `badge` | string | 없음 | 자막 위 작은 배지 문구 (예: `저장 필수`) |
| `subtitle` | bool | `true` | `false`면 이 장면은 자막을 굽지 않음 |
| `subtitle_position` | string | 최상위 값 | 이 장면만 자막 위치를 바꿀 때 (`top`/`center`/`bottom`) |
| `narration` | string | `text` | TTS로 읽을 문장을 자막과 다르게 하고 싶을 때 |
| `overlay` | string | 없음 | 미리 만든 PNG 오버레이(1080×1920/1350) 사용 |

`text`·`narration`·`badge`는 문자열, `subtitle`은 JSON `true`/`false`(0/1 축약 가능)여야
합니다. `fps`는 양의 정수, `fade`·`tail_pad`는 0 이상이어야 하고, `subtitle_position`은
`top`·`center`·`bottom` 중 하나여야 합니다. `rate`는 `+0%`/`-7%` 형식, `voice`는
`ko-KR-SunHiNeural` 같은 edge-tts 이름(또는 `Microsoft Server Speech Text to Speech Voice (ko-KR, SunHiNeural)` 전체 이름)이어야 합니다.
`title`·`id`는 문자열이어야 하고 `id` 양끝 공백은 지워집니다(비어 있으면 `01`, `02`…).
어긋난 값은 렌더 전에 종료 코드 `2`로 알려 줍니다.
`"subtitle": "false"`처럼 따옴표로 감싼 문자열은 오류로 막습니다 — `bool("false")`가 참이라
숨긴 장면이 그대로 나오기 때문입니다. `"duration": true` 같은 불리언, `1e999`로 넘쳐나는
숫자, JSON이 아닌 `NaN`/`Infinity`도 거부합니다. 대본 파일은 UTF-8(윈도우 메모장의 BOM 허용)로
읽습니다.

## Python API

CLI 없이 필요한 조각만 쓸 수도 있습니다.

```python
from kr_shorts_kit import wrap_korean_lines, render_overlay, strip_unsupported_chars

text = strip_unsupported_chars("12월 혜택 🔥 딱 3가지!")   # '12월 혜택 딱 3가지!'
wrapped = wrap_korean_lines(text, max_width=14)            # 어절 단위 + 외톨이 줄 방지
render_overlay(text, ratio="4:5", badge="저장 필수").save("overlay.png")

# 픽셀 폭 기준으로 자막을 감쌀 때
from kr_shorts_kit.subtitle import load_font
from PIL import Image, ImageDraw
font = load_font(72)
draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
wrapped = wrap_korean_lines(text, 920, measure=lambda s: draw.textlength(s, font=font))
```

```python
from kr_shorts_kit import build_cues, write_captions, load_script

script = load_script("script.json")
cues = build_cues(script.scenes, tail_pad=script.tail_pad, wrap=18)
write_captions(cues, "out/script.vtt")        # 확장자로 형식 결정, format="srt"도 가능
print(cues[0].start, cues[0].end, cues[0].text)
```

```python
from kr_shorts_kit import lint_script

report = lint_script("script.json", audio_dir="vo/")
print(report.ok, len(report.errors), len(report.warnings))
for issue in report.issues:
    print(issue.format())      # [warning] scene 2 (02): ... [unsupported-chars]
json_ready = report.as_dict()
```

```python
from kr_shorts_kit import load_script, render_preview, save_preview

script = load_script("script.json")
save_preview(script.scenes[0], "preview.jpg", ratio=script.ratio)   # 화면 그대로 한 장
frame = render_preview(script.scenes[1], ratio="4:5")             # PIL RGB 이미지
```

```python
from kr_shorts_kit import RenderScene, build_video, synthesize

audio = synthesize("첫 장면 내레이션입니다.", "vo/01.mp3")
result = build_video(
    [RenderScene(image="img/01.jpg", audio=audio, duration=3.5)],
    "out.mp4",
    ratio="9:16",
    bgm="bgm.mp3",
)
print(result.output, result.duration, result.width, result.height)
```

## 동작 방식 메모

- **전환은 `xfade`가 아니라 페이드 + concat** — 장면마다 0.4초 페이드 인/아웃을 넣은 mp4를
  만들고 concat demuxer로 스트림 복사 결합합니다. 길이가 살짝 어긋난 클립 때문에 전체
  렌더가 깨지지 않고, 문제가 된 장면만 다시 만들 수 있습니다.
- **자막은 이미지 오버레이** — Pillow로 투명 PNG를 만들어 ffmpeg `overlay`로 얹습니다.
  drawtext 필터의 폰트 경로·이스케이프 문제에서 자유롭고, 폰트가 바뀌어도 결과가 같습니다.
  자막 위치는 `subtitle_position`(장면 값 → 최상위 값 → `bottom`)으로 정하고, `"subtitle": false`
  장면은 굽지 않습니다.
- **미리보기는 같은 그림** — `preview`는 `build`와 같은 `render_overlay()`와 같은 캔버스 맞춤
  (`scale`+중앙 `crop`, EXIF 회전)을 Pillow로 재현합니다. 그래서 미리보기와 실제 영상의 자막
  배치·줄바꿈이 같습니다.
- **무음 정리** — `silenceremove`(앞) + `areverse` + `silenceremove`(뒤)로 문장 양끝을
  다듬고 150ms 패딩을 넣어 다음 문장과 붙지 않게 합니다.
- **BGM** — `-stream_loop -1`로 무한 루프, `volume=0.13`, 1.5초 페이드 인 / 2초 페이드 아웃,
  `amix(normalize=0)` + `alimiter`로 내레이션을 덮지 않게 믹싱합니다.
- **이모지 필터** — NFKC 정규화로 전각 문자를 반각으로 바꾸고, 한글 폰트가 보장하는
  문자 집합(한글·ASCII·일부 기호)만 남깁니다.
- **배지 자동 맞춤** — 긴 배지 문구는 글자 크기를 줄여 캔버스 좌우 여백 안에 들어오게 하고,
  그래도 넓으면 `…`로 잘라 가장자리에서 잘린 채 나오지 않게 합니다.

## 테스트

```bash
pytest            # 394 tests, 네트워크 없이 동작 (TTS는 모킹, ffmpeg는 로컬 실행)
```

- 저장소 루트의 `conftest.py`가 `src/`를 `sys.path` 앞에 두어, editable 설치가 없거나 다른 복사본이 설치돼 있어도 이 체크아웃의 코드로 테스트가 돕니다
- 테스트는 실제 ffmpeg로 1~2초짜리 영상을 만들어 결과 길이·해상도까지 검증하고,
  같은 장면으로 뽑은 자막 파일의 마지막 큐가 영상 길이와 맞는지도 확인합니다
- `build --captions`는 자막의 마지막 큐 끝 시간이 렌더된 mp4 길이와 같은지까지 검사합니다
- `lint`는 ffmpeg 없이 도는 테스트로, 사라지는 문자·중복 `id`·짧은 `duration`·넘치는 자막·없는 파일·잘리는 내레이션·오타 키·읽지 못하는 내레이션을 각각 확인합니다
- `report`는 장면 프레임·안전 영역·두 가지 자막 줄 수·이슈 분리·HTML 이스케이프·외부 요청 0건·CLI 출력과 종료 코드를 확인합니다
- `docs/index.html`은 단일 파일·외부 요청 0건·개인정보 0건, 그리고 안에 넣은 상수와 예시 결과가 Python `lint`·`report`·`subtitles`와 같은지 확인합니다(`tests/test_docs.py`)
- `captions`는 WebVTT 이스케이프(`&`·`<`·`>`)·빈 문단 접기·`subtitles` 폴더 출력과 `--json` 큐 목록을 확인합니다
- `preview`는 Pillow만으로 크롭·EXIF 회전·자막/배지 합성·`overlay` 합성·긴 배지 자동 맞춤·`--subtitle-position` 덮어쓰기·CLI 저장 경로까지 확인합니다
- `edge-tts` 호출은 테스트에서 일어나지 않습니다 (네트워크 불필요)
- CI 워크플로 파일은 저장소에 포함하지 않습니다. 커밋 전에 로컬에서 `pytest`를 돌려 주세요

## 프로젝트 구조

```text
kr-shorts-kit/
├── docs/
│   ├── index.html    # 오프라인 단일 HTML 데모 (lint 점검 + 자막 안전 영역 + SRT/VTT 내보내기)
│   └── preview.png   # 데모 미리보기 (1200×800)
├── src/kr_shorts_kit/
│   ├── subtitle.py   # 이모지 필터, 어절 줄바꿈, 오버레이 PNG (배지 자동 맞춤)
│   ├── tts.py        # edge-tts 래퍼 + 무음 트리밍
│   ├── render.py     # 클립 렌더, concat, BGM 믹싱
│   ├── captions.py   # 영상 타임라인 기준 SRT/VTT 내보내기
│   ├── lint.py       # script.json 사전 점검 (kr-shorts lint)
│   ├── report.py     # 단일 HTML 점검 리포트 (kr-shorts report)
│   ├── preview.py    # 장면 정지 화면 미리보기 (kr-shorts preview)
│   ├── script.py     # script.json 로딩/검증
│   └── cli.py        # kr-shorts 명령 (`python -m kr_shorts_kit` 진입점 포함)
├── examples/         # sample_script.json + 이미지 넣는 곳
└── tests/            # 394 pytest 케이스 (test_report.py, test_docs.py 포함)
```

## 기여

이슈·PR 환영합니다. 버그 리포트에는 `kr-shorts check-font --json` 출력과
`script.json`(민감 정보 제외), ffmpeg 버전을 함께 적어 주세요. PR 전에 `pytest`가
통과하는지 확인해 주시면 됩니다.

## 라이선스

MIT © 2026 bhccy — [LICENSE](LICENSE)

## 고지

- 내레이션은 Microsoft Edge의 읽기 음성 엔드포인트를 사용하는 `edge-tts`로 생성됩니다.
  개인 프로젝트에서 쓰기 전에 해당 서비스 약관을 확인하세요.
- 생성한 영상의 내용(사실 관계, 저작권, 초상권, 광고 표시 의무)은 사용자 책임입니다.
  이 도구는 렌더링만 담당합니다.

---

## English

**kr-shorts-kit** is a small Python toolkit that turns a JSON script plus a folder
of images into Korean vertical videos for Shorts, Reels and TikTok.

```bash
pip install -e ".[dev]"
kr-shorts build examples/sample_script.json -o out.mp4 --ratio 9:16 --bgm bgm.mp3
```

Features: `edge-tts` Korean narration with retries, ffmpeg silence trimming,
emoji/unsupported-glyph filtering, word-aware Korean line wrapping with an
orphan-line guard, transparent subtitle/badge PNG overlays for 1080×1920 and
1080×1350 (long badges shrink to fit the canvas), per-clip fade in/out with
concatenation instead of `xfade`, and optional BGM looped at 13% volume with
fade in/out.

`--dry-run` prints the plan (scenes, durations, missing files) without network
access or ffmpeg. `kr-shorts subtitles script.json` exports SRT/WebVTT captions
on the same timeline as the video, so the upload matches the burned subtitles;
`kr-shorts build --captions out.srt` writes them in the same pass, taking cue
lengths from the clips it just rendered (trimmed narration included). WebVTT
cue text is escaped (`&`, `<`, `>`) so special characters display literally,
`-o FOLDER/` writes `<title>.<format>` inside a folder, and `--json` prints the
cue list for scripts.
`kr-shorts lint script.json` preflights the script without ffmpeg or network: it
reports characters a Korean font cannot draw (emoji dropped from subtitles),
duplicate scene ids, durations below the 0.6 s minimum, subtitles that wrap past
the canvas, narration cut off by a shorter explicit duration (with `--audio-dir`),
unknown keys such as `durtion` typos (`unknown-key`, with a did-you-mean hint),
narration files ffmpeg cannot open (`unreadable-narration`), and missing
image/overlay/bgm/narration files, exiting 1 on errors (`--strict` also on
warnings, `--json` for tooling).
`kr-shorts preview script.json` renders still frames (image + the same subtitle
overlay) with Pillow only — no ffmpeg or TTS — to check framing and caption
placement first (`--scene N`, `--ratio`, `--json`). Subtitles can sit `top`,
`center` or `bottom` via `subtitle_position` (script or scene), and
`--subtitle-position` on `build`/`preview` overrides every scene. `rate` and
`voice` are validated against edge-tts formats before rendering.
`kr-shorts report script.json` writes one self-contained HTML preflight report
(no external requests): a 9:16/4:5 frame per scene with the caption wrapped at
the overlay's real line width (about 12.8 Hangul characters on 9:16), badge,
top/bottom UI strips and the 3:4 profile-grid safe area, plus the lint issues,
Before → After text and two line counts (lint width vs render width).
`docs/index.html` is an offline single-file browser demo of the same lint
checks and caption export (paste a script or pick an example, switch subtitle
position, see the safe zones, then preview, copy or download the SRT/VTT) whose
rules and constants match the Python code.
Tests run offline: `pytest` (394 cases).
Requires Python 3.10+ and a Korean font on the system
(`apt-get install fonts-nanum`); ffmpeg ships with `imageio-ffmpeg`.

MIT licensed. Narration is produced with `edge-tts`; check the upstream
service's terms before relying on it.
