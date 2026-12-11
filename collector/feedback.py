"""사람 피드백 기록 (나중에 필터 기준·프롬프트·파인튜닝 개선에 사용).

  python -m collector.feedback R26BK01891465 적합
  python -m collector.feedback R26BK01891465 부적합 --ord 000
값: 적합 / 부적합 / 참여 / 수주 / 탈락
"""
import argparse

from . import db

CHOICES = ["적합", "부적합", "참여", "수주", "탈락"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bid_no")
    ap.add_argument("value", choices=CHOICES)
    ap.add_argument("--ord", default=None)
    a = ap.parse_args()
    with db.connect() as conn, conn.cursor() as cur:
        if a.ord:
            cur.execute("UPDATE bid_analysis SET feedback=%s WHERE bid_ntce_no=%s AND bid_ntce_ord=%s",
                        (a.value, a.bid_no, a.ord))
        else:
            cur.execute("UPDATE bid_analysis SET feedback=%s WHERE bid_ntce_no=%s", (a.value, a.bid_no))
        n = cur.rowcount
        conn.commit()
    print(f"{n}건 기록" if n else "분석 결과에 없는 공고번호입니다.")


if __name__ == "__main__":
    main()
