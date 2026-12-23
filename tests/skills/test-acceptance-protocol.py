"""Регрессия check_protocol.py: JSON null в свидетельстве не должен давать ложный успех."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/1c-acceptance-record/scripts/check_protocol.py"
EXAMPLES = ROOT / "skills/1c-acceptance-record/examples"


def run_protocol(protocol: Path, requirements: Path | None = None):
    args = [sys.executable, "-X", "utf8", str(SCRIPT), "--protocol", str(protocol)]
    if requirements is not None:
        args.extend(["--requirements", str(requirements)])
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env)


class AcceptanceProtocolTest(unittest.TestCase):
    def test_positive_examples_pass(self):
        two = run_protocol(
            EXAMPLES / "two-periods/acceptance-protocol.md",
            EXAMPLES / "two-periods/requirements.md",
        )
        self.assertEqual(two.returncode, 0, two.stdout + two.stderr)
        self.assertIn("OK:", two.stdout)
        failed_structure = run_protocol(EXAMPLES / "structure-failure/acceptance-protocol.md")
        self.assertEqual(failed_structure.returncode, 0, failed_structure.stdout + failed_structure.stderr)
        self.assertIn("OK:", failed_structure.stdout)

    def test_scenario_json_null_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "two-periods"
            shutil.copytree(EXAMPLES / "two-periods", copy)
            (copy / "evidence/scenario-REQ-01-2026-01.json").write_text("null", encoding="utf-8")
            result = run_protocol(copy / "acceptance-protocol.md", copy / "requirements.md")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertNotIn("OK:", result.stdout)
            self.assertIn("должно быть объектом", result.stdout)
            self.assertIn("REQ-01.2026-01", result.stdout)

    def test_scenario_json_non_object_and_broken_json_rejected(self):
        for content, expected in [("[]", "должно быть объектом"), ("{", "не читается JSON-свидетельство")]:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / "two-periods"
                shutil.copytree(EXAMPLES / "two-periods", copy)
                (copy / "evidence/scenario-REQ-01-2026-01.json").write_text(content, encoding="utf-8")
                result = run_protocol(copy / "acceptance-protocol.md", copy / "requirements.md")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertNotIn("OK:", result.stdout)
                self.assertIn(expected, result.stdout)

    def test_header_json_null_uses_shared_loader_diagnostic(self):
        for name in ("fixture-state.json", "fixture-manifest.json"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / "two-periods"
                shutil.copytree(EXAMPLES / "two-periods", copy)
                target = copy / "evidence" / name if name == "fixture-state.json" else copy / name
                target.write_text("null", encoding="utf-8")
                result = run_protocol(copy / "acceptance-protocol.md", copy / "requirements.md")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertNotIn("OK:", result.stdout)
                self.assertIn("должен быть JSON-объектом", result.stdout)
                self.assertIn(name, result.stdout)


if __name__ == "__main__":
    unittest.main()
