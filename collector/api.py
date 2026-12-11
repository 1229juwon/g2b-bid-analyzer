"""공고 조회·분석 API (Open WebUI 도구가 호출).

  uvicorn collector.api:app --host 0.0.0.0 --port 18020
"""
import os
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from psycopg.types.json import Jsonb

from . import analyze, config, db, rfp
from . import profile as prof
from .embed import embed_texts, to_pgvector

API_TOKEN = os.getenv("API_TOKEN", "")

app = FastAPI(title="나라장터 공고 분석 API", version="1.0")


def auth(authorization: Optional[str] = Header(None)):
    if API_TOKEN and authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(401, "인증 실패: API_TOKEN 확인")


def _rows(sql, params):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/stats", dependencies=[Depends(auth)])
def stats():
    r = _rows("""
        SELECT (SELECT count(*) FROM bid_notice) AS total_bids,
               (SELECT count(*) FROM bid_notice WHERE clse_dt > now()) AS open_bids,
               (SELECT count(*) FROM bid_notice WHERE clse_dt > now() AND raw->>'infoBizYn'='Y') AS open_info_biz,
               (SELECT count(*) FROM bid_analysis WHERE status='done') AS analyzed,
               (SELECT count(*) FROM bid_analysis WHERE rfp_status='done') AS rfp_analyzed,
               (SELECT max(run_at) FROM collect_log WHERE ok) AS last_collect,
               (SELECT max(ntce_dt) FROM bid_notice) AS latest_notice
    """, ())[0]
    return r


@app.get("/recommend", dependencies=[Depends(auth)])
def recommend(min_score: int = 60, limit: int = Query(15, le=50), days: Optional[int] = None):
    """마감 전 분석 공고, 점수순. days를 주면 최근 N일 내 공고만."""
    cond = "AND b.ntce_dt > now() - make_interval(days => %s)" if days else ""
    params = [min_score] + ([days] if days else []) + [limit]
    return _rows(f"""
        SELECT b.bid_ntce_no, b.bid_ntce_ord, b.title, b.ntce_instt, b.dmnd_instt,
               b.presmpt_prce, b.ntce_dt, b.clse_dt, b.detail_url,
               COALESCE(a.rfp_fit_score, a.fit_score) AS score,
               COALESCE(a.rfp_result->>'recommendation', a.recommendation) AS recommendation,
               CASE WHEN a.rfp_status='done' THEN '제안요청서' ELSE '공고정보' END AS basis,
               COALESCE(a.rfp_result->>'summary', a.result->>'summary') AS summary
        FROM bid_analysis a JOIN bid_notice b USING (bid_ntce_no, bid_ntce_ord)
        WHERE a.status IN ('done','manual') AND COALESCE(a.rfp_fit_score, a.fit_score) >= %s
          AND (b.clse_dt IS NULL OR b.clse_dt > now()) {cond}
        ORDER BY score DESC, b.clse_dt
        LIMIT %s""", params)


@app.get("/search", dependencies=[Depends(auth)])
def search(q: str, limit: int = Query(10, le=30), include_closed: bool = False):
    """의미 검색 (임베딩)."""
    v = to_pgvector(embed_texts([q])[0])
    cond = "" if include_closed else "AND (b.clse_dt IS NULL OR b.clse_dt > now())"
    return _rows(f"""
        SELECT b.bid_ntce_no, b.bid_ntce_ord, b.title, b.dmnd_instt, b.presmpt_prce, b.clse_dt,
               b.detail_url, round((1 - (b.embedding <=> %s::vector))::numeric, 3) AS similarity,
               COALESCE(a.rfp_fit_score, a.fit_score) AS score,
               COALESCE(a.rfp_result->>'recommendation', a.recommendation) AS recommendation
        FROM bid_notice b
        LEFT JOIN bid_analysis a USING (bid_ntce_no, bid_ntce_ord)
        WHERE b.embedding IS NOT NULL {cond}
        ORDER BY b.embedding <=> %s::vector
        LIMIT %s""", (v, v, limit))


