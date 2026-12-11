# 🏛️ G2B Bid Analyzer

**나라장터(조달청) 입찰공고를 자동으로 수집하고, LLM이 제안요청서까지 읽어 "우리 회사가 참여할 만한 사업인지" 분석해 주는 온프레미스 AI 시스템**

SI 회사의 영업·PM이 매일 수백 건씩 올라오는 공공 용역 공고를 직접 훑어보는 대신, 회사 프로필에 맞는 공고만 골라 적합도 점수·과업 범위·참가자격·리스크·발주처 질의사항까지 정리해 줍니다. 모든 모델은 사내 GPU 서버에서 돌아가며, 외부 LLM API를 쓰지 않습니다.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![vLLM](https://img.shields.io/badge/vLLM-ROCm-orange)
![AMD](https://img.shields.io/badge/AMD-Instinct%20MI250-ED1C24?logo=amd&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Open WebUI](https://img.shields.io/badge/Open%20WebUI-Tool-black)

---

## ✨ 주요 기능

| 기능 | 설명 |
|---|---|
| **공고 자동 수집** | 공공데이터포털 OpenAPI로 입찰공고·사전규격을 매시간 수집 (조회기간 제한 대응, 원문 jsonb 보관) |
| **의미 기반 필터링** | 규칙(정보화사업 여부·금액·제외 키워드) → bge-m3 임베딩 유사도 → bge-reranker 재정렬 |
| **LLM 적합도 분석** | 회사 프로필과 공고를 비교해 점수(0~100)·참여/검토/제외 권고·근거·리스크를 JSON으로 생성 |
| **제안요청서 심층 분석** | e발주 첨부에서 제안요청서·과업지시서를 내려받아 HWP/HWPX/PDF/DOCX/XLSX/ZIP 텍스트 추출 → 과업 범위·투입인력·평가배점·발주처 질의사항까지 분석 |
| **채팅으로 사용** | Open WebUI 도구로 연결: "이번 주 추천 공고 보여줘", "이 공고 제안요청서 읽고 분석해줘" |
| **피드백 루프** | 적합/부적합/참여/수주/탈락 기록 → 필터 보정과 향후 회사 특화 모델 학습 데이터 |

## 🏗️ 아키텍처

```mermaid
flowchart LR
    subgraph EXT[외부]
        API[공공데이터포털<br/>나라장터 OpenAPI]
        G2B[나라장터<br/>첨부파일]
    end

    subgraph SRV[온프레미스 GPU 서버 · AMD MI250]
        C[collector<br/>60분 주기]
        DB[(PostgreSQL<br/>+ pgvector)]
        E[bge-m3<br/>임베딩]
        R[bge-reranker<br/>v2-m3]
        L[Qwen3.6-35B-A3B<br/>vLLM]
        X[문서 추출<br/>HWP·PDF·ZIP]
        A[g2b-api<br/>FastAPI]
        W[Open WebUI]
    end

    U((영업·PM))

    API --> C --> DB
    C --> E --> DB
    C --> R
    C --> L
    G2B --> X --> C
    DB --> A
    A --> L
    W -- Tool 호출 --> A
    U -- 채팅 --> W
```

**처리 흐름**

1. **수집**: 최근 N시간 공고를 1일 단위 구간으로 나눠 페이지 순회 → upsert
2. **임베딩**: 공고명·기관·계약방법을 bge-m3로 벡터화 (pgvector HNSW 인덱스)
3. **1차 필터**: 마감 전 + 정보화사업 + 금액 범위 + 제외 키워드 → 회사 주력 분야와 코사인 유사도 → 리랭커로 정렬
4. **1차 분석**: 공고 메타데이터 40여 개 필드로 Qwen이 적합도 판단
5. **심층 분석**: 60점 이상만 첨부 다운로드 → 제안요청서 우선순위로 최대 6만 자 투입 → 상세 분석
6. **서비스**: FastAPI가 추천·검색·상세·분석·피드백 API 제공 → Open WebUI 도구가 호출

자세한 내용: [docs/architecture.md](docs/architecture.md)

## 🧰 기술 스택

| 영역 | 사용 기술 |
|---|---|
| LLM 서빙 | vLLM (ROCm), Qwen3.6-35B-A3B (MoE, 128K context), 우선순위 스케줄링 |
| 임베딩·검색 | BAAI/bge-m3, BAAI/bge-reranker-v2-m3, PostgreSQL + pgvector (HNSW) |
| 구조화 출력 | JSON Schema guided decoding + 실패 시 일반 생성 폴백 |
| 문서 처리 | pyhwp(hwp5txt), HWPX XML 파싱, PyMuPDF, python-docx, openpyxl, ZIP(cp949 파일명) |
| 백엔드 | Python 3.12, FastAPI, psycopg3, requests |
| UI 연동 | Open WebUI Tools (Valves, event emitter) |
| 인프라 | Docker Compose, AMD Instinct MI250 (gfx90a) × 4 |

## 🔍 분석 결과 예시

> 실제 공고(지자체 공통기반 유지관리 용역, 추정가격 약 244억)를 웹/모바일 SI 회사 프로필로 분석한 결과 (요약)

```json
{
  "fit_score": 45,
  "recommendation": "제외",
  "summary": "245개 지자체 공통기반(HW/SW)과 재해복구시스템 종합 유지관리 사업. 웹/모바일 개발 중심 역량과 달리 서버·스토리지·네트워크 인프라 유지보수와 권역별 현장 대응이 핵심.",
  "project_period": "2027. 1. 1. ~ 2027. 12. 31. (12개월)",
  "scope": ["공통기반 HW/SW 유지보수", "재해복구시스템 운영 및 모의훈련", "권역별 현장센터 운영"],
  "staffing": ["중앙센터 PM 및 분야별 전문가", "6개 이상 권역센터 현장 엔지니어"],
  "evaluation": "기술 90% / 가격 10%. 인프라 유지보수 전문성과 권역 대응 체계가 당락 좌우",
  "questions_for_client": ["유지관리 대상 HW/SW 품목 목록과 버전 정보 제공 요청"]
}
```

공고명의 "유지관리"만 보면 1차 점수가 높게 나올 수 있지만, **제안요청서 15만 자를 읽고 실제 과업이 인프라 사업임을 걸러낸** 사례입니다.

## 💡 개발하며 해결한 문제들

- **AMD GPU에서의 vLLM 운영**: `rocm-smi` 번호와 HIP 디바이스 번호가 달라 엉뚱한 GPU에 모델이 올라가던 문제 → HIP 기준 메모리 조회로 배정
- **구조화 출력 실패**: 긴 입력에서 guided decoding이 `grammar rejected tokens`로 중단 → 자동 폴백 + 이상 출력 감지
- **채팅과 배치의 GPU 경합**: 하나의 LLM을 사용자 채팅과 배치 분석이 공유 → vLLM priority 스케줄링 + 배치 동시성 제한
- **공공 API의 함정**: 버전 접미사(`02`) 누락 시 "등록되지 않은 서비스키" 오류, 조회기간 7일 제한, XML 오류 응답
- **한국 공공문서 파싱**: HWP/HWPX, cp949 ZIP 파일명, 확장자 없는 첨부의 매직바이트 판별
- **최신 모델 도입 검증**: Qwen4를 MI250에서 시험 → 전용 커널의 gfx90a 바이너리 부재 확인 후 보류

자세한 내용: [docs/lessons-learned.md](docs/lessons-learned.md)

## 🚀 실행

```bash
git clone https://github.com/1229juwon/g2b-bid-analyzer.git
cd g2b-bid-analyzer
cp .env.example .env                    # 공공데이터포털 인증키, DB 비밀번호, LLM 주소
cp profile.example.yaml profile.yaml    # 회사 프로필 작성 (판단 기준)
docker compose up -d db
docker compose build
docker compose run --rm collector python -m collector.probe              # API 연결 점검
docker compose run --rm collector python -m collector.collect --backfill-days 30
docker compose up -d collector api
```

필요한 것: OpenAI 호환 LLM 서버(vLLM 등), 임베딩 서버(bge-m3), 공공데이터포털 인증키 (입찰공고정보서비스·사전규격정보서비스).

설치·운영 상세: [docs/setup.md](docs/setup.md)

## 🗺️ 로드맵

- [x] 입찰공고 수집, 임베딩, 의미 검색
- [x] 회사 프로필 기반 필터 + LLM 적합도 분석
- [x] 제안요청서 다운로드·추출·심층 분석
- [x] Open WebUI 도구 연동 (FastAPI)
- [ ] 긴 제안요청서 목차 인식 (평가기준·참가자격 장 우선 투입)
- [ ] 낙찰정보 기반 경쟁사·투찰률 분석
- [ ] 스캔 PDF OCR
- [x] 평가 세트 (규칙 기반 후보 선정, 정확도·정밀도·재현율 측정)
- [ ] LLMOps: Langfuse 트레이싱, Grafana 모니터링
- [ ] 피드백 데이터 기반 적합도 판단 LoRA 학습

## 📁 구조

```
collector/
  g2b_client.py   나라장터 API (페이지 순회, 재시도, 기간 분할)
  collect.py      수집 · normalize.py 정규화 · db.py upsert
  embed.py        임베딩 · search.py 의미 검색
  filter.py       규칙 + 유사도 + 리랭커 1차 필터
  analyze.py      LLM 적합도 분석 (JSON schema, 폴백)
  rfp.py          첨부 목록·다운로드·심층 분석
  extract.py      HWP/HWPX/PDF/DOCX/XLSX/ZIP 텍스트 추출
  api.py          FastAPI (Open WebUI 연동)
  report.py       리포트 · feedback.py 피드백 · run_loop.py 주기 실행
  evalset.py      평가 세트 후보 선정 · 정확도 측정
openwebui/        Open WebUI 도구 코드, 시스템 프롬프트
db/               스키마
```
