"""Etapa 2 (IA): interpreta cada comentário e extrai a condição de remoção.

A IA (Google Gemini) recebe o comentário, o código ao redor e a data em que a
linha foi escrita, e devolve um JSON estruturado (schema fixo). A IA *não*
decide se o item venceu: ela só traduz linguagem natural ("remover depois que
todos migrarem para o checkout novo", "remove after 1.20", "quando a issue
#812 fechar") para uma condição verificável. A verificação é feita depois,
de forma determinística, pelo módulo verifier.

Respostas ficam em cache (.staleguard_cache.json) para tornar a análise
reprodutível e economizar a cota gratuita.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List

from .models import CONDITION_KINDS, DEBT_TYPES, Candidate, Condition, Extraction

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
PROMPT_VERSION = "v3"

SYSTEM_PROMPT = """Você é um assistente de auditoria de dívida técnica em sistemas legados.
Para cada comentário de código recebido, decida:
1. is_temporary: o comentário indica que o código ao redor é TEMPORÁRIO, provisório,
   de compatibilidade, de migração, um workaround, depreciado ou feito para ser
   removido/substituído no futuro? TODOs de funcionalidade nova ("TODO: adicionar
   validação") ou comentários meramente descritivos NÃO são temporários.
2. debt_type: um entre %(types)s.
3. condition: a condição OBJETIVA de remoção escrita (ou claramente implícita) no comentário:
   - DATE: data absoluta (preencha date em AAAA-MM-DD; "depois de março de 2025" -> 2025-03-31).
   - ELAPSED: prazo relativo à data em que a linha foi escrita (preencha duration_days;
     1 mês = 30, 1 release = não use ELAPSED). Use a data written_at como referência.
   - PROJECT_VERSION: versão do PRÓPRIO projeto (preencha version, ex.: "3.0").
   - DEPENDENCY_VERSION: versão de uma biblioteca/runtime (preencha dependency com o nome
     do pacote como aparece no gerenciador, ex.: "requests", "node", "python", e version).
   - ISSUE_CLOSED: depende de uma issue/PR/bug ser resolvido (preencha issue_number e
     issue_repo no formato owner/repo quando citado; null se for do próprio repositório).
   - NONE: não há condição objetiva ("remover algum dia", "depois de algumas releases",
     "quando todos migrarem"). Prazos vagos devem ser NONE.
4. summary: uma frase em português explicando o que é temporário e quando deveria sair.
5. confidence: 0 a 1.
Não invente condições que não estejam no texto. Responda somente com o JSON pedido.""" % {
    "types": ", ".join(DEBT_TYPES)
}

RESPONSE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "STRING"},
            "is_temporary": {"type": "BOOLEAN"},
            "debt_type": {"type": "STRING", "enum": list(DEBT_TYPES)},
            "condition_kind": {"type": "STRING", "enum": list(CONDITION_KINDS)},
            "date": {"type": "STRING", "nullable": True},
            "duration_days": {"type": "INTEGER", "nullable": True},
            "version": {"type": "STRING", "nullable": True},
            "dependency": {"type": "STRING", "nullable": True},
            "issue_repo": {"type": "STRING", "nullable": True},
            "issue_number": {"type": "INTEGER", "nullable": True},
            "summary": {"type": "STRING"},
            "confidence": {"type": "NUMBER"},
        },
        "required": ["id", "is_temporary", "debt_type", "condition_kind", "summary", "confidence"],
    },
}


class GeminiError(RuntimeError):
    pass


def _post(model: str, body: dict, key: str) -> dict:
    req = urllib.request.Request(
        f"{API_BASE}/models/{model}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _first_flash_model(key: str) -> str:
    """Se o modelo configurado não existir, escolhe um modelo 'flash' disponível."""
    req = urllib.request.Request(f"{API_BASE}/models?pageSize=200", headers={"x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    names = [m["name"].split("/", 1)[1] for m in data.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    flash = [n for n in names if "flash" in n and "lite" not in n and "image" not in n
             and "tts" not in n and "live" not in n]
    if not flash:
        raise GeminiError("Nenhum modelo 'flash' disponível para esta chave.")
    return sorted(flash)[-1]


# Modelos alternativos, tentados em ordem quando o principal está sobrecarregado (503)
# ou não está disponível para a conta (404).
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-3-flash-preview", "gemini-3.5-flash-lite",
                   "gemini-flash-lite-latest"]
USED_MODELS: list = []  # modelos que efetivamente responderam (para o relatório)


def call_gemini(prompt: str, key: str, model: str) -> (list, str):
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    chain = [model] + [m for m in FALLBACK_MODELS if m != model]
    last_error = ""
    for rnd in range(3):  # até 3 voltas pela lista de modelos
        for m in chain:
            try:
                data = _post(m, body, key)
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                if m not in USED_MODELS:
                    USED_MODELS.append(m)
                return json.loads(text), m
            except urllib.error.HTTPError as e:
                last_error = f"HTTP {e.code} em {m}: {e.read().decode('utf-8', 'replace')[:200]}"
                if e.code in (400, 401, 403):
                    raise GeminiError(last_error) from e
                print(f"  [IA] {m} indisponível (HTTP {e.code}); tentando outro modelo")
            except (KeyError, IndexError, json.JSONDecodeError) as e:
                last_error = f"Resposta inesperada de {m}: {e}"
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_error = f"Falha de rede em {m}: {e}"
        if rnd == 0:
            try:  # acrescenta um modelo flash disponível na conta, se houver
                extra = _first_flash_model(key)
                if extra not in chain:
                    chain.append(extra)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(10 * (rnd + 1))
    raise GeminiError(f"Nenhum modelo respondeu. Último erro: {last_error}")


def _cache_key(c: Candidate, model_family: str) -> str:
    raw = f"{PROMPT_VERSION}|{model_family}|{c.file}|{c.comment}|{c.context}|{c.written_at}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _to_extraction(cid: str, r: dict) -> Extraction:
    kind = r.get("condition_kind", "NONE")
    if kind not in CONDITION_KINDS:
        kind = "NONE"
    cond = Condition(
        kind=kind, date=r.get("date"), duration_days=r.get("duration_days"),
        version=r.get("version"), dependency=r.get("dependency"),
        issue_repo=r.get("issue_repo"), issue_number=r.get("issue_number"),
    )
    dtype = r.get("debt_type", "outro")
    return Extraction(
        candidate_id=cid, is_temporary=bool(r.get("is_temporary")),
        debt_type=dtype if dtype in DEBT_TYPES else "outro", condition=cond,
        summary=r.get("summary", ""), confidence=float(r.get("confidence", 0) or 0), source="ai",
    )


def extract(candidates: List[Candidate], cache_path: Path, batch_size: int = 12,
            model: str = DEFAULT_MODEL) -> Dict[str, Extraction]:
    cache: dict = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    key = os.environ.get("GEMINI_API_KEY")
    results: Dict[str, Extraction] = {}
    pending: List[Candidate] = []
    for c in candidates:
        ck = _cache_key(c, "gemini")
        if ck in cache:
            results[c.id] = _to_extraction(c.id, cache[ck])
            m = cache[ck].get("_model")
            if m and m not in USED_MODELS:
                USED_MODELS.append(m)
        else:
            pending.append(c)
    if pending and not key:
        raise GeminiError(
            "GEMINI_API_KEY não definida. Crie uma chave gratuita em https://aistudio.google.com/apikey "
            "e exporte-a (veja o README), ou rode com --no-ai para usar só a heurística.")
    if pending:
        print(f"  [IA] {len(results)} item(ns) do cache; enviando {len(pending)} ao Gemini...")
    for i in range(0, len(pending), batch_size):
        batch = pending[i:i + batch_size]
        payload = [{
            "id": c.id, "file": c.file, "line": c.line, "comment": c.comment,
            "written_at": c.written_at, "code_context": c.context,
        } for c in batch]
        prompt = "Analise os comentários abaixo e devolva um item por id.\n" + json.dumps(
            payload, ensure_ascii=False, indent=1)
        answers, model = call_gemini(prompt, key, model)
        by_id = {a.get("id"): a for a in answers if isinstance(a, dict)}
        for c in batch:
            r = by_id.get(c.id)
            if r is None:
                continue
            cache[_cache_key(c, "gemini")] = dict(r, _model=model)
            results[c.id] = _to_extraction(c.id, r)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return results
