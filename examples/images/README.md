# 예시 이미지 / Example images

`../sample_script.json`은 아래 이름의 세로 이미지를 찾습니다.

```
01.jpg  02.jpg  03.jpg  04.jpg  05.jpg
```

1080x1920(9:16) 권장. 아무 사진이나 넣어도 되고, `kr-shorts build`는 이미지를
`scale`+`crop`으로 캔버스에 꽉 차게 맞춥니다. 이미지가 없어도 계획만 확인하려면:

```bash
kr-shorts build examples/sample_script.json --dry-run
kr-shorts lint examples/sample_script.json --no-files   # 대본 점검 / lint the script
kr-shorts preview examples/sample_script.json --scene 1 # 자막 포함 정지 화면 / still frame
```

---

`../sample_script.json` expects five portrait images named `01.jpg` … `05.jpg`
in this folder (1080x1920 recommended). Any photo works: the renderer scales and
crops it to fill the canvas. Use `--dry-run` to inspect the plan without them,
and `kr-shorts preview` to check the caption placement on a still frame.
