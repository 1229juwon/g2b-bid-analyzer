"""LLM 적합도 분석: bid_analysis 의 pending 공고를 Qwen으로 분석합니다.

  python -m collector.analyze                 # pending 분석 (기본 최대 50건)
  python -m collector.analyze --limit 5       # 5건만
  python -m collector.analyze --bid R26BK01891465   # 특정 공고 (필터와 무관하게) 분석·출력
"""
import argparse
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import requests
from psycopg.types.json import Jsonb

from . import config, db
from . import profile as prof

log = logging.getLogger("analyze")

SCHEMA = {
    "type": "object",
    "properties": {
        "fit_score": {"type": "integer", "minimum": 0, "maximum": 100},
        "recommendation": {"type": "string", "enum": ["참여", "검토", "제외"]},
        "summary": {"type": "string"},
        "key_tasks": {"type": "array", "items": {"type": "string"}},
        "required_tech": {"type": "array", "items": {"type": "string"}},
        "fit_reasons": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
        "eligibility_check": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item": {"type": "string"},
                    "status": {"type": "string", "enum": ["충족", "미충족", "확인필요"]},
                    "note": {"type": "string"},
                },
                "required": ["item", "status", "note"],
            },
        },
        "evaluation": {"type": "string"},
        "next_actions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["fit_score", "recommendation", "summary", "key_tasks", "required_tech",
                 "fit_reasons", "risks", "eligibility_check", "evaluation", "next_actions"],
}

SYSTEM = """당신은 공공 SI 사업 입찰 전략 컨설턴트입니다.
회사 프로필과 나라장터 입찰공고 정보를 보고, 이 회사가 참여할 만한 사업인지 판단합니다.

판단 기준:
- fit_score: 0~100. 회사의 주력 분야·기술·실적과 사업 내용이 얼마나 맞는지, 참가자격을 충족하는지, 사업 규모가 적정한지 종합.
  80 이상=적극 참여, 60~79=검토, 60 미만=제외 권장.
- recommendation: 참여 / 검토 / 제외
- 공고 정보에 없는 내용은 추측하지 말고 eligibility_check 에서 '확인필요'로 표시.
- 첨부 제안요청서는 아직 읽지 않았으므로, 과업 범위는 공고명·분류·기관을 근거로 추정했다고 밝힐 것.
- evaluation: 기술/가격 평가 비율과 낙찰방법으로 본 경쟁 양상 한두 문장.
- next_actions: 영업/PM이 바로 할 일 (예: 제안요청서 확인 항목, 설명회 참석, 공동수급 검토).
- 회사 프로필의 '판단 원칙'이 있으면 공고명·고객 유형 같은 표면 단서보다 우선 적용하되,
  제외 원칙은 사업의 핵심 과업이 그 원칙에 '명확히' 해당할 때만 적용하고, 애매하면 적용하지 말 것.

공공입찰 용어 해석 (오해 금지):
- 금액은 '억 원'으로 표기된 값을 그대로 쓸 것. 예: 4.02억 원은 40억이 아님.
- '공동수급 불허'는 단독으로 입찰해야 한다는 뜻이며, 단독 수행 능력이 있는 회사에는 감점 요인이 아님.
- '협상에 의한 계약', 기술능력평가 80~90%는 공공 SW·유지보수 사업의 일반적인 방식이며 그 자체로 감점 요인이 아님.
- 회사 프로필에 적정 규모 범위가 있으면 그 범위 안의 금액은 규모로 감점하지 말 것.
- summary는 2~3문장, 각 목록 항목은 한 문장으로 간결하게. 모든 문장은 한국어."""

