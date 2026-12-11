import psycopg
from psycopg.types.json import Jsonb

from . import config


def connect():
    return psycopg.connect(config.DB_DSN, autocommit=False)


BID_UPSERT = """
INSERT INTO bid_notice (bid_ntce_no, bid_ntce_ord, title, ntce_instt, dmnd_instt,
    ntce_dt, clse_dt, openg_dt, presmpt_prce, asign_bdgt, cntrct_mthd, detail_url,
    attachments, raw)
VALUES (%(bid_ntce_no)s, %(bid_ntce_ord)s, %(title)s, %(ntce_instt)s, %(dmnd_instt)s,
    %(ntce_dt)s, %(clse_dt)s, %(openg_dt)s, %(presmpt_prce)s, %(asign_bdgt)s, %(cntrct_mthd)s,
    %(detail_url)s, %(attachments)s, %(raw)s)
ON CONFLICT (bid_ntce_no, bid_ntce_ord) DO UPDATE SET
    title = EXCLUDED.title, ntce_instt = EXCLUDED.ntce_instt, dmnd_instt = EXCLUDED.dmnd_instt,
    ntce_dt = EXCLUDED.ntce_dt, clse_dt = EXCLUDED.clse_dt, openg_dt = EXCLUDED.openg_dt,
    presmpt_prce = EXCLUDED.presmpt_prce, asign_bdgt = EXCLUDED.asign_bdgt,
    cntrct_mthd = EXCLUDED.cntrct_mthd, detail_url = EXCLUDED.detail_url,
    attachments = EXCLUDED.attachments, raw = EXCLUDED.raw, updated_at = now(),
    embedding = CASE WHEN bid_notice.title IS DISTINCT FROM EXCLUDED.title
                     THEN NULL ELSE bid_notice.embedding END
"""

PRESPEC_UPSERT = """
INSERT INTO pre_spec (bf_spec_rgst_no, title, order_instt, dmnd_instt, rcpt_dt,
    opnin_clse_dt, asign_bdgt, bid_ntce_nos, attachments, raw)
VALUES (%(bf_spec_rgst_no)s, %(title)s, %(order_instt)s, %(dmnd_instt)s, %(rcpt_dt)s,
    %(opnin_clse_dt)s, %(asign_bdgt)s, %(bid_ntce_nos)s, %(attachments)s, %(raw)s)
ON CONFLICT (bf_spec_rgst_no) DO UPDATE SET
    title = EXCLUDED.title, order_instt = EXCLUDED.order_instt, dmnd_instt = EXCLUDED.dmnd_instt,
    rcpt_dt = EXCLUDED.rcpt_dt, opnin_clse_dt = EXCLUDED.opnin_clse_dt,
    asign_bdgt = EXCLUDED.asign_bdgt, bid_ntce_nos = EXCLUDED.bid_ntce_nos,
    attachments = EXCLUDED.attachments, raw = EXCLUDED.raw, updated_at = now(),
    embedding = CASE WHEN pre_spec.title IS DISTINCT FROM EXCLUDED.title
                     THEN NULL ELSE pre_spec.embedding END
"""


def upsert_bid(cur, row: dict, raw: dict):
    cur.execute(BID_UPSERT, {**row, "attachments": Jsonb(row["attachments"]), "raw": Jsonb(raw)})


def upsert_prespec(cur, row: dict, raw: dict):
    cur.execute(PRESPEC_UPSERT, {**row, "attachments": Jsonb(row["attachments"]), "raw": Jsonb(raw)})


def log(conn, source, ws, we, fetched, ok, msg=""):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO collect_log (source, win_start, win_end, fetched, ok, message) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (source, ws, we, fetched, ok, msg[:2000]),
        )
    conn.commit()
