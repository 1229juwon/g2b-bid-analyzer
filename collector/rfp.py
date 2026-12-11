"""제안요청서 분석: 첨부파일 목록 조회 → 다운로드 → 텍스트 추출 → Qwen 심층 분석.

대상: 1차 분석 점수가 RFP_MIN_SCORE 이상인 마감 전 공고 (기본 60점)
  python -m collector.rfp                       # 대상 공고 처리 (최대 RFP_MAX_PER_RUN 건)
  python -m collector.rfp --bid R26BK01891465   # 특정 공고 처리 후 결과 출력
  python -m collector.rfp --bid R26BK01891465 --docs-only   # 다운로드·추출만 (LLM 없이)
"""
import argparse
import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote

import requests
from psycopg.types.json import Jsonb

from . import config, db
from . import profile as prof
from .analyze import SCHEMA as BASE_SCHEMA, bid_text, chat_json
from .extract import extract
from .g2b_client import G2BError, fetch_all

log = logging.getLogger("rfp")

_dl = requests.Session()
_dl.headers["User-Agent"] = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                             "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

PRIORITY = [
    (0, re.compile(r"제안요청|과업지시|과업내용|과업설명|요구사항|RFP", re.I)),
    (1, re.compile(r"공고|입찰안내|입찰설명")),
    (2, re.compile(r"평가|배점|기준")),
]
SKIP = re.compile(r"서식|양식|청렴|서약|위임장|확약|각서")   # 제출 서식류는 뒤로 미룸


def priority(doc_div: str, name: str) -> int:
    s = f"{doc_div or ''} {name or ''}"
    for p, rx in PRIORITY:
        if rx.search(s):
            return p
    return 4 if SKIP.search(s) else 3


# ---------------------------------------------------------------- 1) 첨부 목록
def list_attachments(raw: dict, bid_no: str, bid_ord: str) -> list:
    files = []
    for i in range(1, 11):
        url = raw.get(f"ntceSpecDocUrl{i}")
        if url:
            files.append({"source": "spec", "doc_div": "공고첨부",
                          "name": raw.get(f"ntceSpecFileNm{i}") or f"file{i}", "url": html.unescape(url)})
    if raw.get("stdNtceDocUrl"):
        files.append({"source": "spec", "doc_div": "표준공고서", "name": "표준공고서",
                      "url": html.unescape(raw["stdNtceDocUrl"])})
    try:
        for it in fetch_all(config.BID_BASE, config.EORDER_OP, {"inqryDiv": "2", "bidNtceNo": bid_no},
                              rows=100, key=config.BID_SERVICE_KEY):
            if str(it.get("bidNtceOrd") or bid_ord) != bid_ord or not it.get("eorderAtchFileUrl"):
                continue
            files.append({"source": "eorder", "doc_div": it.get("eorderDocDivNm") or "e발주",
                          "name": it.get("eorderAtchFileNm") or f"eorder{it.get('atchSno')}",
                          "url": html.unescape(it["eorderAtchFileUrl"])})
    except G2BError as e:
        log.warning("%s e발주 첨부 조회 실패: %s", bid_no, e)
    # URL 중복 제거
    seen, out = set(), []
    for f in files:
        if f["url"] not in seen:
            seen.add(f["url"])
            out.append(f)
    return out


# ---------------------------------------------------------------- 2) 다운로드
def _filename_from_headers(r, fallback):
    cd = r.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    if not m:
        return fallback
    name = unquote(m.group(1))
    try:   # 서버가 euc-kr 바이트를 latin-1로 보낸 경우
        name = name.encode("latin-1").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return name


def download(url: str, fallback_name: str, dest: Path):
    r = _dl.get(url, timeout=120, allow_redirects=True)
    r.raise_for_status()
    ctype = r.headers.get("Content-Type", "")
    if "text/html" in ctype and len(r.content) < 20000:
        raise RuntimeError(f"파일 대신 HTML 응답 (로그인/만료 페이지일 수 있음): {r.text[:150]!r}")
    name = _filename_from_headers(r, fallback_name)
    safe = re.sub(r'[\\/:*?"<>|]', "_", name)[:150]
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / safe
    path.write_bytes(r.content)
    return name, path, r.content


