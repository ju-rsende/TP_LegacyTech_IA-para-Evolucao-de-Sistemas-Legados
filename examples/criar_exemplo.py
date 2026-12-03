"""Cria o projeto legado SIMULADO "siga-loja" com histórico git retrodatado.

O projeto imita um e-commerce legado (backend Python, frontend JS e uma extensão
interna do VS Code) com comentários de código temporário escritos em datas
diferentes, por autores diferentes, em inglês e português, e com condições de
remoção variadas. Também gera gabarito.json, a anotação manual usada pelo
comando `evaluate`.

Uso:  python examples/criar_exemplo.py [pasta_destino]   (padrão: examples/siga-loja)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEST = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / "siga-loja"

# (data do commit, autor, arquivo, conteúdo)
COMMITS = [
    ("2023-03-14T10:00:00", "Carlos Mendes", "pyproject.toml", '''[project]
name = "siga-loja"
version = "3.1.0"
description = "Sistema de vendas legado (exemplo simulado)"
'''),
    ("2023-03-14T10:05:00", "Carlos Mendes", "requirements.txt", "requests==2.31.0\nflask==2.0.3\n"),
    ("2023-03-14T10:06:00", "Carlos Mendes", ".python-version", "3.11\n"),
    ("2023-08-02T15:30:00", "Carlos Mendes", "backend/orders_api.py", '''from flask import jsonify


def order_to_json(order):
    data = {"id": order.id, "total": order.total, "items": order.items}
    # Compat: keep the old /api/v1/orders shape until the mobile app 3.x is retired
    data["valor_total"] = order.total
    return jsonify(data)


def clean_cart(cart):
    # Remove duplicated items from the cart before checkout
    seen, result = set(), []
    for item in cart:
        if item.sku not in seen:
            seen.add(item.sku)
            result.append(item)
    return result
'''),
    ("2024-02-20T09:15:00", "Ana Souza", "backend/compat.py", '''import sys

# Remove when we drop Python 3.8 support (dict union operator is available from 3.9)
def merge(a, b):
    if sys.version_info < (3, 9):
        c = dict(a)
        c.update(b)
        return c
    return a | b
'''),
    ("2024-05-06T11:00:00", "Rafael Lima", "backend/http_client.py", '''import requests

# TODO: remover este shim quando requests >= 2.32 (bug de proxy corrigido upstream)
def get(url, **kw):
    kw.setdefault("proxies", {"https": None})
    return requests.get(url, **kw)
'''),
    ("2024-09-10T14:00:00", "Ana Souza", "backend/checkout.py", '''from .pricing import calculate


def checkout(order, desconto_legado=None):
    # DEPRECATED: parâmetro 'desconto_legado' — remover na versão 5.0 do sistema
    if desconto_legado is not None:
        order.discount = desconto_legado
    # Temporary: keep the new tax engine behind a flag until the 4.0 rollout is complete
    use_new_tax = order.flags.get("new_tax_engine", False)
    # TODO(temp): remove legacy payment fallback after 2025-06-30
    if order.payment == "BOLETO_ANTIGO":
        return legacy_boleto(order)
    return calculate(order, use_new_tax)


def legacy_boleto(order):
    # TODO: adicionar validação de CEP no endereço de cobrança
    return {"status": "pending", "method": "boleto"}
'''),
    ("2025-01-10T16:20:00", "Bianca Rocha", "backend/migrations/cpf_documento.py", '''def read_customer(row):
    # remove after 6 months: fallback da migração do campo cpf para documento
    documento = row.get("documento") or row.get("cpf")
    return {"nome": row["nome"], "documento": documento}
'''),
    ("2025-03-18T08:45:00", "Rafael Lima", "tests/test_checkout.py", '''import pytest


# skip temporário: teste instável no CI, reativar depois de 3 semanas
@pytest.mark.skip(reason="flaky")
def test_checkout_boleto():
    assert True
'''),
    ("2025-04-02T13:10:00", "Carlos Mendes", "frontend/cart.js", '''export function focusCoupon(input) {
  // HACK: wait 300ms because of the Safari focus bug; remove once Safari 18 is the minimum supported version
  setTimeout(() => input.focus(), 300);
}

export function parseCoupon(code) {
  // legacy: old coupon format, can be deleted once every client is on the new checkout
  if (code.startsWith("OLD-")) return code.slice(4);
  return code;
}
'''),
    ("2025-06-25T10:00:00", "Bianca Rocha", "tools/vscode-ext/hover.ts", '''export function hoverPadding(): number {
  // Workaround for microsoft/vscode#189076 (hover padding) — remove when it is fixed
  return 4;
}
'''),
    ("2025-08-12T17:40:00", "Bianca Rocha", "tools/vscode-ext/audit.ts", '''export const COMMANDS = {
  // Keep the old command id until microsoft/vscode#326491 (temporary code audit) is done
  legacyAudit: "sigaLoja.audit.old",
  audit: "sigaLoja.audit",
};
'''),
    ("2025-10-01T09:00:00", "Ana Souza", "backend/reports.py", '''def export_sales(rows):
    # Gambiarra provisória até o fim do primeiro trimestre de 2027, quando entra o novo ERP
    rows = [r for r in rows if r.get("valor") is not None]
    # old CSV export kept for a couple of releases
    return "\\n".join(";".join(str(v) for v in r.values()) for r in rows)
'''),
    ("2025-11-20T12:00:00", "Rafael Lima", "config/settings.yml", '''database:
  # temporário: timeout aumentado durante a migração do banco; voltar para 30s depois de 2026-01-15
  timeout_seconds: 120
'''),
    ("2026-05-04T10:00:00", "Carlos Mendes", "pyproject.toml", '''[project]
name = "siga-loja"
version = "4.2.0"
description = "Sistema de vendas legado (exemplo simulado)"
'''),
]

# Anotação manual (gabarito): trecho do comentário -> resposta esperada
GABARITO = {
    "until the mobile app 3.x is retired": {"is_temporary": True, "condition": "NONE"},
    "Remove duplicated items from the cart": {"is_temporary": False},
    "drop Python 3.8 support": {"is_temporary": True, "condition": "DEPENDENCY_VERSION"},
    "quando requests >= 2.32": {"is_temporary": True, "condition": "DEPENDENCY_VERSION"},
    "remover na versão 5.0": {"is_temporary": True, "condition": "PROJECT_VERSION"},
    "until the 4.0 rollout is complete": {"is_temporary": True, "condition": "PROJECT_VERSION"},
    "after 2025-06-30": {"is_temporary": True, "condition": "DATE"},
    "adicionar validação de CEP": {"is_temporary": False},
    "remove after 6 months": {"is_temporary": True, "condition": "ELAPSED"},
    "reativar depois de 3 semanas": {"is_temporary": True, "condition": "ELAPSED"},
    "Safari 18 is the minimum": {"is_temporary": True, "condition": "DEPENDENCY_VERSION"},
    "once every client is on the new checkout": {"is_temporary": True, "condition": "NONE"},
    "microsoft/vscode#189076": {"is_temporary": True, "condition": "ISSUE_CLOSED"},
    "microsoft/vscode#326491": {"is_temporary": True, "condition": "ISSUE_CLOSED"},
    "primeiro trimestre de 2027": {"is_temporary": True, "condition": "DATE"},
    "kept for a couple of releases": {"is_temporary": True, "condition": "NONE"},
    "depois de 2026-01-15": {"is_temporary": True, "condition": "DATE"},
}


def git(*args, env=None):
    subprocess.run(["git", "-C", str(DEST), *args], check=True, capture_output=True, env=env)


def main():
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    git("init", "-q")
    git("config", "user.email", "exemplo@siga-loja.invalid")
    git("config", "user.name", "SIGA Loja")
    for date, author, rel, content in COMMITS:
        p = DEST / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        git("add", rel)
        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date,
                   GIT_AUTHOR_NAME=author, GIT_COMMITTER_NAME=author,
                   GIT_AUTHOR_EMAIL="dev@siga-loja.invalid", GIT_COMMITTER_EMAIL="dev@siga-loja.invalid")
        git("commit", "-q", "-m", f"Atualiza {rel}", env=env)

    # resolve o gabarito para "arquivo:linha"
    resolved = {}
    for path in DEST.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for snippet, ans in GABARITO.items():
                    if snippet in line:
                        resolved[f"{path.relative_to(DEST).as_posix()}:{n}"] = ans
    assert len(resolved) == len(GABARITO), f"gabarito incompleto: {len(resolved)}/{len(GABARITO)}"
    (HERE / "gabarito.json").write_text(json.dumps(resolved, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Projeto criado em {DEST} ({len(COMMITS)} commits) e gabarito com {len(resolved)} itens.")


if __name__ == "__main__":
    main()
