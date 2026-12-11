"""의미 검색 테스트: 마감 전 공고 중 질의와 비슷한 것을 찾습니다.

  python -m collector.search "공공기관 홈페이지 구축 및 유지보수"
  python -m collector.search "빅데이터 플랫폼" --all      # 마감된 공고 포함
"""
import argparse

from . import db
from .embed import embed_texts, to_pgvector


def main():
    p = argparse.ArgumentParser()
    p.add_argument("query")
    p.add_argument("-k", type=int, default=15)
    p.add_argument("--all", action="store_true", help="마감된 공고 포함")
    a = p.parse_args()

    q = to_pgvector(embed_texts([a.query])[0])
    where = "" if a.all else "AND (clse_dt IS NULL OR clse_dt > now())"
    sql = f"""
        SELECT 1 - (embedding <=> %s::vector) AS sim, bid_ntce_no, bid_ntce_ord, title,
               dmnd_instt, presmpt_prce, clse_dt
        FROM bid_notice
        WHERE embedding IS NOT NULL {where}
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    """
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(sql, (q, q, a.k))
        for sim, no, ord_, title, dmnd, prce, clse in cur.fetchall():
            prce_s = f"{float(prce)/1e8:,.2f}억" if prce else "-"
            clse_s = clse.strftime("%m-%d %H:%M") if clse else "-"
            print(f"{sim:.3f}  {no}-{ord_}  [{clse_s} 마감] {prce_s:>9}  {title}  ({dmnd})")


if __name__ == "__main__":
    main()
