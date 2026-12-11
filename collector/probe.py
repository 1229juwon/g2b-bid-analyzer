"""API 연결 점검.

인증키가 맞는지, 호출 주소/오퍼레이션 이름이 맞는지, 응답 필드가 무엇인지 확인합니다.
조달청이 주소를 바꾸는 경우가 있어서 후보 몇 개를 차례로 시도합니다.

  python -m collector.probe
"""
from datetime import datetime, timedelta

from . import config
from .g2b_client import G2BError, fetch_page, fmt

BID_CANDIDATES = [
    (config.BID_BASE, config.BID_OP),
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService02", "getBidPblancListInfoServc02"),
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService02", "getBidPblancListInfoServc"),
    ("https://apis.data.go.kr/1230000/BidPublicInfoService05", "getBidPblancListInfoServc"),
]
PRESPEC_CANDIDATES = [
    (config.PRESPEC_BASE, config.PRESPEC_OP),
    ("https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService", "getPublicPrcureThngInfoServc"),
    ("https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService", "getPublicPrcureThngInfoServc02"),
    ("https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService02", "getPublicPrcureThngInfoServc02"),
    ("https://apis.data.go.kr/1230000/HrcspSsstndrdInfoService", "getPublicPrcureThngInfoServc"),
]


def probe(label, candidates, env_base, env_op, key=None):
    end = datetime.now()
    start = end - timedelta(hours=24)
    params = {"inqryDiv": "1", "inqryBgnDt": fmt(start), "inqryEndDt": fmt(end)}
    seen = set()
    print(f"\n===== {label} =====")
    for base, op in candidates:
        if (base, op) in seen:
            continue
        seen.add((base, op))
        print(f"- {base}/{op}")
        try:
            items, total = fetch_page(base, op, params, 1, 3, key)
        except G2BError as e:
            print(f"  실패: {str(e)[:300]}")
            continue
        print(f"  성공: 최근 24시간 {total}건")
        if items:
            it = items[0]
            print("  응답 필드:", ", ".join(sorted(it.keys())))
            for k in ("bidNtceNo", "bidNtceNm", "bfSpecRgstNo", "prdctClsfcNoNm", "dminsttNm", "rlDminsttNm"):
                if k in it:
                    print(f"    {k} = {it[k]}")
        print(f"\n  .env에 넣을 값:\n  {env_base}={base}\n  {env_op}={op}")
        return True
    print("  모든 후보 실패. 공공데이터포털 '활용신청 상세'의 요청주소를 확인하세요.")
    return False


def main():
    if not (config.BID_SERVICE_KEY or config.PRESPEC_SERVICE_KEY):
        print("인증키가 비어 있습니다. .env의 G2B_SERVICE_KEY 또는 서비스별 키를 확인하세요.")
        return
    probe("입찰공고정보서비스(용역)", BID_CANDIDATES, "G2B_BID_BASE", "G2B_BID_OP", config.BID_SERVICE_KEY)
    probe("사전규격정보서비스(용역)", PRESPEC_CANDIDATES, "G2B_PRESPEC_BASE", "G2B_PRESPEC_OP",
          config.PRESPEC_SERVICE_KEY)


if __name__ == "__main__":
    main()
