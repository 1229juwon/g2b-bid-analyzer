"""분석 결과 보기.

  python -m collector.report                    # 마감 전, 점수 60 이상
  python -m collector.report --min-score 0      # 전부
  python -m collector.report --md /app/out/report.md   # 마크다운 파일로 저장
"""
import argparse
from datetime import datetime

from . import db

SQL = """
SELECT COALESCE(a.rfp_fit_score, a.fit_score) AS score,
       COALESCE(a.rfp_result->>'recommendation', a.recommendation),
       COALESCE(a.rfp_result, a.result), a.rfp_status,
       b.bid_ntce_no, b.bid_ntce_ord, b.title, b.dmnd_instt, b.presmpt_prce, b.clse_dt, b.detail_url
FROM bid_analysis a JOIN bid_notice b USING (bid_ntce_no, bid_ntce_ord)
WHERE a.status IN ('done','manual') AND COALESCE(a.rfp_fit_score, a.fit_score) >= %s {open}
ORDER BY score DESC, b.clse_dt
LIMIT %s
"""


def won(v):
    return f"{float(v)/1e8:,.2f}억" if v else "-"


def fetch(min_score, include_closed, limit):
    open_cond = "" if include_closed else "AND (b.clse_dt IS NULL OR b.clse_dt > now())"
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(SQL.format(open=open_cond), (min_score, limit))
        return cur.fetchall()


def to_md(rows) -> str:
    out = [f"# 나라장터 적합 공고 ({datetime.now():%Y-%m-%d %H:%M})", ""]
    out.append("| 점수 | 권고 | 근거 | 마감 | 추정가격 | 공고명 | 수요기관 |")
    out.append("|---:|---|---|---|---:|---|---|")
    for s, rec, res, rfp, no, o, title, dmnd, prce, clse, url in rows:
        basis = "제안요청서" if rfp == "done" else "공고정보"
        clse_s = f"{clse:%m-%d %H:%M}" if clse else "-"
        out.append(f"| {s} | {rec} | {basis} | {clse_s} | {won(prce)} | [{title}]({url}) | {dmnd} |")
    for s, rec, res, rfp, no, o, title, dmnd, prce, clse, url in rows:
        out += ["", f"## [{s}점 · {rec}{' · 제안요청서 분석' if rfp == 'done' else ''}] {title}",
                f"- 공고번호: {no}-{o} · 수요기관: {dmnd} · 추정가격: {won(prce)} · 마감: {clse or '-'}",
                f"- 링크: {url}", "", f"**요약** {res.get('summary', '')}", ""]
        if res.get("project_period") or res.get("budget_info"):
            out += [f"- 사업기간: {res.get('project_period', '-')} · 예산: {res.get('budget_info', '-')}", ""]
        for label, key in [("적합 근거", "fit_reasons"), ("과업 범위", "scope"), ("주요 과업(추정)", "key_tasks"),
                           ("요구 기술", "required_tech"), ("투입 인력", "staffing"), ("산출물", "deliverables"),
                           ("평가 기준", "evaluation_criteria"), ("리스크", "risks"),
                           ("발주처 질의사항", "questions_for_client"), ("다음 할 일", "next_actions")]:
            items = res.get(key) or []
            if items:
                out.append(f"**{label}**")
                out += [f"- {x}" for x in items]
                out.append("")
        el = res.get("eligibility_check") or []
        if el:
            out.append("**참가자격 점검**")
            out += [f"- [{e.get('status')}] {e.get('item')}: {e.get('note')}" for e in el]
            out.append("")
        if res.get("evaluation"):
            out.append(f"**평가/경쟁** {res['evaluation']}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-score", type=int, default=60)
    ap.add_argument("--all", action="store_true", help="마감된 공고 포함")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--md", help="마크다운 저장 경로")
    a = ap.parse_args()
    rows = fetch(a.min_score, a.all, a.limit)

    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(to_md(rows))
        print(f"{len(rows)}건 저장: {a.md}")
        return
    for s, rec, res, rfp, no, o, title, dmnd, prce, clse, url in rows:
        clse_s = clse.strftime("%m-%d %H:%M") if clse else "-"
        mark = "RFP" if rfp == "done" else "   "
        print(f"[{s:3d} {rec}] {mark} {clse_s} 마감 {won(prce):>9}  {title} ({dmnd})  {no}-{o}")
        print(f"      {res.get('summary', '')[:120]}")
    print(f"\n총 {len(rows)}건")


if __name__ == "__main__":
    main()