FIELDS = [
    ("bidNtceNo", "공고번호"), ("bidNtceOrd", "차수"), ("bidNtceNm", "공고명"),
    ("ntceKindNm", "공고종류"), ("ntceInsttNm", "공고기관"), ("dminsttNm", "수요기관"),
    ("srvceDivNm", "용역구분"), ("infoBizYn", "정보화사업여부"),
    ("pubPrcrmntLrgclsfcNm", "공공조달 대분류"), ("pubPrcrmntMidclsfcNm", "공공조달 중분류"),
    ("pubPrcrmntClsfcNm", "공공조달 분류"),
    ("presmptPrce", "추정가격"), ("asignBdgtAmt", "배정예산"), ("VAT", "부가세"),
    ("bidNtceDt", "공고일시"), ("bidQlfctRgstDt", "입찰참가자격등록마감"),
    ("bidBeginDt", "입찰개시"), ("bidClseDt", "입찰마감"), ("opengDt", "개찰일시"),
    ("dcmtgOprtnDt", "설명회일시"), ("dcmtgOprtnPlce", "설명회장소"),
    ("bidMethdNm", "입찰방식"), ("cntrctCnclsMthdNm", "계약방법"),
    ("sucsfbidMthdNm", "낙찰방법"), ("techAbltEvlRt", "기술능력평가비율"),
    ("bidPrceEvlRt", "입찰가격평가비율"), ("sucsfbidLwltRate", "낙찰하한율"),
    ("indstrytyLmtYn", "업종제한여부"), ("bidPrtcptLmtYn", "입찰참가제한여부"),
    ("rgnLmtBidLocplcJdgmBssNm", "지역제한 판단기준"),
    ("cmmnSpldmdMethdNm", "공동수급방식"), ("cmmnSpldmdCorpRgnLmtYn", "공동수급업체 지역제한"),
    ("jntcontrctDutyRgnNm1", "공동도급의무지역1"), ("rgnDutyJntcontrctRt", "지역의무공동도급비율"),
    ("pqEvalYn", "PQ심사"), ("tpEvalYn", "TP심사"), ("arsltCmptYn", "실적경쟁"),
    ("dsgntCmptYn", "지명경쟁"), ("reNtceYn", "재공고여부"), ("chgNtceRsn", "변경공고사유"),
    ("bfSpecRgstNo", "사전규격번호"), ("purchsObjPrdctList", "구매대상물품"),
]


MONEY_FIELDS = {"presmptPrce", "asignBdgtAmt", "VAT"}


def won_text(v) -> str:
    """401818182 → '4.02억 원 (401,818,182원)'. LLM이 자릿수를 잘못 읽지 않도록."""
    try:
        n = float(str(v).replace(",", ""))
    except ValueError:
        return str(v)
    if n >= 1e8:
        return f"{n / 1e8:,.2f}억 원 ({n:,.0f}원)"
    if n >= 1e4:
        return f"{n / 1e4:,.0f}만 원 ({n:,.0f}원)"
    return f"{n:,.0f}원"


def bid_text(raw: dict) -> str:
    lines = []
    for k, label in FIELDS:
        v = raw.get(k)
        if v not in (None, ""):
            lines.append(f"{label}: {won_text(v) if k in MONEY_FIELDS else v}")
    files = [raw.get(f"ntceSpecFileNm{i}") for i in range(1, 11) if raw.get(f"ntceSpecFileNm{i}")]
    if files:
        lines.append("첨부파일명: " + ", ".join(files))
    return "\n".join(lines)


def _parse_json(text: str) -> dict:
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            raise ValueError(f"JSON 없음: {(text or '')[:200]}")
        return json.loads(m.group(0))


def _schema_hint(schema: dict) -> str:
    keys = ", ".join(schema["properties"].keys())
    return f"\n\n반드시 JSON 객체 하나만 출력하세요. 다른 글은 쓰지 마세요. 키: {keys}"