def fetch_docs(bid_no: str, bid_ord: str, raw: dict) -> int:
    files = list_attachments(raw, bid_no, bid_ord)
    dest = Path(config.FILES_DIR) / f"{bid_no}-{bid_ord}"
    n = 0
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT url FROM bid_document WHERE bid_ntce_no=%s AND bid_ntce_ord=%s AND status<>'error'",
                    (bid_no, bid_ord))
        done = {r[0] for r in cur.fetchall()}
        for f in files:
            if f["url"] in done:
                continue
            try:
                name, path, data = download(f["url"], f["name"], dest)
                parts = extract(name, data)
                cur.execute("DELETE FROM bid_document WHERE bid_ntce_no=%s AND bid_ntce_ord=%s AND url=%s "
                            "AND status='error'", (bid_no, bid_ord, f["url"]))
                for member, text in parts:
                    cur.execute("""
                        INSERT INTO bid_document (bid_ntce_no, bid_ntce_ord, source, doc_div, file_name, url, path,
                                                  size, text, text_chars, status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (bid_no, bid_ord, f["source"], f["doc_div"], member, f["url"], str(path),
                         len(data), text, len(text), "ok" if text else "empty"))
                    n += 1
                log.info("  %s [%s] %s → %s", bid_no, f["doc_div"], name,
                         ", ".join(f"{len(t):,}자" for _, t in parts))
            except Exception as e:
                cur.execute("""
                    INSERT INTO bid_document (bid_ntce_no, bid_ntce_ord, source, doc_div, file_name, url, status, error)
                    VALUES (%s,%s,%s,%s,%s,%s,'error',%s) ON CONFLICT DO NOTHING""",
                    (bid_no, bid_ord, f["source"], f["doc_div"], f["name"], f["url"], str(e)[:1000]))
                log.warning("  %s 다운로드 실패 %s: %s", bid_no, f["name"], e)
            conn.commit()
    return n


# ---------------------------------------------------------------- 3) LLM 입력 만들기
def build_rfp_text(bid_no: str, bid_ord: str):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT doc_div, file_name, text FROM bid_document
                       WHERE bid_ntce_no=%s AND bid_ntce_ord=%s AND status='ok'""", (bid_no, bid_ord))
        docs = cur.fetchall()
    docs.sort(key=lambda d: (priority(d[0], d[1]), -len(d[2])))
    budget, parts, used, truncated = config.RFP_MAX_CHARS, [], 0, False
    for doc_div, name, text in docs:
        header = f"\n\n===== [{doc_div}] {name} =====\n"
        room = budget - used - len(header)
        if room <= 500:
            truncated = True
            break
        if len(text) > room:
            text = text[:room] + "\n...(이하 생략)"
            truncated = True
        parts.append(header + text)
        used += len(header) + len(text)
    return "".join(parts), used, truncated


# ---------------------------------------------------------------- 4) 심층 분석
RFP_SCHEMA = json.loads(json.dumps(BASE_SCHEMA))
RFP_SCHEMA["properties"].update({
    "project_period": {"type": "string"},
    "budget_info": {"type": "string"},
    "scope": {"type": "array", "items": {"type": "string"}},
    "deliverables": {"type": "array", "items": {"type": "string"}},
    "staffing": {"type": "array", "items": {"type": "string"}},
    "evaluation_criteria": {"type": "array", "items": {"type": "string"}},
    "questions_for_client": {"type": "array", "items": {"type": "string"}},
})
RFP_SCHEMA["required"] = RFP_SCHEMA["required"] + [
    "project_period", "budget_info", "scope", "deliverables", "staffing",
    "evaluation_criteria", "questions_for_client"]

RFP_SYSTEM = """당신은 공공 SI 사업 입찰 전략 컨설턴트입니다.
회사 프로필, 입찰공고 정보, 그리고 첨부된 제안요청서·과업지시서 원문을 읽고 참여 여부를 판단합니다.

원칙:
- 반드시 첨부 문서 내용을 근거로 판단하고, 문서에 없는 내용은 추측하지 말 것.
- fit_score: 0~100 (80 이상 적극 참여, 60~79 검토, 60 미만 제외 권장). 과업 내용·기술·실적·참가자격·인력요건·기간·예산 적정성을 종합.
- scope: 실제 과업 범위를 구체적으로 (시스템/기능 단위).
- staffing: 투입인력 수·등급·자격요건·상주 여부.
- evaluation_criteria: 기술평가 항목과 배점, 정량/정성 구분.
- eligibility_check: 참가자격(업종, 지역, 실적, 인증, 공동수급, 하도급 제한 등)을 회사 프로필과 대조해 충족/미충족/확인필요.
- risks: 짧은 기간, 과도한 요구, 지체상금, 무상 유지보수, 저작권 귀속, 보안 요건 등 사업 수행상 위험.
- questions_for_client: 문서에서 불명확해 발주처에 질의할 사항.
- 문서가 잘린 경우 그 사실을 감안할 것.
- 회사 프로필의 '판단 원칙'이 있으면 우선 적용하되, 제외 원칙은 핵심 과업이 명확히 해당할 때만 적용할 것.
- 금액은 '억 원' 표기를 그대로 쓸 것. '공동수급 불허'는 단독 입찰 의무일 뿐 감점 요인이 아님.
  '협상에 의한 계약'·높은 기술평가 비중도 공공 SW 사업의 일반 방식이라 감점 요인이 아님.
- summary는 2~3문장, 각 목록 항목은 한 문장으로 간결하게. 모든 문장은 한국어."""


