# 아키텍처

## 구성 요소

| 구성 | 역할 | 비고 |
|---|---|---|
| `collector` | 수집 → 임베딩 → 필터 → 분석 → 심층 분석을 주기 실행 | `run_loop.py`, 기본 60분 |
| `api` | 조회·분석 REST API | FastAPI, Bearer 토큰 |
| `db` | 공고·분석·첨부·로그 저장 | PostgreSQL 16 + pgvector |
| LLM 서버 | 적합도·심층 분석 | OpenAI 호환 (vLLM) |
| 임베딩 / 리랭커 서버 | 의미 검색, 후보 정렬 | vLLM pooling runner |
| Open WebUI | 사용자 채팅 UI | 워크스페이스 Tool로 api 호출 |

## 데이터 모델

```
bid_notice (입찰공고)            pre_spec (사전규격)
  PK (bid_ntce_no, bid_ntce_ord)   PK bf_spec_rgst_no
  title, 기관, 금액, 일시...         title, 기관, 예산...
  raw jsonb  ← API 응답 원문        raw jsonb
  embedding vector(1024)           embedding vector(1024)
        │
        ├── bid_analysis (1:1)
        │     sim_score, rerank_score, keyword_hit
        │     fit_score, recommendation, result jsonb        ← 1차 분석
        │     rfp_fit_score, rfp_result jsonb, rfp_truncated ← 심층 분석
        │     feedback                                       ← 사람 판단
        │
        └── bid_document (1:N)
              source(spec/eorder), doc_div, file_name, text, status

collect_log : 수집 구간별 성공/실패
```

**원문(raw) 전체 보관**: 정규화 컬럼 외에 응답 전체를 jsonb로 저장해, API 필드가 바뀌거나 나중에 새 필드(예: `infoBizYn` 정보화사업여부)가 필요해도 재수집이 필요 없다.

## 1차 필터

```
마감 전 공고
  └ infoBizYn = 'Y' (선택)
    └ 추정가격 범위
      └ 제외 키워드 (청소, 경비, 시설물 ...)
        └ max(cos_sim(공고, 주력분야_i)) ≥ 기준  또는  포함 키워드 일치
          └ 리랭커(query = 회사 프로필) 점수로 정렬
            └ bid_analysis(status=pending)
```

주력 분야는 문장 목록으로 두고 각각 임베딩해 최댓값을 쓴다. 공고 제목과 비슷한 말투로 쓸수록 잘 잡힌다.

## LLM 분석

- **입력**: 회사 프로필 + 공고 필드 40여 개(분류, 금액, 평가비율, 지역·업종 제한, 공동수급, 설명회 등) + 첨부파일명
- **출력**: JSON Schema로 고정 (`fit_score`, `recommendation`, `summary`, `fit_reasons`, `risks`, `eligibility_check[]`, `next_actions` ...)
- **구조화 출력 폴백**: guided decoding 요청 실패(HTTP 500 등) → 스키마 키 목록을 프롬프트에 넣은 일반 요청으로 재시도 → 코드블록/잡음 속 JSON 추출
- **이상 출력 감지**: `!` 반복 출력(긴 입력에서의 수치 이상 징후)을 오류로 분류

## 제안요청서 심층 분석

1. **첨부 목록**: 공고 응답의 `ntceSpecDocUrl1~10` + e발주 첨부 API (`getBidPblancListInfoEorderAtchFileInfo02`) — SI 용역의 제안요청서는 대부분 e발주 쪽
2. **다운로드**: `Content-Disposition` 파일명 복원(UTF-8 / cp949), HTML 오류 페이지 감지
3. **추출**: 확장자 + 매직바이트 판별 → HWP(hwp5txt, 실패 시 PrvText), HWPX(XML), PDF, DOCX(표 포함), XLSX, ZIP(재귀, cp949 파일명)
4. **투입 순서**: 제안요청서·과업지시서 > 공고문 > 평가기준 > 기타 > 서식류, 최대 `RFP_MAX_CHARS`
5. **분석**: 1차 스키마 + 사업기간·예산·과업 범위·산출물·투입인력·평가 배점·발주처 질의사항

## GPU 자원 공유

하나의 LLM을 채팅 사용자와 배치 분석이 함께 쓴다.

- vLLM `--scheduling-policy priority`, 배치 요청은 `priority=10` (채팅은 기본 0)
- `--max-num-batched-tokens 16384`로 긴 prefill을 잘게 나눠 채팅 지연 완화
- 배치 동시성 `LLM_CONCURRENCY=4`, 심층 분석은 그 절반
- prefix caching: 시스템 프롬프트 + 회사 프로필이 모든 요청 앞에 공통으로 붙어 캐시 효율이 높음
