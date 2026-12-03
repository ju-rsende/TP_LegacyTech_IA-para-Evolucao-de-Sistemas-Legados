"""Etapa 4: relatórios (HTML, Markdown pronto para issue e JSON)."""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import List

from .models import (STATUS_DESCARTADO, STATUS_JULGAMENTO, STATUS_NAO_VERIFICAVEL,
                     STATUS_PENDENTE, STATUS_VENCIDO, AuditItem)

SECTIONS = [
    (STATUS_VENCIDO, "Condição satisfeita ou prazo expirado",
     "A própria regra escrita no código diz que ele já pode sair. Candidatos a remoção."),
    (STATUS_JULGAMENTO, "Precisa de julgamento do responsável",
     "Código provisório sem condição objetiva de saída. O dono deve decidir e registrar um prazo."),
    (STATUS_NAO_VERIFICAVEL, "Condição existe, mas não foi possível verificar",
     "Falta um dado (versão, data de autoria, acesso ao GitHub). Completar a evidência."),
    (STATUS_PENDENTE, "Ainda dentro do prazo",
     "Condição objetiva ainda não satisfeita. Monitorar nas próximas auditorias."),
]

COND_LABEL = {
    "DATE": "data", "ELAPSED": "prazo relativo", "PROJECT_VERSION": "versão do projeto",
    "DEPENDENCY_VERSION": "versão de dependência", "ISSUE_CLOSED": "issue fechada", "NONE": "—",
}


def _cond_text(item: AuditItem) -> str:
    c = item.extraction.condition
    if c.kind == "DATE":
        return f"até {c.date}"
    if c.kind == "ELAPSED":
        return f"{c.duration_days} dias após a escrita"
    if c.kind == "PROJECT_VERSION":
        return f"projeto ≥ {c.version}"
    if c.kind == "DEPENDENCY_VERSION":
        return f"{c.dependency} ≥ {c.version}"
    if c.kind == "ISSUE_CLOSED":
        return f"{c.issue_repo or '(este repo)'}#{c.issue_number} fechada"
    return "sem condição objetiva"


def write_json(items: List[AuditItem], meta: dict, path: Path) -> None:
    path.write_text(json.dumps({"meta": meta, "items": [i.to_dict() for i in items]},
                               ensure_ascii=False, indent=2), encoding="utf-8")


def write_markdown(items: List[AuditItem], meta: dict, path: Path) -> None:
    """Corpo de issue no formato de auditoria (checklist com dono e evidência)."""
    out = [f"## Auditoria de código temporário — {meta['project']}", "",
           f"Gerado pelo StaleGuard em {meta['today']} (extração: {meta['extractor']}). "
           "Cada linha deve ser **confirmada por uma pessoa** antes da remoção.", ""]
    for status, title, desc in SECTIONS:
        group = [i for i in items if i.status == status]
        if not group:
            continue
        out += [f"### {title} ({len(group)})", "", f"_{desc}_", "",
                "| Feito | Local | Sinal de remoção | Condição | Evidência | Responsável sugerido |",
                "|---|---|---|---|---|---|"]
        for i in group:
            c = i.candidate
            sig = i.extraction.summary or c.comment
            out.append(f"| [ ] | `{c.file}:{c.line}` | {sig.replace('|', '/')} | {_cond_text(i)} | "
                       f"{i.evidence.replace('|', '/')} | {c.author or '?'} ({c.written_at or 's/ data'}) |")
        out.append("")
    path.write_text("\n".join(out), encoding="utf-8")


