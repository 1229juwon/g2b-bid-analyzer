"""평가 세트: 정답을 아는 공고로 분석 품질을 숫자로 측정합니다.

1) 후보 뽑기 (규칙 파일 기준)
   python -m collector.evalset build                 # → /app/eval/candidates.csv
   python -m collector.evalset build --days 90

2) candidates.csv 검토 → use 열(Y/N)과 label 수정 → eval_set.csv 로 저장

3) 평가 실행 (DB에 저장하지 않음)
   python -m collector.evalset run                   # eval_set.csv 전체
   python -m collector.evalset run --limit 5         # 빠른 확인

규칙 파일: /app/eval/eval_rules.yaml (예시: eval/eval_rules.example.yaml)
정답 판정: label=참여 → fit_score ≥ 기준(기본 60)이면 정답, label=제외 → 기준 미만이면 정답
"""
import argparse
import csv
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

from . import analyze, config, db
from . import profile as prof

log = logging.getLogger("evalset")

EVAL_DIR = Path(os.getenv("EVAL_DIR_IN_CONTAINER", "/app/eval"))
FIELDS = ["use", "label", "bid_ntce_no", "bid_ntce_ord", "title", "dmnd_instt", "presmpt_prce",
          "rule_id", "reason"]


# ---------------------------------------------------------------- build
def _pool(days: int):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT bid_ntce_no, bid_ntce_ord, title, COALESCE(dmnd_instt, ntce_instt), presmpt_prce
            FROM bid_notice
            WHERE raw->>'infoBizYn' = 'Y' AND title IS NOT NULL
              AND ntce_dt > now() - make_interval(days => %s)
            ORDER BY ntce_dt DESC""", (days,))
        return cur.fetchall()


def _match(rule, row):
    _, _, title, _, price = row
    if not re.search(rule["title"], title or "", re.I):
        return False
    if rule.get("not_title") and re.search(rule["not_title"], title or "", re.I):
        return False
    p = float(price) if price is not None else None
    if rule.get("min_price") and (p is None or p < rule["min_price"]):
        return False
    if rule.get("max_price") and p is not None and p > rule["max_price"]:
        return False
    return True


def _existing(path: Path):
    if not path or not path.exists():
        return set()
    with path.open(encoding="utf-8-sig") as f:
        return {(r["bid_ntce_no"], r["bid_ntce_ord"]) for r in csv.DictReader(f)}


def build(days: int, rules_path: Path, out: Path, spare: int, group: str = None, exclude_set: Path = None):
    rules = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    pool = _pool(days)
    log.info("후보 풀: 최근 %d일 정보화사업 공고 %d건", days, len(pool))

    used, rows, summary = _existing(exclude_set), [], []
    if used:
        log.info("이미 확정된 %d건 제외", len(used))
    for label, grp in (("참여", "positive"), ("제외", "negative")):
        if group and grp != group:
            continue
        for rule in rules.get(grp) or []:
            take = int(rule.get("take", 2))
            picked, insts = [], set()
            for r in pool:
                key = (r[0], r[1])
                if key in used or not _match(rule, r):
                    continue
                if r[3] in insts:          # 같은 기관은 규칙당 1건만 (다양성)
                    continue
                picked.append(r)
                insts.add(r[3])
                used.add(key)
                if len(picked) >= take + spare:
                    break
            for i, (no, o, title, inst, price) in enumerate(picked):
                rows.append({"use": "Y" if i < take else "N", "label": label, "bid_ntce_no": no,
                             "bid_ntce_ord": o, "title": title, "dmnd_instt": inst,
                             "presmpt_prce": int(price) if price is not None else "",
                             "rule_id": rule["id"], "reason": rule.get("reason", "")})
            summary.append((rule["id"], take, len(picked)))

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'규칙':<16} {'필요':>4} {'찾음':>4}")
    for rid, take, got in summary:
        flag = "" if got >= take else "  ← 부족 (--days 늘리거나 규칙 완화)"
        print(f"{rid:<16} {take:>4} {got:>4}{flag}")
    n_use = sum(1 for r in rows if r["use"] == "Y")
    print(f"\n선정 {n_use}건 (use=Y) + 예비 {len(rows) - n_use}건 (use=N) → {out}")


# ---------------------------------------------------------------- run
def _load_set(path: Path):
    with path.open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("use") or "Y").strip().upper() == "Y"]
    return rows


def _raw(no, o):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT raw FROM bid_notice WHERE bid_ntce_no=%s AND bid_ntce_ord=%s", (no, o))
        r = cur.fetchone()
        return r[0] if r else None


def run(set_path: Path, threshold: int, limit: int = None):
    rows = _load_set(set_path)[:limit] if limit else _load_set(set_path)
    p = prof.load()
    company = prof.company_text(p)
    log.info("평가 %d건 · 모델 %s · 프로필 %s · 기준 %d점", len(rows), config.LLM_MODEL, p["_hash"], threshold)

    def work(r):
        raw = _raw(r["bid_ntce_no"], r["bid_ntce_ord"])
        if not raw:
            return r, None, "DB에 없음"
        t = time.time()
        try:
            res = analyze.call_llm(company, raw)
            return r, res, round(time.time() - t, 1)
        except Exception as e:
            return r, None, f"오류: {e}"[:200]

    with ThreadPoolExecutor(max_workers=config.LLM_CONCURRENCY) as ex:
        results = list(ex.map(work, rows))

    out_rows, tp = [], {"tp": 0, "tn": 0, "fp": 0, "fn": 0, "err": 0}
    for r, res, info in results:
        if res is None:
            tp["err"] += 1
            out_rows.append({**r, "fit_score": "", "recommendation": "", "correct": "", "note": info})
            continue
        pos_true = r["label"] == "참여"
        pos_pred = res["fit_score"] >= threshold
        key = {(True, True): "tp", (False, False): "tn", (False, True): "fp", (True, False): "fn"}[(pos_true, pos_pred)]
        tp[key] += 1
        out_rows.append({**r, "fit_score": res["fit_score"], "recommendation": res.get("recommendation"),
                         "correct": "O" if key in ("tp", "tn") else "X",
                         "note": (res.get("summary") or "")[:150]})

    n = tp["tp"] + tp["tn"] + tp["fp"] + tp["fn"]
    acc = (tp["tp"] + tp["tn"]) / n if n else 0
    prec = tp["tp"] / (tp["tp"] + tp["fp"]) if tp["tp"] + tp["fp"] else 0
    rec = tp["tp"] / (tp["tp"] + tp["fn"]) if tp["tp"] + tp["fn"] else 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    res_dir = set_path.parent / "results"
    res_dir.mkdir(exist_ok=True)
    out = res_dir / f"{stamp}_{config.LLM_MODEL}_{p['_hash']}.csv"
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    hist = set_path.parent / "history.csv"
    new = not hist.exists()
    with hist.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["run_at", "model", "profile_hash", "threshold", "n", "accuracy", "precision", "recall",
                        "tp", "tn", "fp", "fn", "errors", "result_file"])
        w.writerow([stamp, config.LLM_MODEL, p["_hash"], threshold, n, f"{acc:.3f}", f"{prec:.3f}", f"{rec:.3f}",
                    tp["tp"], tp["tn"], tp["fp"], tp["fn"], tp["err"], out.name])

    print(f"\n정확도 {acc:.1%}  ({tp['tp'] + tp['tn']}/{n})   참여 정밀도 {prec:.1%}   참여 재현율 {rec:.1%}   오류 {tp['err']}")
    print(f"  참여를 참여로 {tp['tp']} · 제외를 제외로 {tp['tn']} · 제외를 참여로(오탐) {tp['fp']} · 참여를 제외로(누락) {tp['fn']}")
    misses = [x for x in out_rows if x["correct"] == "X"]
    if misses:
        print("\n틀린 공고:")
        for x in misses:
            print(f"  [정답 {x['label']} / {x['fit_score']}점 {x['recommendation']}] {x['title']} ({x['rule_id']})")
    print(f"\n결과: {out}\n이력: {hist}")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--days", type=int, default=60)
    b.add_argument("--rules", default=str(EVAL_DIR / "eval_rules.yaml"))
    b.add_argument("--out", default=str(EVAL_DIR / "candidates.csv"))
    b.add_argument("--spare", type=int, default=1, help="규칙별 예비 후보 수")
    b.add_argument("--group", choices=["positive", "negative"], help="한쪽 규칙만 실행")
    b.add_argument("--exclude-set", help="이미 확정한 eval_set.csv (여기 있는 공고는 후보에서 제외)")
    r = sub.add_parser("run")
    r.add_argument("--set", default=str(EVAL_DIR / "eval_set.csv"))
    r.add_argument("--threshold", type=int, default=60)
    r.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.days, Path(a.rules), Path(a.out), a.spare, a.group,
              Path(a.exclude_set) if a.exclude_set else None)
    else:
        run(Path(a.set), a.threshold, a.limit)


if __name__ == "__main__":
    main()
