"""Testes automatizados do StaleGuard (sem rede: a IA e o GitHub são simulados)."""
import datetime as dt
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from staleguard import extractor_ai  # noqa: E402
from staleguard.models import Candidate, Condition, Extraction  # noqa: E402
from staleguard.verifier import ProjectFacts, verify, version_gte  # noqa: E402


def facts(tmp: Path, **kw) -> ProjectFacts:
    return ProjectFacts(tmp, dt.date(2026, 12, 2), offline=True, **kw)


def ext(kind, **cond) -> Extraction:
    return Extraction("C1", True, condition=Condition(kind=kind, **cond))


CAND = Candidate("C1", "a.py", 1, "comentário", "ctx", "Ana", "2025-01-10")


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "requirements.txt").write_text("requests==2.31.0\n")
        (self.tmp / "VERSION").write_text("4.2.0\n")

    def test_version_compare(self):
        self.assertTrue(version_gte("4.2.0", "4.0"))
        self.assertFalse(version_gte("4.2.0", "5.0"))
        self.assertTrue(version_gte("3.11", "3.9"))

    def test_date_expired_and_pending(self):
        f = facts(self.tmp)
        self.assertEqual(verify(CAND, ext("DATE", date="2025-06-30"), f).status, "VENCIDO")
        self.assertEqual(verify(CAND, ext("DATE", date="2027-03-31"), f).status, "PENDENTE")

    def test_elapsed_uses_blame_date(self):
        f = facts(self.tmp)
        self.assertEqual(verify(CAND, ext("ELAPSED", duration_days=180), f).status, "VENCIDO")
        self.assertEqual(verify(CAND, ext("ELAPSED", duration_days=1000), f).status, "PENDENTE")

    def test_project_and_dependency_versions(self):
        f = facts(self.tmp)
        self.assertEqual(verify(CAND, ext("PROJECT_VERSION", version="4.0"), f).status, "VENCIDO")
        self.assertEqual(verify(CAND, ext("PROJECT_VERSION", version="5.0"), f).status, "PENDENTE")
        self.assertEqual(verify(CAND, ext("DEPENDENCY_VERSION", dependency="requests", version="2.32"),
                                f).status, "PENDENTE")
        self.assertEqual(verify(CAND, ext("DEPENDENCY_VERSION", dependency="safari", version="18"),
                                f).status, "NAO_VERIFICAVEL")

    def test_issue_states(self):
        f = facts(self.tmp)
        f.offline = False
        with mock.patch.object(f, "issue_state", return_value=("closed", "2024-05-10")):
            self.assertEqual(verify(CAND, ext("ISSUE_CLOSED", issue_repo="o/r", issue_number=1), f).status,
                             "VENCIDO")
        with mock.patch.object(f, "issue_state", return_value=("open", "")):
            self.assertEqual(verify(CAND, ext("ISSUE_CLOSED", issue_repo="o/r", issue_number=1), f).status,
                             "PENDENTE")

    def test_none_and_not_temporary(self):
        f = facts(self.tmp)
        self.assertEqual(verify(CAND, ext("NONE"), f).status, "JULGAMENTO")
        self.assertEqual(verify(CAND, Extraction("C1", False), f).status, "DESCARTADO")


class GeminiClientTests(unittest.TestCase):
    """Simula a resposta HTTP do Gemini para testar parsing, schema e cache."""

    def test_extract_parses_and_caches(self):
        answer = [{"id": "C1", "is_temporary": True, "debt_type": "workaround",
                   "condition_kind": "DATE", "date": "2025-06-30", "summary": "s", "confidence": 0.9}]
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
        fake = mock.MagicMock()
        fake.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
        tmp = Path(tempfile.mkdtemp())
        cache = tmp / "cache.json"
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "teste"}), \
                mock.patch("urllib.request.urlopen", return_value=fake) as op:
            res = extractor_ai.extract([CAND], cache)
            self.assertEqual(op.call_count, 1)
            sent = json.loads(op.call_args[0][0].data)
            self.assertEqual(sent["generationConfig"]["responseMimeType"], "application/json")
            # segunda execução vem do cache, sem nova chamada
            res2 = extractor_ai.extract([CAND], cache)
            self.assertEqual(op.call_count, 1)
        self.assertEqual(res["C1"].condition.kind, "DATE")
        self.assertEqual(res2["C1"].condition.date, "2025-06-30")

    def test_missing_key_message(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(extractor_ai.GeminiError):
                extractor_ai.extract([CAND], Path(tempfile.mkdtemp()) / "c.json")


class EndToEndTests(unittest.TestCase):
    def test_example_project_heuristic(self):
        tmp = Path(tempfile.mkdtemp()) / "siga"
        subprocess.run([sys.executable, str(ROOT / "examples" / "criar_exemplo.py"), str(tmp)], check=True,
                       capture_output=True)
        out = Path(tempfile.mkdtemp())
        r = subprocess.run([sys.executable, "-m", "staleguard", "audit", str(tmp), "--no-ai", "--offline",
                            "--today", "2026-12-02", "--out", str(out)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads((out / "auditoria.json").read_text())
        self.assertEqual(data["meta"]["project_version"], "4.2.0")
        self.assertTrue((out / "relatorio.html").exists() and (out / "issue.md").exists())


if __name__ == "__main__":
    unittest.main()
