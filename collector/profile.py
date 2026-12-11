import hashlib

import yaml

from . import config


def load(path: str = None) -> dict:
    path = path or config.PROFILE_PATH
    with open(path, encoding="utf-8") as f:
        text = f.read()
    p = yaml.safe_load(text)
    p["_hash"] = hashlib.md5(text.encode()).hexdigest()[:12]
    p.setdefault("filters", {})
    p.setdefault("focus_areas", [])
    return p


def company_text(p: dict) -> str:
    c = p.get("company", {})
    lines = [
        f"회사명: {c.get('name', '')}",
        f"회사 소개: {str(c.get('summary', '')).strip()}",
        f"기업 규모: {c.get('size', '')}",
        f"본사 소재지: {c.get('location', '')}",
        "보유 업종/면허: " + ", ".join(c.get("licenses") or []),
        "보유 인증: " + ", ".join(c.get("certifications") or []),
        "기술 스택: " + ", ".join(c.get("tech_stack") or []),
        "주요 수행실적:\n" + "\n".join(f"- {r}" for r in (c.get("references") or [])),
        "주력 분야:\n" + "\n".join(f"- {a}" for a in p.get("focus_areas") or []),
    ]
    rules = p.get("decision_rules") or []
    if rules:
        lines.append("판단 원칙 (반드시 우선 적용):\n" + "\n".join(f"- {r}" for r in rules))
    return "\n".join(lines)
