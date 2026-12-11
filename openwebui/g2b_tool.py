"""
title: 나라장터 공고 분석
author: 1229juwon
version: 1.0.0
description: 나라장터 용역 공고 추천·검색·상세·제안요청서 분석 (g2b-api 연동)
requirements: requests
"""

import asyncio
from datetime import datetime

import requests
from pydantic import BaseModel, Field


def _won(v):
    try:
        return f"{float(v) / 1e8:,.2f}억" if v else "-"
    except (TypeError, ValueError):
        return "-"


def _dt(v):
    if not v:
        return "-"
    try:
        return datetime.fromisoformat(str(v)).strftime("%m-%d %H:%M")
    except ValueError:
        return str(v)


def _list(title, items):
    items = [x for x in (items or []) if x]
    if not items:
        return ""
    return f"\n**{title}**\n" + "\n".join(f"- {x}" for x in items) + "\n"


class Tools:
    class Valves(BaseModel):
        api_url: str = Field(default="http://172.17.0.1:18020", description="g2b-api 주소")
        api_token: str = Field(default="", description="g2b-api API_TOKEN (.env와 동일)")
        timeout: int = Field(default=600, description="분석 요청 최대 대기(초)")

    def __init__(self):
        self.valves = self.Valves()

    # ------------------------------------------------------------ 내부
    def _req(self, method, path, **params):
        h = {"Authorization": f"Bearer {self.valves.api_token}"} if self.valves.api_token else {}
        r = requests.request(method, self.valves.api_url.rstrip("/") + path, params=params, headers=h,
                             timeout=self.valves.timeout)
        if r.status_code == 404:
            raise LookupError(r.json().get("detail", "없음"))
        r.raise_for_status()
        return r.json()

    @staticmethod
    async def _status(emitter, text, done=False):
        if emitter:
            await emitter({"type": "status", "data": {"description": text, "done": done}})

    # ------------------------------------------------------------ 도구
    def recommend_bids(self, min_score: int = 60, limit: int = 15, days: int = 0) -> str:
        """
        우리 회사에 적합하다고 분석된 나라장터 공고(마감 전)를 적합도 점수순으로 보여준다.
        "추천 공고", "참여할 만한 공고", "이번 주 공고" 같은 요청에 사용한다.
        :param min_score: 최소 적합도 점수 (0~100, 기본 60)
        :param limit: 최대 건수 (기본 15)
        :param days: 최근 N일 내 게시된 공고만 (0이면 전체)
        :return: 추천 공고 목록 (마크다운)
        """
        try:
            params = {"min_score": min_score, "limit": limit}
            if days:
                params["days"] = days
            rows = self._req("GET", "/recommend", **params)
        except Exception as e:
            return f"API 호출 실패: {e}"
        if not rows:
            return f"조건(점수 {min_score} 이상)에 맞는 마감 전 추천 공고가 없습니다."
        out = ["| 점수 | 권고 | 근거 | 마감 | 추정가격 | 공고명 | 수요기관 | 공고번호 |",
               "|---:|---|---|---|---:|---|---|---|"]
        for r in rows:
            out.append(f"| {r['score']} | {r['recommendation']} | {r['basis']} | {_dt(r['clse_dt'])} | "
                       f"{_won(r['presmpt_prce'])} | [{r['title']}]({r['detail_url']}) | {r['dmnd_instt']} | "
                       f"{r['bid_ntce_no']} |")
        out.append("\n요약:")
        for r in rows:
            out.append(f"- **{r['bid_ntce_no']}** {r['title']}: {(r.get('summary') or '')[:200]}")
        return "\n".join(out)

    def search_bids(self, query: str, limit: int = 10, include_closed: bool = False) -> str:
        """
        나라장터 공고를 의미 기반으로 검색한다. 키워드가 정확히 일치하지 않아도 뜻이 비슷한 공고를 찾는다.
        "빅데이터 관련 공고 찾아줘", "OO시 홈페이지 사업 있어?" 같은 요청에 사용한다.
        :param query: 찾을 사업 내용 (예: "공공기관 홈페이지 고도화", "AI 챗봇 구축")
        :param limit: 최대 건수 (기본 10)
        :param include_closed: 마감된 공고도 포함할지 (기본 False)
        :return: 검색 결과 (마크다운)
        """
        try:
            rows = self._req("GET", "/search", q=query, limit=limit, include_closed=include_closed)
        except Exception as e:
            return f"API 호출 실패: {e}"
        if not rows:
            return "검색 결과가 없습니다."
        out = ["| 유사도 | 분석점수 | 마감 | 추정가격 | 공고명 | 수요기관 | 공고번호 |",
               "|---:|---:|---|---:|---|---|---|"]
        for r in rows:
            score = r["score"] if r["score"] is not None else "미분석"
            out.append(f"| {r['similarity']} | {score} | {_dt(r['clse_dt'])} | {_won(r['presmpt_prce'])} | "
                       f"[{r['title']}]({r['detail_url']}) | {r['dmnd_instt']} | {r['bid_ntce_no']} |")
        return "\n".join(out)

    def get_bid_detail(self, bid_no: str) -> str:
        """
        공고번호로 공고 상세 정보와 저장된 분석 결과(적합도, 과업 범위, 리스크, 참가자격 등)를 보여준다.
        분석 결과가 없으면 analyze_bid 를 사용하라고 안내한다.
        :param bid_no: 입찰공고번호 (예: R26BK01891465)
        :return: 공고 상세와 분석 결과 (마크다운)
        """
        try:
            d = self._req("GET", f"/bids/{bid_no.strip()}")
        except LookupError as e:
            return str(e)
        except Exception as e:
            return f"API 호출 실패: {e}"
        return self._format_detail(d)

    async def analyze_bid(self, bid_no: str, deep: bool = True, __event_emitter__=None) -> str:
        """
        공고를 새로 분석한다. deep=True면 첨부된 제안요청서·과업지시서를 내려받아 읽고 심층 분석한다(1~3분 소요).
        사용자가 특정 공고 "분석해줘", "제안요청서 읽어줘", "다시 분석" 이라고 할 때 사용한다.
        :param bid_no: 입찰공고번호 (예: R26BK01891465)
        :param deep: 제안요청서까지 읽을지 (기본 True)
        :return: 분석 결과 (마크다운)
        """
        await self._status(__event_emitter__, f"{bid_no} 첨부파일 내려받고 분석하는 중 (1~3분)...")
        try:
            d = await asyncio.to_thread(self._req, "POST", f"/bids/{bid_no.strip()}/analyze", deep=deep)
        except LookupError as e:
            await self._status(__event_emitter__, "공고 없음", True)
            return str(e)
        except Exception as e:
            await self._status(__event_emitter__, "분석 실패", True)
            return f"분석 실패: {e}"
        await self._status(__event_emitter__, "분석 완료", True)
        return self._format_detail(d)

    def record_feedback(self, bid_no: str, value: str) -> str:
        """
        공고에 대한 사용자 판단을 기록한다. 이후 추천 품질 개선에 쓰인다.
        사용자가 "이건 우리랑 안 맞아", "이 공고 참여하기로 했어", "수주했어" 등을 말할 때 사용한다.
        :param bid_no: 입찰공고번호
        :param value: 적합 / 부적합 / 참여 / 수주 / 탈락 중 하나
        :return: 처리 결과
        """
        try:
            self._req("POST", f"/bids/{bid_no.strip()}/feedback", value=value)
            return f"{bid_no}: '{value}'로 기록했습니다."
        except Exception as e:
            return f"기록 실패: {e}"

    def collection_status(self) -> str:
        """
        공고 수집·분석 현황(전체 공고 수, 마감 전 공고 수, 분석 건수, 마지막 수집 시각)을 보여준다.
        :return: 현황 (마크다운)
        """
        try:
            s = self._req("GET", "/stats")
        except Exception as e:
            return f"API 호출 실패: {e}"
        return (f"- 전체 공고: {s['total_bids']:,}건 (마감 전 {s['open_bids']:,}건, 그중 정보화사업 {s['open_info_biz']:,}건)\n"
                f"- 분석 완료: {s['analyzed']:,}건 (제안요청서 분석 {s['rfp_analyzed']:,}건)\n"
                f"- 마지막 수집: {_dt(s['last_collect'])} · 최신 공고 게시: {_dt(s['latest_notice'])}")

    # ------------------------------------------------------------ 출력 형식
    def _format_detail(self, d) -> str:
        n, a, docs = d["notice"], d.get("analysis"), d.get("documents") or []
        out = [f"### {n['title']}",
               f"- 공고번호: {n['bid_ntce_no']}-{n['bid_ntce_ord']} · [나라장터 바로가기]({n['detail_url']})",
               f"- 공고기관: {n['ntce_instt']} · 수요기관: {n['dmnd_instt']}",
               f"- 추정가격: {_won(n['presmpt_prce'])} · 배정예산: {_won(n['asign_bdgt'])} · 계약방법: {n['cntrct_mthd'] or '-'}",
               f"- 공고: {_dt(n['ntce_dt'])} · **마감: {_dt(n['clse_dt'])}** · 개찰: {_dt(n['openg_dt'])}"
               + (f" · 설명회: {n['briefing_dt']}" if n.get("briefing_dt") else ""),
               f"- 평가비율: 기술 {n['tech_eval_rate'] or '-'} / 가격 {n['price_eval_rate'] or '-'} · 정보화사업: {n['info_biz'] or '-'}"]
        if docs:
            out.append("- 첨부: " + ", ".join(f"[{x['doc_div']}] {x['file_name']} ({x['text_chars'] or 0:,}자, {x['status']})"
                                              for x in docs))
        res = (a or {}).get("result")
        if not res:
            out.append("\n아직 분석 결과가 없습니다. analyze_bid 로 분석할 수 있습니다.")
            return "\n".join(out)

        basis = "제안요청서 근거" if a.get("rfp_status") == "done" else "공고정보 근거"
        if a.get("rfp_truncated"):
            basis += " (문서 일부만 반영)"
        out += ["", f"**적합도 {res.get('fit_score')}점 · {res.get('recommendation')}** ({basis})", "",
                res.get("summary", "")]
        if res.get("project_period") or res.get("budget_info"):
            out.append(f"\n- 사업기간: {res.get('project_period', '-')}\n- 예산: {res.get('budget_info', '-')}")
        for title, key in [("적합 근거", "fit_reasons"), ("과업 범위", "scope"), ("주요 과업", "key_tasks"),
                           ("요구 기술", "required_tech"), ("투입 인력", "staffing"), ("산출물", "deliverables"),
                           ("평가 기준", "evaluation_criteria"), ("리스크", "risks"),
                           ("발주처 질의사항", "questions_for_client"), ("다음 할 일", "next_actions")]:
            out.append(_list(title, res.get(key)))
        el = res.get("eligibility_check") or []
        if el:
            out.append("\n**참가자격 점검**\n" + "\n".join(
                f"- [{e.get('status')}] {e.get('item')}: {e.get('note')}" for e in el))
        if res.get("evaluation"):
            out.append(f"\n**평가/경쟁**: {res['evaluation']}")
        if a.get("feedback"):
            out.append(f"\n사용자 피드백: {a['feedback']}")
        return "\n".join(x for x in out if x)
