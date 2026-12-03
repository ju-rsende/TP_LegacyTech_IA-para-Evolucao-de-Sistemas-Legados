"""Interface de linha de comando do StaleGuard.

Uso:
  python -m staleguard audit CAMINHO_DO_PROJETO [opções]
  python -m staleguard evaluate CAMINHO_DO_PROJETO --gabarito gabarito.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

from . import extractor_ai, extractor_heuristic, report
from .models import (STATUS_DESCARTADO, STATUS_JULGAMENTO, STATUS_NAO_VERIFICAVEL,
                     STATUS_PENDENTE, STATUS_VENCIDO)
from .scanner import scan
from .verifier import ProjectFacts, verify

ORDER = [STATUS_VENCIDO, STATUS_JULGAMENTO, STATUS_NAO_VERIFICAVEL, STATUS_PENDENTE, STATUS_DESCARTADO]


def _load_dotenv() -> None:
    """Lê um arquivo .env simples (CHAVE=valor) na pasta atual, sem dependências."""
    import os
    p = Path(".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _extract(cands, args, root: Path):
    if args.no_ai:
        return extractor_heuristic.extract(cands), "heurística (sem IA)"
    cache = Path(args.cache) if args.cache else root / ".staleguard_cache.json"
    ex = extractor_ai.extract(cands, cache)
    missing = [c for c in cands if c.id not in ex]
    if missing:  # fallback item a item se a IA não devolveu algum id
        ex.update(extractor_heuristic.extract(missing))
    used = ", ".join(extractor_ai.USED_MODELS) or "respostas do cache"
    return ex, f"IA (Google Gemini: {used})"


def cmd_audit(args) -> int:
    root = Path(args.path).resolve()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    print(f"[1/4] Varrendo {root} ...")
    cands = scan(str(root))
    print(f"      {len(cands)} comentário(s) candidato(s)")
    print("[2/4] Interpretando comentários ...")
    try:
        ex, label = _extract(cands, args, root)
    except extractor_ai.GeminiError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 2
    print("[3/4] Verificando condições (datas, versões, dependências, issues) ...")
    facts = ProjectFacts(root, today, args.project_version, args.github_repo, args.offline)
    items = [verify(c, ex[c.id], facts) for c in cands]
    items.sort(key=lambda i: (ORDER.index(i.status), i.candidate.file, i.candidate.line))

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    meta = {"project": root.name, "project_version": facts.project_version, "today": today.isoformat(),
            "candidates": len(cands), "extractor": label, "github_repo": facts.github_repo}
    report.write_html(items, meta, out / "relatorio.html")
    report.write_markdown(items, meta, out / "issue.md")
    report.write_json(items, meta, out / "auditoria.json")
    print("[4/4] Relatórios gerados")

    counts = Counter(i.status for i in items)
    print("\nResumo")
    for s in ORDER:
        print(f"  {s:<16} {counts.get(s, 0)}")
    print(f"\n  {out / 'relatorio.html'}\n  {out / 'issue.md'}\n  {out / 'auditoria.json'}")
    if args.verbose:
        print()
        for i in items:
            if i.status != STATUS_DESCARTADO:
                print(f"  [{i.status}] {i.candidate.file}:{i.candidate.line} — {i.evidence}")
    return 0


def cmd_evaluate(args) -> int:
    """Compara IA e heurística com um gabarito anotado manualmente."""
    root = Path(args.path).resolve()
    gab = json.loads(Path(args.gabarito).read_text(encoding="utf-8"))
    cands = scan(str(root))
    by_loc = {f"{c.file}:{c.line}": c for c in cands}
    results = {"heurística (sem IA)": extractor_heuristic.extract(cands)}
    if not args.no_ai:
        cache = root / ".staleguard_cache.json"
        try:
            results["IA (Gemini)"] = extractor_ai.extract(cands, cache)
        except extractor_ai.GeminiError as e:
            print(f"Aviso: IA indisponível ({e}); avaliando só a heurística.")

    print(f"Gabarito: {len(gab)} comentários anotados manualmente\n")
    header = f"{'Extrator':<22}{'Temporário? (acerto)':>22}{'Tipo de condição (acerto)':>28}"
    print(header)
    print("-" * len(header))
    details = {}
    for name, ex in results.items():
        ok_temp = ok_kind = n = 0
        errs = []
        for loc, expected in gab.items():
            c = by_loc.get(loc)
            if not c or c.id not in ex:
                continue
            n += 1
            e = ex[c.id]
            t_ok = e.is_temporary == expected["is_temporary"]
            got_kind = e.condition.kind if e.is_temporary else "-"
            exp_kind = expected.get("condition", "NONE") if expected["is_temporary"] else "-"
            k_ok = got_kind == exp_kind
            ok_temp += t_ok
            ok_kind += k_ok
            if not (t_ok and k_ok):
                errs.append(f"    {loc}: esperado {exp_kind}, obtido {got_kind}  «{c.comment[:70]}»")
        print(f"{name:<22}{ok_temp:>12}/{n} ({ok_temp / n:5.0%}){ok_kind:>17}/{n} ({ok_kind / n:5.0%})")
        details[name] = errs
    for name, errs in details.items():
        print(f"\nDivergências — {name}:")
        print("\n".join(errs) if errs else "    nenhuma")
    return 0


def main(argv=None) -> int:
    _load_dotenv()
    p = argparse.ArgumentParser(prog="staleguard",
                                description="Audita código temporário vencido em sistemas legados.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("audit", help="audita um projeto e gera relatórios")
    a.add_argument("path")
    a.add_argument("--out", default="staleguard-report", help="pasta dos relatórios")
    a.add_argument("--no-ai", action="store_true", help="usa só a heurística (sem Gemini)")
    a.add_argument("--today", help="data de referência AAAA-MM-DD (padrão: hoje)")
    a.add_argument("--project-version", help="versão atual do projeto, se não detectável")
    a.add_argument("--github-repo", help="owner/repo para issues sem repositório explícito")
    a.add_argument("--offline", action="store_true", help="não consulta o GitHub")
    a.add_argument("--cache", help="arquivo de cache das respostas da IA")
    a.add_argument("-v", "--verbose", action="store_true")
    a.set_defaults(func=cmd_audit)

    e = sub.add_parser("evaluate", help="mede a extração (IA x heurística) contra um gabarito")
    e.add_argument("path")
    e.add_argument("--gabarito", required=True)
    e.add_argument("--no-ai", action="store_true")
    e.set_defaults(func=cmd_evaluate)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
