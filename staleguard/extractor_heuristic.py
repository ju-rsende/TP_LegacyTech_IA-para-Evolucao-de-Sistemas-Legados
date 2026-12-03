"""Linha de base sem IA: extração da condição por expressões regulares.

Serve para dois propósitos: (1) funcionar sem chave de API (--no-ai) e
(2) comparar com a IA no comando `evaluate`, mostrando onde a interpretação
de linguagem natural agrega valor (e onde a heurística já basta).
"""
from __future__ import annotations

import re
from typing import Dict, List

from .models import Candidate, Condition, Extraction

TEMP_WORDS = re.compile(
    r"\b(temp|temporar(y|ily)|tempor[aá]ri[oa]|provis[oó]ri[oa]|workaround|gambiarra|hack|remove|remov(er|a)|"
    r"delete|deprecat\w*|obsolet\w*|legacy|legado|compat\w*|migra\w*|kludge|interim|until)\b",
    re.IGNORECASE,
)
DATE_RE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
ISSUE_RE = re.compile(r"(?:([\w.-]+/[\w.-]+))?#(\d+)")
VERSION_RE = re.compile(r"\b(?:v(?:ers[aã]o)?\s*|version\s+|release\s+|in\s+)(\d+\.\d+(?:\.\d+)?)\b",
                        re.IGNORECASE)
DURATION_RE = re.compile(r"\b(\d+)\s*(day|dia|week|semana|month|m[eê]s|mes|year|ano)", re.IGNORECASE)
UNIT_DAYS = {"day": 1, "dia": 1, "week": 7, "semana": 7, "month": 30, "mês": 30, "mes": 30,
             "year": 365, "ano": 365}


def _guess(c: Candidate) -> Extraction:
    text = c.comment
    if not TEMP_WORDS.search(text):
        return Extraction(c.id, False, source="heuristica", summary="Sem palavra de provisoriedade.")
    cond = Condition()
    m = DATE_RE.search(text)
    if m:
        cond = Condition(kind="DATE", date=m.group(0))
    elif ISSUE_RE.search(text):
        mi = ISSUE_RE.search(text)
        cond = Condition(kind="ISSUE_CLOSED", issue_repo=mi.group(1), issue_number=int(mi.group(2)))
    elif VERSION_RE.search(text):
        cond = Condition(kind="PROJECT_VERSION", version=VERSION_RE.search(text).group(1))
    elif DURATION_RE.search(text):
        md = DURATION_RE.search(text)
        unit = md.group(2).lower()
        days = next((v for k, v in UNIT_DAYS.items() if unit.startswith(k[:3])), 30)
        cond = Condition(kind="ELAPSED", duration_days=int(md.group(1)) * days)
    return Extraction(c.id, True, condition=cond, source="heuristica", confidence=0.5,
                      summary="Extraído por expressão regular.")


def extract(candidates: List[Candidate]) -> Dict[str, Extraction]:
    return {c.id: _guess(c) for c in candidates}