def _find(bid_no: str):
    rows = _rows("SELECT bid_ntce_no, bid_ntce_ord, raw FROM bid_notice WHERE bid_ntce_no=%s "
                 "ORDER BY bid_ntce_ord DESC LIMIT 1", (bid_no.strip().upper(),))
    if not rows:
        raise HTTPException(404, f"DB에 없는 공고번호: {bid_no}")
    return rows[0]


@app.get("/bids/{bid_no}", dependencies=[Depends(auth)])
def detail(bid_no: str):
    b = _find(bid_no)
    no, o = b["bid_ntce_no"], b["bid_ntce_ord"]
    notice = _rows("""SELECT bid_ntce_no, bid_ntce_ord, title, ntce_instt, dmnd_instt, presmpt_prce, asign_bdgt,
                             cntrct_mthd, ntce_dt, clse_dt, openg_dt, detail_url,
                             raw->>'techAbltEvlRt' AS tech_eval_rate, raw->>'bidPrceEvlRt' AS price_eval_rate,
                             raw->>'dcmtgOprtnDt' AS briefing_dt, raw->>'infoBizYn' AS info_biz
                      FROM bid_notice WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""", (no, o))[0]
    an = _rows("""SELECT status, fit_score, rfp_status, rfp_fit_score, rfp_truncated, feedback,
                         COALESCE(rfp_result, result) AS result, analyzed_at, rfp_analyzed_at
                  FROM bid_analysis WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""", (no, o))
    docs = _rows("""SELECT doc_div, file_name, text_chars, status FROM bid_document
                    WHERE bid_ntce_no=%s AND bid_ntce_ord=%s ORDER BY id""", (no, o))
    return {"notice": notice, "analysis": an[0] if an else None, "documents": docs}


@app.post("/bids/{bid_no}/analyze", dependencies=[Depends(auth)])
def analyze_bid(bid_no: str, deep: bool = True):
    """공고 분석 실행. deep=True면 첨부(제안요청서)까지 읽음. 1~3분 걸릴 수 있음."""
    b = _find(bid_no)
    no, o, raw = b["bid_ntce_no"], b["bid_ntce_ord"], b["raw"]
    p = prof.load()
    company = prof.company_text(p)
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO bid_analysis (bid_ntce_no, bid_ntce_ord, status) VALUES (%s,%s,'manual') "
                    "ON CONFLICT DO NOTHING", (no, o))
        conn.commit()

    res = None
    if deep:
        res = rfp.process(no, o, raw, company)
    if res is None:   # 첨부가 없거나 deep=False → 공고정보만으로 분석
        basic = analyze.call_llm(company, raw)
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE bid_analysis SET status='done', fit_score=%s, recommendation=%s, result=%s,
                               model=%s, profile_hash=%s, analyzed_at=now()
                           WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""",
                        (basic["fit_score"], basic.get("recommendation"), Jsonb(basic), config.LLM_MODEL,
                         p["_hash"], no, o))
            conn.commit()
    return detail(no)


@app.post("/bids/{bid_no}/feedback", dependencies=[Depends(auth)])
def feedback(bid_no: str, value: str):
    if value not in ("적합", "부적합", "참여", "수주", "탈락"):
        raise HTTPException(400, "value: 적합/부적합/참여/수주/탈락")
    b = _find(bid_no)
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO bid_analysis (bid_ntce_no, bid_ntce_ord, status, feedback) VALUES (%s,%s,'manual',%s) "
                    "ON CONFLICT (bid_ntce_no, bid_ntce_ord) DO UPDATE SET feedback=EXCLUDED.feedback",
                    (b["bid_ntce_no"], b["bid_ntce_ord"], value))
        conn.commit()
    return {"ok": True, "bid_ntce_no": b["bid_ntce_no"], "feedback": value}
