"""1차 필터: 규칙 + 임베딩 유사도 + 리랭커로 분석 대상 공고를 고릅니다.

통과한 공고는 bid_analysis 테이블에 status='pending'으로 들어갑니다.
  python -m collector.filter            # 실행
  python -m collector.filter --dry-run  # 저장하지 않고 결과만 보기
"""
import argparse
import logging

import requests

from . import config, db
from . import profile as prof
from .embed import embed_texts, to_pgvector

log = logging.getLogger("filter")


def rerank(query: str, docs: list) -> list:
    if not config.RERANK_URL or not docs:
        return [None] * len(docs)
    scores = [None] * len(docs)
    try:
        for s in range(0, len(docs), 64):
            chunk = docs[s:s + 64]
            r = requests.post(config.RERANK_URL, json={
                "model": config.RERANK_MODEL, "query": query, "documents": chunk}, timeout=120)
            r.raise_for_status()
            for item in r.json().get("results", []):
                scores[s + item["index"]] = float(item["relevance_score"])
    except Exception as e:
        log.warning("리랭커 호출 실패, 리랭크 없이 진행: %s", e)
    return scores


def candidates(p: dict):
    f = p["filters"]
    qvecs = [to_pgvector(v) for v in embed_texts(p["focus_areas"])]
    sim_expr = "GREATEST(" + ", ".join(["1 - (b.embedding <=> %s::vector)"] * len(qvecs)) + ")"
    params = list(qvecs)

    where = [
        "b.embedding IS NOT NULL",
        "(b.clse_dt IS NULL OR b.clse_dt > now())",
        "a.bid_ntce_no IS NULL",
    ]
    if f.get("info_biz_only"):
        where.append("b.raw->>'infoBizYn' = 'Y'")
    if f.get("min_price"):
        where.append("(b.presmpt_prce IS NULL OR b.presmpt_prce >= %s)")
        params.append(f["min_price"])
    if f.get("max_price"):
        where.append("(b.presmpt_prce IS NULL OR b.presmpt_prce <= %s)")
        params.append(f["max_price"])
    for kw in f.get("exclude_keywords") or []:
        where.append("b.title NOT ILIKE %s")
        params.append(f"%{kw}%")

    sql = f"""
        SELECT b.bid_ntce_no, b.bid_ntce_ord, b.title, b.dmnd_instt, {sim_expr} AS sim
        FROM bid_notice b
        LEFT JOIN bid_analysis a
          ON a.bid_ntce_no = b.bid_ntce_no AND a.bid_ntce_ord = b.bid_ntce_ord
        WHERE {' AND '.join(where)}
    """
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def run(dry_run: bool = False) -> int:
    p = prof.load()
    f = p["filters"]
    min_sim = float(f.get("min_similarity", 0.5))
    inc = f.get("include_keywords") or []

    rows = candidates(p)
    passed = []
    for no, ord_, title, dmnd, sim in rows:
        hit = any(k in (title or "") for k in inc)
        if hit or (sim is not None and sim >= min_sim):
            passed.append([no, ord_, title, dmnd, float(sim or 0), hit])

    query = "다음 회사가 수행하기에 적합한 공공 SI 사업\n" + prof.company_text(p)
    scores = rerank(query, [f"{r[2]} ({r[3] or ''})" for r in passed])
    for r, s in zip(passed, scores):
        r.append(s)
    passed.sort(key=lambda r: (r[5], r[6] if r[6] is not None else -1, r[4]), reverse=True)

    log.info("마감 전 후보 %d건 중 %d건 통과 (유사도 기준 %.2f)", len(rows), len(passed), min_sim)
    if dry_run:
        for no, ord_, title, dmnd, sim, hit, rr in passed[:50]:
            rr_s = f"{rr:.3f}" if rr is not None else "  -  "
            print(f"sim {sim:.3f}  rerank {rr_s}  {'KW' if hit else '  '}  {no}-{ord_}  {title} ({dmnd})")
        return len(passed)

    with db.connect() as conn, conn.cursor() as cur:
        for no, ord_, title, dmnd, sim, hit, rr in passed:
            cur.execute(
                "INSERT INTO bid_analysis (bid_ntce_no, bid_ntce_ord, sim_score, rerank_score, keyword_hit, profile_hash) "
                "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (no, ord_, sim, rr, hit, p["_hash"]),
            )
        conn.commit()
    return len(passed)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print(run(a.dry_run))


if __name__ == "__main__":
    main()