def call_llm_rfp(company: str, raw: dict, rfp_text: str, truncated: bool) -> dict:
    note = "\n(문서 분량이 많아 일부만 포함됨)" if truncated else ""
    messages = [
        {"role": "system", "content": RFP_SYSTEM},
        {"role": "user", "content": f"[회사 프로필]\n{company}\n\n[입찰공고]\n{bid_text(raw)}\n\n"
                                    f"[첨부 문서]{note}{rfp_text}\n\n위 내용을 분석해 JSON으로 답하세요."},
    ]
    return chat_json(messages, RFP_SCHEMA, "rfp_analysis",
                     12000 if config.LLM_THINKING else 6144, 1200)


def process(bid_no: str, bid_ord: str, raw: dict, company: str, docs_only=False, fetch=True):
    if fetch:
        fetch_docs(bid_no, bid_ord, raw)
    text, chars, truncated = build_rfp_text(bid_no, bid_ord)
    if docs_only:
        return {"chars": chars, "truncated": truncated}
    with db.connect() as conn, conn.cursor() as cur:
        if chars < 300:
            cur.execute("""UPDATE bid_analysis SET rfp_status='no_docs', rfp_chars=%s, rfp_analyzed_at=now()
                           WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""", (chars, bid_no, bid_ord))
            conn.commit()
            return None
        try:
            res = call_llm_rfp(company, raw, text, truncated)
            cur.execute("""UPDATE bid_analysis SET rfp_status='done', rfp_fit_score=%s, rfp_result=%s,
                               rfp_chars=%s, rfp_truncated=%s, rfp_error=NULL, rfp_analyzed_at=now()
                           WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""",
                        (res["fit_score"], Jsonb(res), chars, truncated, bid_no, bid_ord))
            conn.commit()
            return res
        except Exception as e:
            cur.execute("""UPDATE bid_analysis SET rfp_status='error', rfp_error=%s, rfp_analyzed_at=now()
                           WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""", (str(e)[:2000], bid_no, bid_ord))
            conn.commit()
            log.error("%s 심층 분석 실패: %s", bid_no, e)
            return None


def run(limit: int = None) -> dict:
    p = prof.load()
    company = prof.company_text(p)
    limit = limit or config.RFP_MAX_PER_RUN
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT a.bid_ntce_no, a.bid_ntce_ord, b.raw FROM bid_analysis a
            JOIN bid_notice b USING (bid_ntce_no, bid_ntce_ord)
            WHERE a.status='done' AND a.fit_score >= %s AND a.rfp_status IS NULL
              AND (b.clse_dt IS NULL OR b.clse_dt > now())
            ORDER BY a.fit_score DESC, b.clse_dt LIMIT %s""", (config.RFP_MIN_SCORE, limit))
        rows = cur.fetchall()
    if not rows:
        return {"rfp_analyzed": 0}

    # 다운로드·추출은 순차 (조달청 서버 부하 고려), LLM 분석은 병렬
    for no, o, raw in rows:
        fetch_docs(no, o, raw)
    with ThreadPoolExecutor(max_workers=max(1, config.LLM_CONCURRENCY // 2)) as ex:
        results = list(ex.map(lambda r: process(r[0], r[1], r[2], company, fetch=False), rows))
    ok = sum(1 for r in results if r)
    log.info("제안요청서 분석 %d/%d건", ok, len(rows))
    return {"rfp_analyzed": ok, "targets": len(rows)}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--bid")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--docs-only", action="store_true")
    a = ap.parse_args()
    if not a.bid:
        print(run(a.limit))
        return

    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT bid_ntce_no, bid_ntce_ord, raw FROM bid_notice WHERE bid_ntce_no=%s "
                    "ORDER BY bid_ntce_ord DESC LIMIT 1", (a.bid,))
        row = cur.fetchone()
        if not row:
            print("DB에 없는 공고번호입니다.")
            return
        # 1차 분석을 안 거친 공고도 처리할 수 있게 행을 만들어 둠
        cur.execute("INSERT INTO bid_analysis (bid_ntce_no, bid_ntce_ord, status) VALUES (%s,%s,'manual') "
                    "ON CONFLICT DO NOTHING", (row[0], row[1]))
        conn.commit()
    company = prof.company_text(prof.load())
    res = process(row[0], row[1], row[2], company, docs_only=a.docs_only)

    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT source, doc_div, file_name, text_chars, status, left(error,120)
                       FROM bid_document WHERE bid_ntce_no=%s AND bid_ntce_ord=%s ORDER BY id""", (row[0], row[1]))
        print("\n[첨부파일]")
        for s, d, n, c, st, err in cur.fetchall():
            print(f"  {st:5} {s:6} [{d}] {n}  {c or 0:,}자 {err or ''}")
    print()
    print(json.dumps(res, ensure_ascii=False, indent=2) if res else "분석 결과 없음 (문서 없음 또는 오류, 위 목록 확인)")


if __name__ == "__main__":
    main()