def write_html(items: List[AuditItem], meta: dict, path: Path) -> None:
    counts = Counter(i.status for i in items)
    esc = html.escape

    cards = "".join(
        f'<div class="card s-{s}"><div class="n">{counts.get(s, 0)}</div><div class="l">{esc(t)}</div></div>'
        for s, t, _ in SECTIONS)

    sections_html = []
    for status, title, desc in SECTIONS:
        group = [i for i in items if i.status == status]
        if not group:
            continue
        rows = []
        for i in group:
            c, e = i.candidate, i.extraction
            rows.append(
                f'<tr><td class="loc"><code>{esc(c.file)}:{c.line}</code>'
                f'<div class="meta">{esc(c.author or "?")} · {esc(c.written_at or "sem data")}</div></td>'
                f'<td><div class="comment">“{esc(c.comment)}”</div>'
                f'<div class="summary">{esc(e.summary)}</div></td>'
                f'<td><span class="tag">{esc(e.debt_type)}</span></td>'
                f'<td>{esc(_cond_text(i))}<div class="meta">{esc(COND_LABEL.get(e.condition.kind, ""))}'
                f' · conf. {e.confidence:.2f}</div></td>'
                f'<td>{esc(i.evidence)}</td></tr>')
        sections_html.append(
            f'<section class="s-{status}"><h2>{esc(title)} <span class="count">{len(group)}</span></h2>'
            f'<p class="desc">{esc(desc)}</p><div class="tw"><table><thead><tr><th>Local</th>'
            f'<th>Comentário e interpretação</th><th>Tipo</th><th>Condição</th><th>Evidência</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>')

    discarded = [i for i in items if i.status == STATUS_DESCARTADO]
    disc_html = ""
    if discarded:
        lis = "".join(f"<li><code>{esc(i.candidate.file)}:{i.candidate.line}</code> — "
                      f"{esc(i.candidate.comment)}</li>" for i in discarded)
        disc_html = (f'<details><summary>{len(discarded)} candidato(s) descartado(s) '
                     f'(não são código temporário)</summary><ul>{lis}</ul></details>')

    doc = f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>StaleGuard — {esc(meta['project'])}</title>
<style>
:root{{--bg:#f7f7f5;--fg:#1d1d1b;--muted:#6b6b66;--card:#fff;--line:#e3e2dd;
--venc:#b4232c;--julg:#a45d00;--nver:#5b5b8a;--pend:#2e6b3f;--tag:#ecebe6}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161615;--fg:#ecebe6;--muted:#9a9993;--card:#20201e;
--line:#33332f;--venc:#ff6b6b;--julg:#f0a34a;--nver:#a3a3e0;--pend:#6cc485;--tag:#2c2c29}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:32px 16px 64px}}
h1{{font-size:26px;margin:0 0 4px}}.sub{{color:var(--muted);margin:0 0 24px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:28px}}
.card{{background:var(--card);border:1px solid var(--line);border-left:5px solid;border-radius:10px;padding:14px 16px}}
.card .n{{font-size:30px;font-weight:700}}.card .l{{color:var(--muted);font-size:13px}}
.s-VENCIDO{{border-color:var(--venc)}}.s-JULGAMENTO{{border-color:var(--julg)}}
.s-NAO_VERIFICAVEL{{border-color:var(--nver)}}.s-PENDENTE{{border-color:var(--pend)}}
section{{background:var(--card);border:1px solid var(--line);border-top:4px solid;border-radius:10px;
padding:18px;margin-bottom:22px}}
h2{{font-size:18px;margin:0}}.count{{color:var(--muted);font-weight:400}}.desc{{color:var(--muted);margin:4px 0 12px}}
.tw{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;min-width:820px}}
th,td{{text-align:left;vertical-align:top;padding:10px 8px;border-top:1px solid var(--line)}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);border-top:0}}
code{{font-size:13px}}.meta{{color:var(--muted);font-size:12px}}.comment{{font-style:italic}}
.summary{{margin-top:4px}}.tag{{background:var(--tag);border-radius:99px;padding:2px 8px;font-size:12px}}
.loc{{white-space:nowrap}}details{{color:var(--muted)}}
footer{{color:var(--muted);font-size:13px;margin-top:24px}}
</style></head><body><main>
<h1>Auditoria de código temporário</h1>
<p class="sub">Projeto <b>{esc(meta['project'])}</b> · versão {esc(meta.get('project_version') or '?')} ·
auditado em {esc(meta['today'])} · {meta['candidates']} candidatos · extração: {esc(meta['extractor'])}</p>
<div class="cards">{cards}</div>
{''.join(sections_html)}
{disc_html}
<footer>Gerado pelo StaleGuard (PoC). A IA apenas interpreta o texto dos comentários; o status é calculado
de forma determinística a partir de datas, versões e issues. Toda remoção deve ser revisada por uma pessoa.</footer>
</main></body></html>"""
    path.write_text(doc, encoding="utf-8")
