"""공고 수집.

예)
  python -m collector.collect                  # 최근 3시간(기본값)
  python -m collector.collect --hours 24       # 최근 24시간
  python -m collector.collect --backfill-days 30   # 지난 30일 일괄 수집
  python -m collector.collect --only bid       # 입찰공고만
"""
import argparse
import logging
from datetime import datetime, timedelta

from . import config, db
from .g2b_client import G2BError, fetch_all, fmt, windows
from .normalize import norm_bid, norm_prespec

log = logging.getLogger("collect")

SOURCES = {
    "bid": (lambda: config.BID_BASE, lambda: config.BID_OP, norm_bid, db.upsert_bid, "bid_ntce_no",
            lambda: config.BID_SERVICE_KEY),
    "prespec": (lambda: config.PRESPEC_BASE, lambda: config.PRESPEC_OP, norm_prespec, db.upsert_prespec,
                "bf_spec_rgst_no", lambda: config.PRESPEC_SERVICE_KEY),
}


def collect_source(conn, name: str, start: datetime, end: datetime) -> int:
    base_f, op_f, norm, upsert, key, key_f = SOURCES[name]
    total = 0
    for ws, we in windows(start, end, hours=24):
        params = {"inqryDiv": "1", "inqryBgnDt": fmt(ws), "inqryEndDt": fmt(we)}
        n = 0
        try:
            with conn.cursor() as cur:
                for it in fetch_all(base_f(), op_f(), params, key=key_f()):
                    row = norm(it)
                    if not row.get(key):
                        continue
                    upsert(cur, row, it)
                    n += 1
            conn.commit()
            db.log(conn, name, ws, we, n, True)
            log.info("%s %s~%s: %d건", name, fmt(ws), fmt(we), n)
        except G2BError as e:
            conn.rollback()
            db.log(conn, name, ws, we, n, False, str(e))
            log.error("%s %s~%s 실패: %s", name, fmt(ws), fmt(we), e)
        total += n
    return total


def run(hours: int = None, backfill_days: int = None, only: str = None) -> dict:
    end = datetime.now()
    if backfill_days:
        start = end - timedelta(days=backfill_days)
    else:
        start = end - timedelta(hours=hours or config.LOOKBACK_HOURS)

    result = {}
    with db.connect() as conn:
        for name in SOURCES:
            if only and name != only:
                continue
            result[name] = collect_source(conn, name, start, end)
    return result


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--hours", type=int)
    p.add_argument("--backfill-days", type=int)
    p.add_argument("--only", choices=list(SOURCES))
    a = p.parse_args()
    print(run(a.hours, a.backfill_days, a.only))


if __name__ == "__main__":
    main()
