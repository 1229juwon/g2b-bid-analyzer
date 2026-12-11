"""API 응답 item을 DB 컬럼 형태로 바꿉니다.

응답 원문은 raw(jsonb)에 그대로 저장하므로, 필드명이 조금 달라도 데이터는 잃지 않습니다.
"""
from datetime import datetime

_DT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y%m%d%H%M%S",
    "%Y%m%d%H%M",
    "%Y-%m-%d",
    "%Y%m%d",
)


def parse_dt(v):
    if not v:
        return None
    s = str(v).strip()
    for f in _DT_FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def to_num(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _first(it, *keys):
    for k in keys:
        if it.get(k):
            return it[k]
    return None


def _attachments(it, url_prefix, name_prefix, n):
    out = []
    for i in range(1, n + 1):
        url = it.get(f"{url_prefix}{i}")
        if url:
            out.append({"name": it.get(f"{name_prefix}{i}") or f"file{i}", "url": url})
    return out


def norm_bid(it: dict) -> dict:
    return {
        "bid_ntce_no": it.get("bidNtceNo"),
        "bid_ntce_ord": str(it.get("bidNtceOrd") or "000"),
        "title": it.get("bidNtceNm"),
        "ntce_instt": it.get("ntceInsttNm"),
        "dmnd_instt": it.get("dminsttNm"),
        "ntce_dt": parse_dt(_first(it, "bidNtceDt", "rgstDt")),
        "clse_dt": parse_dt(it.get("bidClseDt")),
        "openg_dt": parse_dt(it.get("opengDt")),
        "presmpt_prce": to_num(it.get("presmptPrce")),
        "asign_bdgt": to_num(it.get("asignBdgtAmt")),
        "cntrct_mthd": it.get("cntrctCnclsMthdNm"),
        "detail_url": _first(it, "bidNtceDtlUrl", "bidNtceUrl"),
        "attachments": _attachments(it, "ntceSpecDocUrl", "ntceSpecFileNm", 10),
    }


def norm_prespec(it: dict) -> dict:
    return {
        "bf_spec_rgst_no": it.get("bfSpecRgstNo"),
        "title": _first(it, "prdctClsfcNoNm", "bfSpecNm"),
        "order_instt": it.get("orderInsttNm"),
        "dmnd_instt": it.get("rlDminsttNm"),
        "rcpt_dt": parse_dt(_first(it, "rcptDt", "rgstDt")),
        "opnin_clse_dt": parse_dt(it.get("opninRgstClseDt")),
        "asign_bdgt": to_num(it.get("asignBdgtAmt")),
        "bid_ntce_nos": it.get("bidNtceNoList"),
        "attachments": _attachments(it, "specDocFileUrl", "specDocFileNm", 5),
    }