def chat_json(messages: list, schema: dict, name: str, max_tokens: int, timeout: int) -> dict:
    """JSON 응답 요청. 구조화 출력(guided)이 실패하면 일반 요청으로 한 번 더 시도."""
    base = {
        "model": config.LLM_MODEL,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": config.LLM_THINKING},
    }
    if config.LLM_PRIORITY:
        base["priority"] = config.LLM_PRIORITY
    attempts = []
    if config.LLM_GUIDED:
        attempts.append(("guided", {**base, "messages": messages,
                                    "response_format": {"type": "json_schema",
                                                        "json_schema": {"name": name, "schema": schema}}}))
    plain_msgs = messages[:-1] + [{**messages[-1], "content": messages[-1]["content"] + _schema_hint(schema)}]
    attempts.append(("plain", {**base, "messages": plain_msgs}))

    last = None
    for mode, payload in attempts:
        try:
            r = requests.post(config.LLM_URL, json=payload, timeout=timeout)
            if r.status_code != 200:
                raise RuntimeError(f"LLM HTTP {r.status_code}: {r.text[:300]}")
            choice = r.json()["choices"][0]
            content = choice["message"].get("content") or ""
            if choice.get("finish_reason") == "length":
                raise RuntimeError(f"출력 한도({max_tokens} 토큰) 초과로 응답이 잘림")
            if content.count("!") > 50 and len(content.replace("!", "").strip()) < 20:
                raise RuntimeError("모델 출력 이상('!!!' 반복): 입력이 너무 길 수 있음. RFP_MAX_CHARS를 줄이세요")
            res = _parse_json(content)
            res["fit_score"] = max(0, min(100, int(res.get("fit_score", 0))))
            return res
        except Exception as e:
            last = e
            log.warning("LLM %s 요청 실패: %s", mode, str(e)[:200])
    raise RuntimeError(str(last))


def call_llm(company: str, raw: dict) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"[회사 프로필]\n{company}\n\n[입찰공고]\n{bid_text(raw)}\n\n위 공고를 분석해 JSON으로 답하세요."},
    ]
    return chat_json(messages, SCHEMA, "bid_analysis",
                     8192 if config.LLM_THINKING else 4096, 600)


def _work(company, row):
    no, ord_, raw = row
    try:
        return no, ord_, call_llm(company, raw), None
    except Exception as e:
        return no, ord_, None, str(e)


def run(limit: int = None) -> dict:
    p = prof.load()
    limit = limit or int(p["filters"].get("max_analyze_per_run", 50))
    company = prof.company_text(p)

    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT a.bid_ntce_no, a.bid_ntce_ord, b.raw
            FROM bid_analysis a JOIN bid_notice b USING (bid_ntce_no, bid_ntce_ord)
            WHERE a.status = 'pending' AND (b.clse_dt IS NULL OR b.clse_dt > now())
            ORDER BY a.keyword_hit DESC, a.rerank_score DESC NULLS LAST, a.sim_score DESC
            LIMIT %s""", (limit,))
        rows = cur.fetchall()
    if not rows:
        return {"analyzed": 0, "errors": 0}

    done = err = 0
    with ThreadPoolExecutor(max_workers=config.LLM_CONCURRENCY) as ex:
        results = list(ex.map(lambda r: _work(company, r), rows))

    with db.connect() as conn, conn.cursor() as cur:
        for no, ord_, res, e in results:
            if res:
                cur.execute("""
                    UPDATE bid_analysis SET status='done', fit_score=%s, recommendation=%s, result=%s,
                        model=%s, profile_hash=%s, analyzed_at=now(), error=NULL
                    WHERE bid_ntce_no=%s AND bid_ntce_ord=%s""",
                    (res["fit_score"], res.get("recommendation"), Jsonb(res), config.LLM_MODEL,
                     p["_hash"], no, ord_))
                done += 1
            else:
                cur.execute("UPDATE bid_analysis SET status='error', error=%s WHERE bid_ntce_no=%s AND bid_ntce_ord=%s",
                            (e[:2000], no, ord_))
                err += 1
                log.error("%s-%s 분석 실패: %s", no, ord_, e[:200])
        conn.commit()
    log.info("분석 완료 %d건, 실패 %d건", done, err)
    return {"analyzed": done, "errors": err}


def analyze_one(bid_no: str):
    p = prof.load()
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT raw FROM bid_notice WHERE bid_ntce_no=%s ORDER BY bid_ntce_ord DESC LIMIT 1", (bid_no,))
        row = cur.fetchone()
    if not row:
        print("DB에 없는 공고번호입니다.")
        return
    res = call_llm(prof.company_text(p), row[0])
    print(json.dumps(res, ensure_ascii=False, indent=2))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--bid", help="특정 공고번호만 분석해서 출력 (DB 저장 안 함)")
    a = ap.parse_args()
    if a.bid:
        analyze_one(a.bid)
    else:
        print(run(a.limit))


if __name__ == "__main__":
    main()
