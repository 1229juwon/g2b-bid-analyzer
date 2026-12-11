# 개발하며 배운 것

## AMD GPU(ROCm)에서 vLLM 운영

### GPU 번호가 두 가지다
`rocm-smi`가 보여주는 GPU 번호와 PyTorch/HIP이 쓰는 디바이스 번호의 순서가 다르다. `rocm-smi` 기준으로 `HIP_VISIBLE_DEVICES`를 지정했다가 이미 다른 모델이 쓰는 GPU에 올라가 `Free memory ... is less than desired GPU memory utilization` 오류가 났다.

→ 배정은 항상 HIP 기준으로 확인한다.
```python
import torch
for i in range(torch.cuda.device_count()):
    free, total = torch.cuda.mem_get_info(i)
    print(i, free / 2**30, total / 2**30)
```

### MI250 = 카드 1장에 GCD 2개
MI250 4장이 디바이스 8개(각 64GB)로 보인다. 텐서 병렬 크기와 모델 배치는 GCD 단위로 계획한다.

### FP8은 쓸 수 없다
gfx90a(MI250)는 FP8 하드웨어 지원이 없다. BF16 원본이나 GPTQ/AWQ 계열을 쓴다.

### 최신 모델의 전용 커널
Qwen4-35B-A3B를 vLLM ROCm 전용 이미지로 시험했다. PyTorch 아키텍처 목록에는 `gfx90a`가 있었지만, 실행 시 `hipErrorInvalidImage`(device kernel image is invalid)로 실패했다. 새 어텐션 구조의 전용 커널이 MI300/MI350용으로만 빌드돼 있었기 때문이다.

→ `torch.cuda.get_arch_list()`에 아키텍처가 있어도 **모델 전용 커널**까지 지원한다는 보장은 없다. 실제 서빙 시험 + 즉시 롤백 경로를 준비하고 시험한다.

### 컨테이너 entrypoint
vLLM OpenAI 이미지의 entrypoint는 이미 `vllm serve`다. 명령에 `vllm serve`를 다시 쓰면 인자 오류가 난다. `--entrypoint vllm` + `serve <model>`로 명시하면 이미지와 상관없이 일관된다.

## LLM 구조화 출력

JSON Schema guided decoding은 편리하지만 만능이 아니다. 긴 입력(수만 토큰)에서 모델이 비정상 토큰을 내면 문법 검사기가 요청 자체를 종료(HTTP 500)한다.

→ 3단 방어
1. guided decoding으로 요청
2. 실패하면 스키마 키 목록을 프롬프트에 넣은 일반 생성으로 재시도
3. 응답에서 코드블록·잡음을 걷어내고 JSON 추출, 점수 범위 보정

## 공공데이터포털 API

- **"등록되지 않은 서비스키"는 키 문제만이 아니다.** 미신청 API, 승인 직후(반영 지연), **잘못된 엔드포인트**에서도 같은 메시지가 나온다. 이미 승인된 다른 API로 키를 먼저 검증하면 원인을 빨리 좁힐 수 있다.
- 서비스 개편으로 엔드포인트와 오퍼레이션 이름에 버전 접미사(`02`)가 붙었다. 블로그나 예전 예제보다 **최신 참고자료(docx)** 를 기준으로 삼는다.
- `type=json`이어도 인증 오류는 XML로 올 수 있다. 본문이 `<`로 시작하는지부터 검사한다.
- 조회기간 제한(최대 7일)이 운영 중에 줄어들 수 있다. 수집은 처음부터 짧은 구간(1일)으로 나눠 호출한다.
- 인증키는 **Decoding** 값을 쓰고 HTTP 라이브러리가 인코딩하게 둔다. Encoding 값을 넣으면 이중 인코딩된다.
- **인증키가 서비스(API)마다 다를 수 있다.** 한 서비스에서 동작하는 키가 다른 서비스에서는 "등록되지 않은 서비스키"가 된다. 활용신청 상세 화면에서 서비스별 키를 확인하고, 코드는 서비스별 키를 따로 받도록 했다 (`G2B_BID_SERVICE_KEY`, `G2B_PRESPEC_SERVICE_KEY`).
- 제안요청서는 공고 첨부가 아니라 **e발주 첨부** API에 있는 경우가 많다.

## 한국 공공문서 파싱

- **HWP**: `hwp5txt`(pyhwp)로 본문 추출. 실패하면 OLE의 `PrvText` 스트림(앞부분 미리보기)이라도 확보하고 그 사실을 표시한다.
- **HWPX**: ZIP 안의 `Contents/section*.xml`. `</hp:p>`를 줄바꿈으로 바꾼 뒤 태그 제거.
- **ZIP 한글 파일명**: UTF-8 플래그가 없으면 Python이 cp437로 디코딩한다. `encode('cp437').decode('cp949')`로 복원.
- **확장자가 없거나 틀린 첨부**: 매직바이트(`%PDF`, OLE `D0CF11E0`, ZIP `PK`)로 판별.
- **다운로드 파일명**: `Content-Disposition`이 cp949 바이트를 latin-1로 보내는 경우가 있어 재디코딩.

## 하나의 LLM을 여럿이 쓸 때

배치 분석이 수만 토큰짜리 문서를 여러 개 동시에 넣으면 채팅 사용자의 첫 응답이 늦어진다.

- vLLM 우선순위 스케줄링으로 배치를 뒤로 미룬다. (서버가 priority 모드가 아닐 때 우선순위를 보내면 거부되므로 설정으로 켜고 끈다.)
- `max-num-batched-tokens`를 줄여 긴 prefill 사이에 다른 요청이 끼어들 틈을 만든다.
- 배치 쪽 동시 요청 수를 제한한다.

## 네트워크

Open WebUI(bridge 네트워크 컨테이너)에서 호스트 네트워크 서비스로 접속할 때, 서버 안에서는 `curl localhost`가 되는데 컨테이너 안에서는 timeout이 났다. 원인은 호스트 방화벽의 기본 차단 정책. Docker 대역에만 해당 포트를 허용해 해결했다.

→ 진단 순서: 호스트에서 확인 → `docker exec <컨테이너> curl` 로 같은 요청 → timeout이면 방화벽, refused면 주소·포트.
