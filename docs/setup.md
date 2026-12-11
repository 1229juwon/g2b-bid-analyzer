# 설치·운영 가이드

나라장터 **입찰공고(용역)**와 **사전규격(용역)**을 공공데이터포털 API로 주기적으로 수집해 PostgreSQL(pgvector)에 저장합니다. 저장한 공고에는 bge-m3 임베딩을 채워 넣습니다.

```
공공데이터포털 API ──▶ collector (60분마다) ──▶ PostgreSQL + pgvector
                                 └──▶ vLLM bge-m3 (:18010) 임베딩
```

## 0. 준비
- 공공데이터포털 활용신청 (승인 후 1~2시간 지나야 키가 동작하는 경우가 있음)
  - 조달청_나라장터 입찰공고정보서비스
  - 조달청_나라장터 사전규격정보서비스
- 임베딩 서버(`vllm-embed`, 포트 18010) 실행 중

## 1. 설치
```bash
git clone https://github.com/1229juwon/g2b-bid-analyzer.git
cd g2b-bid-analyzer
cp .env.example .env
cp profile.example.yaml profile.yaml
vi .env                # G2B_SERVICE_KEY, DB_PASSWORD, DB_DSN 비밀번호 수정
chmod 600 .env
```
인증키는 **일반 인증키(Decoding)** 값을 넣으세요. Encoding 값을 넣으면 이중 인코딩돼서 `SERVICE_KEY_IS_NOT_REGISTERED` 오류가 납니다.

## 2. DB 실행
```bash
docker compose up -d db
docker compose ps        # g2b-db 가 healthy 인지 확인
```

## 3. API 연결 점검 (중요)
```bash
docker compose build collector
docker compose run --rm collector python -m collector.probe
```
- 각 서비스마다 `성공: 최근 24시간 N건`과 응답 필드 목록이 나오면 정상입니다.
- 출력된 `.env에 넣을 값`이 기본값과 다르면 `.env`를 그 값으로 고칩니다.
- 응답 필드 목록은 다음 단계(정규화 필드 매핑) 점검용으로 저장해 두세요.

## 4. 과거 공고 채우기 (최초 1회)
```bash
docker compose run --rm collector python -m collector.collect --backfill-days 30
docker compose run --rm collector python -m collector.embed
```

## 5. 상시 실행
```bash
docker compose up -d collector
docker logs -f g2b-collector
```
60분마다 최근 3시간치를 다시 조회합니다(겹치는 구간은 덮어쓰기라 중복 없음).

## 6. 확인
```bash
# 의미 검색 테스트 (마감 전 공고)
docker compose run --rm collector python -m collector.search "공공기관 홈페이지 구축 및 유지보수"

# DB 직접 조회
docker exec -it g2b-db psql -U g2b -d g2b -c \
  "select count(*), count(embedding), max(ntce_dt) from bid_notice;"
docker exec -it g2b-db psql -U g2b -d g2b -c \
  "select run_at, source, fetched, ok, left(message,80) from collect_log order by id desc limit 10;"
```

## 오류 대처
| 메시지 | 원인 / 조치 |
|---|---|
| `SERVICE_KEY_IS_NOT_REGISTERED` | Decoding 키인지 확인, 승인 직후면 1~2시간 대기 |
| `PERMISSION_DENIED` | 해당 API 활용신청 누락 |
| `LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS` | 일일 호출 한도 초과 → 다음날 재시도, 트래픽 증설 신청 |
| `NO_OPENAPI_SERVICE_ERROR` | 호출 주소/오퍼레이션 이름 변경 → probe 결과로 `.env` 수정 |
| 임베딩 중 오류 | `curl localhost:18010/v1/models` 로 임베딩 서버 확인 |

## 파일 구성
```
collector/
  config.py      환경 변수
  g2b_client.py  API 호출 (페이지 순회, 재시도, 7일 제한 대응)
  normalize.py   응답 → DB 컬럼 변환 (원문은 raw jsonb에 그대로 보관)
  db.py          upsert, 수집 로그
  collect.py     수집 실행
  embed.py       임베딩 채우기
  search.py      의미 검색 테스트
  probe.py       API 연결 점검
  run_loop.py    주기 실행
db/schema.sql    테이블 정의
```

---

# 2단계: 1차 필터 + LLM 적합도 분석

```
bid_notice ─▶ filter (규칙 + 임베딩 유사도 + 리랭커) ─▶ bid_analysis(pending)
                                                        └▶ analyze (Qwen, JSON) ─▶ bid_analysis(done)
                                                                                   └▶ report
```

## 업그레이드 (이전 단계를 설치한 경우)
```bash
git pull   # 최신 코드 받기 (.env, data/ 는 유지)
docker exec -i g2b-db psql -U g2b -d g2b < db/002_analysis.sql   # 분석 테이블 추가
cat .env.example | sed -n '/# LLM 분석/,$p' >> .env              # LLM 설정 추가
docker compose build collector
docker compose up -d --force-recreate collector
```

## 사용법
```bash
vi profile.yaml                                                     # 회사 프로필 작성 (가장 중요)
docker compose run --rm collector python -m collector.filter --dry-run   # 어떤 공고가 걸리는지 미리 보기
docker compose run --rm collector python -m collector.filter            # 후보 등록
docker compose run --rm collector python -m collector.analyze --limit 5 # 5건만 먼저 분석
docker compose run --rm collector python -m collector.report            # 결과 보기
docker compose run --rm collector python -m collector.report --md /app/out/report.md   # ./out/report.md 저장
docker compose run --rm collector python -m collector.analyze --bid R26BK01891465     # 특정 공고 바로 분석
docker compose run --rm collector python -m collector.feedback R26BK01891465 부적합    # 피드백 기록
```
상시 실행 중인 수집기는 매 주기마다 수집 → 임베딩 → 필터 → 분석을 자동으로 수행합니다 (`ANALYZE_IN_LOOP=true`).

