"""Etapa 3 (determinística): verifica se a condição de remoção já foi satisfeita.

Aqui não há IA. Cada tipo de condição é checado contra evidências objetivas:
data de hoje, data do git blame, versão do projeto, versões das dependências
declaradas e estado de issues no GitHub. Assim, a decisão "venceu ou não"
é rastreável e reproduzível, e a IA fica restrita a interpretar texto.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Optional, Tuple

from .models import (STATUS_DESCARTADO, STATUS_JULGAMENTO, STATUS_NAO_VERIFICAVEL,
                     STATUS_PENDENTE, STATUS_VENCIDO, AuditItem, Candidate, Extraction)


def parse_version(v: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:4]) if nums else ()


def version_gte(current: str, target: str) -> Optional[bool]:
    a, b = parse_version(current), parse_version(target)
    if not a or not b:
        return None
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) >= b + (0,) * (n - len(b))


class ProjectFacts:
    """Fatos do projeto auditado, coletados uma única vez."""

    def __init__(self, root: Path, today: dt.date, project_version: Optional[str] = None,
                 github_repo: Optional[str] = None, offline: bool = False):
        self.root = root
        self.today = today
        self.offline = offline
        self.project_version = project_version or self._detect_version()
        self.dependencies = self._detect_dependencies()
        self.github_repo = github_repo or self._detect_github_repo()
        self._issue_cache: Dict[str, Tuple[Optional[str], str]] = {}

    # ---------- versão do projeto ----------
    def _detect_version(self) -> Optional[str]:
        r = self.root
        pkg = r / "package.json"
        if pkg.exists():
            try:
                v = json.loads(pkg.read_text(encoding="utf-8")).get("version")
                if v:
                    return v
            except json.JSONDecodeError:
                pass
        for name in ("pyproject.toml", "setup.cfg", "setup.py"):
            p = r / name
            if p.exists():
                m = re.search(r"""^\s*version\s*[=:]\s*["']?([\w.\-]+)""", p.read_text(encoding="utf-8"),
                              re.MULTILINE)
                if m:
                    return m.group(1)
        vf = r / "VERSION"
        if vf.exists():
            return vf.read_text(encoding="utf-8").strip()
        return None

    # ---------- dependências declaradas ----------
    def _detect_dependencies(self) -> Dict[str, str]:
        deps: Dict[str, str] = {}
        req = self.root / "requirements.txt"
        if req.exists():
            for line in req.read_text(encoding="utf-8").splitlines():
                m = re.match(r"\s*([A-Za-z0-9_.\-]+)\s*(==|>=|~=)\s*([\w.]+)", line)
                if m:
                    deps[m.group(1).lower()] = m.group(3)
        pkg = self.root / "package.json"
        if pkg.exists():
            try:
                data = json.loads(pkg.read_text(encoding="utf-8"))
                for sec in ("dependencies", "devDependencies"):
                    for k, v in (data.get(sec) or {}).items():
                        deps[k.lower()] = re.sub(r"^[\^~>=<\s]+", "", str(v))
                node = (data.get("engines") or {}).get("node")
                if node:
                    deps["node"] = re.sub(r"^[\^~>=<\s]+", "", node)
            except json.JSONDecodeError:
                pass
        pyver = self.root / ".python-version"
        if pyver.exists():
            deps["python"] = pyver.read_text(encoding="utf-8").strip()
        return deps

    # ---------- repositório GitHub ----------
    def _detect_github_repo(self) -> Optional[str]:
        try:
            out = subprocess.run(["git", "-C", str(self.root), "remote", "get-url", "origin"],
                                 capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", out.stdout.strip())
        return m.group(1) if m else None

    def issue_state(self, repo: str, number: int) -> Tuple[Optional[str], str]:
        """Retorna (estado, data_de_fechamento) consultando a API pública do GitHub."""
        key = f"{repo}#{number}"
        if key in self._issue_cache:
            return self._issue_cache[key]
        if self.offline:
            return None, "modo offline"
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues/{number}",
                                     headers={"Accept": "application/vnd.github+json",
                                              "User-Agent": "staleguard-poc"})
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = (data.get("state"), (data.get("closed_at") or "")[:10])
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
            res = (None, f"falha ao consultar GitHub ({e.__class__.__name__})")
        self._issue_cache[key] = res
        return res


