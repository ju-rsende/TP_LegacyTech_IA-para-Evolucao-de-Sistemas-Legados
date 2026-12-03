"""Estruturas de dados compartilhadas pelo StaleGuard."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


# Tipos de condição de remoção que a ferramenta sabe verificar
CONDITION_KINDS = (
    "DATE",                # remover depois de uma data absoluta
    "ELAPSED",             # remover depois de N dias desde que o código foi escrito
    "PROJECT_VERSION",     # remover quando o projeto chegar à versão X
    "DEPENDENCY_VERSION",  # remover quando a dependência D estiver na versão >= X
    "ISSUE_CLOSED",        # remover quando a issue/PR externa for fechada
    "NONE",                # sem condição objetiva (vaga ou ausente)
)

DEBT_TYPES = (
    "workaround",       # contorno para bug de terceiro / plataforma
    "compatibilidade",  # mantém comportamento antigo / API antiga
    "migracao",         # código de migração de dados ou configuração
    "depreciado",       # funcionalidade ou opção marcada como obsoleta
    "experimento",      # flag / caminho experimental provisório
    "teste",            # teste desativado, ignorado ou provisório
    "codigo_morto",     # código comentado / sem uso
    "outro",
)

# Status finais do item auditado
STATUS_VENCIDO = "VENCIDO"            # condição de remoção já satisfeita
STATUS_PENDENTE = "PENDENTE"          # condição objetiva ainda não satisfeita
STATUS_JULGAMENTO = "JULGAMENTO"      # sem condição verificável: precisa do dono
STATUS_NAO_VERIFICAVEL = "NAO_VERIFICAVEL"  # condição existe, mas faltou dado
STATUS_DESCARTADO = "DESCARTADO"      # não é código temporário (falso positivo)


@dataclass
class Candidate:
    """Comentário encontrado pelo scanner que *pode* indicar código temporário."""
    id: str
    file: str
    line: int
    comment: str
    context: str
    author: Optional[str] = None
    written_at: Optional[str] = None  # data ISO (git blame) em que a linha foi escrita


@dataclass
class Condition:
    kind: str = "NONE"
    date: Optional[str] = None             # DATE: AAAA-MM-DD
    duration_days: Optional[int] = None    # ELAPSED
    version: Optional[str] = None          # PROJECT_VERSION / DEPENDENCY_VERSION
    dependency: Optional[str] = None       # DEPENDENCY_VERSION
    issue_repo: Optional[str] = None       # ISSUE_CLOSED: owner/repo (ou None = repo atual)
    issue_number: Optional[int] = None     # ISSUE_CLOSED


@dataclass
class Extraction:
    """Interpretação de um candidato (feita pela IA ou pela heurística)."""
    candidate_id: str
    is_temporary: bool
    debt_type: str = "outro"
    condition: Condition = field(default_factory=Condition)
    summary: str = ""
    confidence: float = 0.0
    source: str = "ai"  # "ai" ou "heuristica"


@dataclass
class AuditItem:
    candidate: Candidate
    extraction: Extraction
    status: str
    evidence: str

    def to_dict(self) -> dict:
        return asdict(self)
