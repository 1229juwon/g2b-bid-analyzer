"""조달청 공공데이터 OpenAPI 클라이언트.

- type=json 으로 호출하고, 오류가 XML로 와도 메시지를 그대로 보여 줍니다.
- 조회기간 제한(최대 7일)에 걸리지 않도록 호출 구간을 잘게 나눕니다.
"""
import time
from datetime import datetime, timedelta

import requests

from . import config

_session = requests.Session()
_session.headers["User-Agent"] = "g2b-collector/1.0"


class G2BError(Exception):
    pass


def fmt(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M")


def windows(start: datetime, end: datetime, hours: int = 24):
    """start~end 구간을 hours 단위로 나눠서 돌려줍니다 (7일 제한 대응)."""
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(hours=hours), end)
        yield cur, nxt
        cur = nxt


def _parse_body(text: str, status: int):
    t = text.strip()
    if status != 200 or t.startswith("<"):
        raise G2BError(f"HTTP {status}: {t[:400]}")
    try:
        import json
        data = json.loads(t)
    except ValueError:
        raise G2BError(f"JSON 아님: {t[:400]}")

    resp = data.get("response")
    if resp is None:
        # 일부 오류는 다른 루트 키로 옵니다
        raise G2BError(f"예상과 다른 응답: {t[:400]}")

    header = resp.get("header") or {}
    code = str(header.get("resultCode", "00"))
    if code not in ("00", "0"):
        raise G2BError(f"resultCode={code} {header.get('resultMsg')}")

    body = resp.get("body") or {}
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    if isinstance(items, dict):
        items = [items]
    total = int(body.get("totalCount") or 0)
    return items, total


def fetch_page(base: str, op: str, params: dict, page: int, rows: int, key: str = None):
    q = {
        "serviceKey": key or config.SERVICE_KEY,
        "type": "json",
        "pageNo": page,
        "numOfRows": rows,
        **params,
    }
    last_err = None
    for attempt in range(4):
        try:
            r = _session.get(f"{base}/{op}", params=q, timeout=40)
            return _parse_body(r.text, r.status_code)
        except (requests.RequestException, G2BError) as e:
            last_err = e
            msg = str(e)
            # 인증/권한 오류는 재시도해도 소용없음
            if "SERVICE_KEY" in msg or "PERMISSION" in msg or "NO_OPENAPI" in msg:
                break
            time.sleep(2 ** attempt)
    raise G2BError(f"{op} page={page} 실패: {last_err}")


def fetch_all(base: str, op: str, params: dict, rows: int = None, key: str = None):
    """모든 페이지를 돌며 item을 하나씩 돌려줍니다."""
    rows = rows or config.ROWS_PER_PAGE
    page = 1
    while True:
        items, total = fetch_page(base, op, params, page, rows, key)
        yield from items
        if not items or page * rows >= total:
            break
        page += 1
        time.sleep(config.REQUEST_SLEEP_SEC)
