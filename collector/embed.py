"""임베딩이 없는 공고에 bge-m3 임베딩을 채웁니다.

  python -m collector.embed
"""
import logging

import requests

from . import config, db

log = logging.getLogger("embed")
BATCH = 32


def embed_texts(texts):
    r = requests.post(
        config.EMBED_URL,
        json={"model": config.EMBED_MODEL, "input": texts},
        timeout=120,
    )
    r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in data]


def to_pgvector(v):
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def bid_text(r):
    title, ntce, dmnd, mthd = r
    return f"{title}\n공고기관: {ntce or ''}\n수요기관: {dmnd or ''}\n계약방법: {mthd or ''}"


def prespec_text(r):
    title, order, dmnd = r
    return f"{title}\n발주기관: {order or ''}\n수요기관: {dmnd or ''}"


JOBS = [
    ("bid_notice", "(bid_ntce_no, bid_ntce_ord)",
     "SELECT bid_ntce_no, bid_ntce_ord, title, ntce_instt, dmnd_instt, cntrct_mthd FROM bid_notice "
     "WHERE embedding IS NULL AND title IS NOT NULL LIMIT %s",
     2, bid_text,
     "UPDATE bid_notice SET embedding=%s::vector, embedded_at=now() WHERE bid_ntce_no=%s AND bid_ntce_ord=%s"),
    ("pre_spec", "bf_spec_rgst_no",
     "SELECT bf_spec_rgst_no, title, order_instt, dmnd_instt FROM pre_spec "
     "WHERE embedding IS NULL AND title IS NOT NULL LIMIT %s",
     1, prespec_text,
     "UPDATE pre_spec SET embedding=%s::vector, embedded_at=now() WHERE bf_spec_rgst_no=%s"),
]


def run() -> dict:
    result = {}
    with db.connect() as conn:
        for table, _, select_sql, nkey, text_fn, update_sql in JOBS:
            done = 0
            while True:
                with conn.cursor() as cur:
                    cur.execute(select_sql, (BATCH,))
                    rows = cur.fetchall()
                if not rows:
                    break
                vecs = embed_texts([text_fn(r[nkey:]) for r in rows])
                with conn.cursor() as cur:
                    for r, v in zip(rows, vecs):
                        cur.execute(update_sql, (to_pgvector(v), *r[:nkey]))
                conn.commit()
                done += len(rows)
            result[table] = done
            log.info("%s 임베딩 %d건", table, done)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(run())