## 튜닝 팁
- `--dry-run` 결과에 엉뚱한 공고가 많으면 `min_similarity`를 올리거나 `exclude_keywords` 추가.
- 놓치는 공고가 있으면 `focus_areas`에 그 공고 제목과 비슷한 문장을 추가.
- profile.yaml 수정 후 기존 분석을 다시 하려면:
  `docker exec -it g2b-db psql -U g2b -d g2b -c "delete from bid_analysis where feedback is null;"`
- 판단 품질을 높이려면 `.env`의 `LLM_THINKING=true` (느려지지만 정확도↑).

---

# 3단계: 제안요청서(첨부파일) 분석

```
1차 분석 60점 이상 ─▶ 첨부 목록 (공고첨부 + e발주첨부) ─▶ 다운로드 (./files)
                    ─▶ 텍스트 추출 (hwp/hwpx/pdf/docx/xlsx/zip) ─▶ Qwen 심층 분석 ─▶ 리포트
```
- e발주 첨부: 제안요청서·과업지시서가 주로 여기 있음 (`getBidPblancListInfoEorderAtchFileInfo02`)
- LLM에는 제안요청서 > 공고문 > 평가기준 > 기타 > 서식류 순으로 최대 60,000자 투입
- 스캔 PDF(이미지)는 텍스트가 없어 `empty`로 표시됨 (OCR은 이후 단계)

## 업그레이드
```bash
docker exec -i g2b-db psql -U g2b -d g2b < db/003_rfp.sql
grep -q '^RFP_MIN_SCORE=' .env || sed -n '/# 제안요청서 분석/,$p' .env.example >> .env
mkdir -p files
docker compose build collector
```

## 사용법
```bash
# 1) 특정 공고: 다운로드·추출만 해서 파일이 잘 읽히는지 확인
docker compose run --rm collector python -m collector.rfp --bid R26BK01891465 --docs-only
# 2) 특정 공고: 심층 분석까지
docker compose run --rm collector python -m collector.rfp --bid R26BK01891465
# 3) 1차 점수 60점 이상 공고 일괄 처리 (최대 10건)
docker compose run --rm collector python -m collector.rfp
# 4) 리포트 (RFP 표시 = 제안요청서 근거 분석)
docker compose run --rm collector python -m collector.report --md /app/out/report.md
```
상시 실행 중이면 매 주기마다 자동으로 처리합니다.

## 첨부 처리 현황 확인
```bash
docker exec -it g2b-db psql -U g2b -d g2b -c \
  "select status, count(*), sum(text_chars) from bid_document group by status;"
docker exec -it g2b-db psql -U g2b -d g2b -c \
  "select bid_ntce_no, file_name, left(error,100) from bid_document where status='error' limit 10;"
```

---

# 4단계: Open WebUI 연결

```
Open WebUI 채팅 ─▶ 도구(g2b_tool.py) ─▶ g2b-api(:18020) ─▶ DB / Qwen / 첨부 분석
```

## 1) API 서버 실행
```bash
grep -q '^API_TOKEN=' .env || echo "API_TOKEN=$(openssl rand -hex 16)" >> .env
grep API_TOKEN .env                      # 이 값을 도구 설정에 넣습니다
docker compose build
docker compose up -d api
curl -s localhost:18020/health           # {"ok":true}
```

## 2) Open WebUI 컨테이너에서 API가 보이는지 확인
```bash
docker exec open-webui curl -s http://172.17.0.1:18020/health
```
`{"ok":true}`가 아니면 `172.17.0.1` 대신 서버 IP로 시도하고, 되는 주소를 도구 설정(api_url)에 넣으세요.

## 3) 도구 등록
Open WebUI → 워크스페이스 → 도구 → `+` → `openwebui/g2b_tool.py` 내용 전체 붙여넣기 → 저장
→ 도구의 톱니바퀴(Valves): `api_url`, `api_token` 입력

## 4) 전용 모델 만들기
워크스페이스 → 모델 → `+`
- 이름: 나라장터 분석 도우미 / 기본 모델: Qwen3.6-35B-A3B
- 시스템 프롬프트: `openwebui/system_prompt.md` 내용
- 도구: "나라장터 공고 분석" 체크
- 고급 파라미터 → 함수 호출(Function Calling): `Native`
- 저장 후 접근 권한을 팀원에게 공개

## 예시 질문
- 이번 주 추천 공고 보여줘
- 마감 3일 남은 공고 중 참여할 만한 거 있어?
- AI 챗봇 구축 관련 공고 찾아줘
- R26BK01891465 제안요청서 읽고 분석해줘
- 이 공고는 우리랑 안 맞아 (피드백 기록)
- 수집 현황 알려줘

---

# 평가 세트 (분석 품질 측정)

정답을 아는 공고 30건 정도로, 프롬프트·프로필·모델을 바꿀 때마다 정확도를 숫자로 비교합니다.

```bash
# 1) 규칙 파일 준비 (회사 실적 기준으로 작성)
cp eval/eval_rules.example.yaml eval/eval_rules.yaml   # 또는 .env 의 EVAL_DIR 로 다른 폴더 지정

# 2) 후보 뽑기 → eval/candidates.csv
docker compose run --rm collector python -m collector.evalset build --days 60

# 3) candidates.csv 검토: use(Y/N), label(참여/제외) 수정 → eval/eval_set.csv 로 저장

# 4) 평가 실행 (DB 저장 안 함) → eval/results/*.csv, eval/history.csv
docker compose run --rm collector python -m collector.evalset run
```