def verify(c: Candidate, e: Extraction, facts: ProjectFacts) -> AuditItem:
    cond = e.condition
    if not e.is_temporary:
        return AuditItem(c, e, STATUS_DESCARTADO, "A interpretação indica que não é código temporário.")
    k = cond.kind
    today = facts.today

    if k == "DATE":
        try:
            due = dt.date.fromisoformat(cond.date)
        except (TypeError, ValueError):
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL, f"Data inválida: {cond.date!r}.")
        if today >= due:
            return AuditItem(c, e, STATUS_VENCIDO, f"Prazo {due} expirou há {(today - due).days} dia(s).")
        return AuditItem(c, e, STATUS_PENDENTE, f"Prazo {due}; faltam {(due - today).days} dia(s).")

    if k == "ELAPSED":
        if not c.written_at or not cond.duration_days:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL,
                             "Prazo relativo, mas sem data de autoria (git blame) ou duração.")
        written = dt.date.fromisoformat(c.written_at)
        due = written + dt.timedelta(days=int(cond.duration_days))
        if today >= due:
            return AuditItem(c, e, STATUS_VENCIDO,
                             f"Escrito em {written} com prazo de {cond.duration_days} dias; venceu em {due}.")
        return AuditItem(c, e, STATUS_PENDENTE,
                         f"Escrito em {written}; vence em {due} ({(due - today).days} dia(s)).")

    if k == "PROJECT_VERSION":
        if not facts.project_version:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL, "Versão do projeto não encontrada (use --project-version).")
        ok = version_gte(facts.project_version, cond.version or "")
        if ok is None:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL, f"Versão alvo ilegível: {cond.version!r}.")
        if ok:
            return AuditItem(c, e, STATUS_VENCIDO,
                             f"Alvo: versão {cond.version}; projeto já está na {facts.project_version}.")
        return AuditItem(c, e, STATUS_PENDENTE,
                         f"Alvo: versão {cond.version}; projeto está na {facts.project_version}.")

    if k == "DEPENDENCY_VERSION":
        dep = (cond.dependency or "").lower()
        cur = facts.dependencies.get(dep)
        if not cur:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL,
                             f"Dependência {cond.dependency!r} não encontrada nos manifestos do projeto.")
        ok = version_gte(cur, cond.version or "")
        if ok is None:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL, f"Versão alvo ilegível: {cond.version!r}.")
        if ok:
            return AuditItem(c, e, STATUS_VENCIDO, f"Alvo: {dep} >= {cond.version}; declarado {cur}.")
        return AuditItem(c, e, STATUS_PENDENTE, f"Alvo: {dep} >= {cond.version}; declarado {cur}.")

    if k == "ISSUE_CLOSED":
        repo = cond.issue_repo or facts.github_repo
        if not repo or not cond.issue_number:
            return AuditItem(c, e, STATUS_NAO_VERIFICAVEL,
                             "Depende de uma issue, mas o repositório não foi identificado (use --github-repo).")
        state, info = facts.issue_state(repo, int(cond.issue_number))
        ref = f"{repo}#{cond.issue_number}"
        if state == "closed":
            return AuditItem(c, e, STATUS_VENCIDO, f"{ref} está fechada (desde {info}).")
        if state == "open":
            return AuditItem(c, e, STATUS_PENDENTE, f"{ref} continua aberta.")
        return AuditItem(c, e, STATUS_NAO_VERIFICAVEL, f"Não foi possível verificar {ref}: {info}.")

    return AuditItem(c, e, STATUS_JULGAMENTO,
                     "Não há condição objetiva de remoção; o responsável precisa decidir.")
