"""Etapa 1 (determinística): encontra comentários candidatos a código temporário.

O scanner é propositalmente amplo (alta revocação): ele não decide nada, só
coleta trechos suspeitos com contexto e autoria (git blame). Quem interpreta
o texto é a etapa de extração (IA ou heurística).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Iterable, List, Optional

from .models import Candidate

# Extensões e o marcador de comentário de linha de cada linguagem
COMMENT_STYLES = {
    ".py": ("#",), ".rb": ("#",), ".sh": ("#",), ".yml": ("#",), ".yaml": ("#",),
    ".toml": ("#",), ".cfg": ("#",), ".r": ("#",),
    ".js": ("//", "/*", "*"), ".jsx": ("//", "/*", "*"), ".ts": ("//", "/*", "*"),
    ".tsx": ("//", "/*", "*"), ".java": ("//", "/*", "*"), ".c": ("//", "/*", "*"),
    ".h": ("//", "/*", "*"), ".cpp": ("//", "/*", "*"), ".cs": ("//", "/*", "*"),
    ".go": ("//", "/*", "*"), ".kt": ("//", "/*", "*"), ".swift": ("//", "/*", "*"),
    ".rs": ("//", "/*", "*"), ".php": ("//", "#", "/*", "*"), ".scala": ("//", "/*", "*"),
    ".sql": ("--",), ".lua": ("--",),
}

# Palavras que sinalizam provisoriedade (inglês e português).
MARKERS = re.compile(
    r"\b(todo|fixme|hack|xxx|temp|temporar(y|ily)|tempor[aá]ri[oa]|provis[oó]ri[oa]|workaround|gambiarra|"
    r"for now|por enquanto|kept for|mantid[oa]|skip|disabled?|desativad[oa]|old|antig[oa]|"
    r"remove|remov(er|a|ido)|delete|deprecat\w*|obsolet\w*|legacy|legado|compat\w*|"
    r"migra\w*|kludge|interim|until|at[eé] que|quando .{0,40}(fechar|corrigir|liberar)|"
    r"after .{0,30}(release|version|months?|weeks?|days?)|depois de|ap[oó]s)\b",
    re.IGNORECASE,
)

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build",
             ".tox", ".mypy_cache", ".idea", ".vscode", "target", "vendor"}


def _iter_files(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in COMMENT_STYLES:
                yield p


def _comment_text(line: str, styles: tuple) -> Optional[str]:
    stripped = line.strip()
    for s in styles:
        if stripped.startswith(s):
            return stripped[len(s):].strip(" */").strip()
    # comentário no fim da linha de código
    for s in styles:
        if s in ("*",):
            continue
        idx = line.find(" " + s + " ")
        if idx != -1:
            return line[idx + len(s) + 2:].strip(" */").strip()
    return None


def _blame(root: Path, rel: str, lineno: int):
    """Retorna (autor, data ISO) da linha via git blame, ou (None, None)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "blame", "--porcelain", "-L", f"{lineno},{lineno}", "--", rel],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    if out.returncode != 0:
        return None, None
    author, ts = None, None
    for l in out.stdout.splitlines():
        if l.startswith("author "):
            author = l[7:]
        elif l.startswith("author-time "):
            ts = int(l[12:])
    if ts is None:
        return author, None
    import datetime as _dt
    return author, _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).date().isoformat()


def scan(root: str, context_lines: int = 3, use_git: bool = True) -> List[Candidate]:
    root_path = Path(root).resolve()
    candidates: List[Candidate] = []
    for path in sorted(_iter_files(root_path)):
        styles = COMMENT_STYLES[path.suffix.lower()]
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel = path.relative_to(root_path).as_posix()
        i = 0
        while i < len(lines):
            text = _comment_text(lines[i], styles)
            if text and MARKERS.search(text):
                # junta linhas de comentário consecutivas (comentário multilinha)
                start = i
                parts = [text]
                j = i + 1
                while j < len(lines):
                    nxt = lines[j].strip()
                    if any(nxt.startswith(s) for s in styles):
                        t = _comment_text(lines[j], styles)
                        if t:
                            parts.append(t)
                        j += 1
                    else:
                        break
                lo, hi = max(0, start - context_lines), min(len(lines), j + context_lines)
                ctx = "\n".join(f"{n + 1}: {lines[n]}" for n in range(lo, hi))
                author, written = _blame(root_path, rel, start + 1) if use_git else (None, None)
                candidates.append(Candidate(
                    id=f"C{len(candidates) + 1:03d}", file=rel, line=start + 1,
                    comment=" ".join(parts), context=ctx, author=author, written_at=written,
                ))
                i = j
            else:
                i += 1
    return candidates
