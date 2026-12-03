#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Тесты проверки черновика сообщения о сбое: scripts/issue-draft.py и issue-draft.ps1.

Проверяется контракт двух фаз, который нельзя увидеть по одному ручному запуску:

  - по умолчанию скрипт не печатает ни тему, ни тело, ни ссылку с содержимым: черновик
    показывается только после ручной вычитки, флагом -ShowDraft;
  - произвольный маркер (имя заказчика, которое сканер не знает) не попадает в обычный
    вывод ни с -Repo, ни без него, а в состоянии блокировки не повторяется и значение находки;
  - канал: адрес только из ONEC_SKILLS_SUPPORT_EMAIL, без значения по умолчанию; отправки нет;
  - PowerShell-вариант хранится с BOM, как остальные скрипты набора с кириллицей.

PowerShell-вариант пропускается, если pwsh не установлен: тогда проверен только Python.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "skills" / "report-issue" / "scripts"
PY_SCRIPT = SCRIPTS / "issue-draft.py"
PS_SCRIPT = SCRIPTS / "issue-draft.ps1"
PWSH = shutil.which("pwsh")

TITLE = "1c-meta-edit: пустой реквизит не добавляется"
CANARY = "РОМАШКА-КАСТОМ-7731"
BODY_LINE = f"Что произошло: {CANARY}. Шаги: 1) подготовить JSON 2) запустить скрипт"
# Приватные значения контрольного черновика: путь заказчика и токен. Ни одно из них не должно
# появиться в выводе скрипта - ни целиком, ни по имени объекта.
MARKER_PATH = "D:\\Клиенты\\Ромашка\\MARKER-7788\\выгрузка.json"
MARKER_TOKEN = "sk-live-MARKER9c2b4f7a1d3e"
BLOCKED_BODY = f"Что произошло: чтение не удалось.\nФайл: {MARKER_PATH}\nКлюч: {MARKER_TOKEN}"
BLOCKED_TITLE = f"1c-meta-edit: {CANARY}"
ADDRESS = "skills-support@example.invalid"


def clean_env(extra: dict | None = None) -> dict:
    """Окружение запуска без ONEC_SKILLS_SUPPORT_EMAIL, затем extra."""
    env = {key: value for key, value in os.environ.items()
           if key not in {"ONEC_SKILLS_SUPPORT_EMAIL"}}
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


class DraftCase:
    """Временный каталог с файлом черновика и запуск обоих скриптов."""

    runner = ""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def body_file(self, text: str, name: str = "draft.md") -> str:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def command(self, body: str, title: str, repo: str | None, labels: str,
                show: bool, env: dict | None) -> subprocess.CompletedProcess:
        raise NotImplementedError

    def invoke(self, body: str = BODY_LINE, title: str = TITLE, repo: str | None = None,
            labels: str = "bug,from-agent", show: bool = False, env: dict | None = None):
        return self.command(body, title, repo, labels, show, env)


class PythonDraftCase(DraftCase):
    """Запуск Python-варианта."""

    runner = "python"

    def command(self, body, title, repo, labels, show, env):
        args = [sys.executable, "-X", "utf8", str(PY_SCRIPT), "-Title", title,
                "-BodyFile", self.body_file(body)]
        if repo is not None:
            args += ["-Repo", repo]
        if labels:
            args += ["-Labels", labels]
        if show:
            args += ["-ShowDraft"]
        return subprocess.run(args, capture_output=True, encoding="utf-8",
                              env=clean_env(env), cwd=str(REPO_ROOT))


@unittest.skipUnless(PWSH, "pwsh не установлен")
class PowerShellDraftCase(DraftCase):
    """Запуск PowerShell-варианта: контракт совпадает с Python."""

    runner = "powershell"

    def command(self, body, title, repo, labels, show, env):
        args = [PWSH, "-NoProfile", "-File", str(PS_SCRIPT), "-Title", title,
                "-BodyFile", self.body_file(body)]
        if repo is not None:
            args += ["-Repo", repo]
        if labels:
            args += ["-Labels", labels]
        if show:
            args += ["-ShowDraft"]
        return subprocess.run(args, capture_output=True, encoding="utf-8",
                              env=clean_env(env), cwd=str(REPO_ROOT))


class DraftContractMixin:
    """Общий контракт обоих скриптов: две фазы, канал, отсутствие отправки."""

    def output(self, result):
        return result.stdout + result.stderr

    def test_default_hides_title_body_and_link(self):
        """До ручной вычитки нет ни темы, ни тела, ни ссылки - даже с -Repo."""
        result = self.invoke(repo="Desko77/claude-code-skills-1c")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertIn("находок нет", output)
        self.assertIn("Черновик не показан", output)
        self.assertIn("Черновик не отправлен", output)
        self.assertIn("-ShowDraft", output)
        self.assertNotIn(CANARY, output)
        self.assertNotIn(BODY_LINE, output)
        self.assertNotIn("Тема:", output)
        self.assertNotIn("github.com", output)

    def test_default_without_repo_hides_title_and_body(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertNotIn(CANARY, output)
        self.assertNotIn("Тема:", output)
        self.assertNotIn("github.com", output)

    def test_show_after_review_prints_draft_and_link(self):
        """После ручной вычитки -ShowDraft показывает тему, текст и ссылку."""
        result = self.invoke(repo="Desko77/claude-code-skills-1c", show=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertIn(f"Тема: {TITLE}", output)
        self.assertIn(CANARY, output)
        self.assertIn(BODY_LINE, output)
        self.assertIn("https://github.com/Desko77/claude-code-skills-1c/issues/new?title=", output)
        self.assertIn("Черновик не отправлен", output)
        self.assertNotIn("Черновик отправлен", output)

    def test_show_without_repo_gives_copy_text(self):
        result = self.invoke(show=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertIn(BODY_LINE, output)
        self.assertNotIn("github.com", output)

    def test_blocked_draft_hidden_in_both_modes(self):
        """Заблокированный черновик не показывает ни тему, ни тело в обеих фазах."""
        for show in (False, True):
            with self.subTest(show=show):
                result = self.invoke(BLOCKED_BODY, title=BLOCKED_TITLE,
                                  repo="Desko77/claude-code-skills-1c", show=show)
                self.assertEqual(result.returncode, 1, result.stdout)
                output = self.output(result)
                self.assertIn("Находок:", output)
                self.assertIn("путь", output)
                self.assertIn("токен", output)
                self.assertIn("Текст не показан", output)
                self.assertNotIn("Тема:", output)
                self.assertNotIn("github.com", output)
                self.assertNotIn(MARKER_PATH.split("\\")[1], output)
                self.assertNotIn(MARKER_TOKEN, output)
                self.assertNotIn(BLOCKED_BODY.split("\n")[0], output)

    def test_malformed_url_is_finding_without_traceback(self):
        """Незакрытая скобка в URL: штатная находка, без traceback и без текста черновика."""
        body = f"Что произошло: {CANARY}. Ссылка: https://[незакрытый"
        result = self.invoke(body, show=True)
        self.assertEqual(result.returncode, 1, result.stdout)
        output = self.output(result)
        self.assertIn("Находок:", output)
        self.assertIn("ссылка", output)
        self.assertNotIn("Traceback", output)
        self.assertNotIn(CANARY, output)

    def test_nonnumeric_port_url_is_finding_in_both_phases(self):
        """Нечисловой порт в URL: штатная находка в обеих фазах, без traceback и без черновика.

        Хост разрешен, а порт нет: ссылка не должна попадать в белый список ни у Python,
        где hostname порт не проверяет, ни у PowerShell, где TryCreate ее отвергает.
        """
        link = "https://github.com:abc/Desko77"
        body = f"Что произошло: {CANARY}. Ссылка: {link}"
        for show in (False, True):
            with self.subTest(show=show):
                result = self.invoke(body, show=show)
                self.assertEqual(result.returncode, 1, result.stdout)
                output = self.output(result)
                self.assertIn("Находок:", output)
                self.assertIn("ссылка", output)
                self.assertNotIn("Traceback", output)
                self.assertNotIn(link, output)
                self.assertNotIn(CANARY, output)
                self.assertNotIn(body, output)

    def test_configured_address_is_shown_without_sending(self):
        result = self.invoke(env={"ONEC_SKILLS_SUPPORT_EMAIL": ADDRESS})
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertIn(ADDRESS, output)
        self.assertIn("Черновик не отправлен", output)
        self.assertNotIn("Черновик отправлен", output)

    def test_show_with_address_offers_self_send(self):
        result = self.invoke(show=True, env={"ONEC_SKILLS_SUPPORT_EMAIL": ADDRESS})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Отправьте черновик сами", self.output(result))

    def test_invalid_address_is_treated_as_not_configured(self):
        result = self.invoke(env={"ONEC_SKILLS_SUPPORT_EMAIL": "два@адреса, три@адреса"})
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.output(result)
        self.assertIn("Почтовый канал не настроен", output)
        self.assertNotIn("два@адреса", output)

    def test_invalid_repo_is_usage_error(self):
        result = self.invoke(repo="not-a-repo", show=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("нужно владелец/имя", result.stderr)


class PythonDraftTest(DraftContractMixin, PythonDraftCase, unittest.TestCase):
    """Контракт через Python-вариант."""


@unittest.skipUnless(PWSH, "pwsh не установлен")
class PowerShellDraftTest(DraftContractMixin, PowerShellDraftCase, unittest.TestCase):
    """Контракт через PowerShell-вариант."""


class ScriptsInvariantTest(unittest.TestCase):
    """Инварианты исходников скриптов: сетевых вызовов нет, адрес не задан по умолчанию."""

    def sources(self) -> dict[str, str]:
        return {"python": PY_SCRIPT.read_text(encoding="utf-8"),
                "powershell": PS_SCRIPT.read_text(encoding="utf-8")}

    def test_no_network_calls(self):
        forbidden = ("urllib.request", "http.client", "requests.", "socket.",
                     "Invoke-WebRequest", "Invoke-RestMethod", "System.Net.Http",
                     "System.Net.WebClient")
        for name, text in self.sources().items():
            for fragment in forbidden:
                with self.subTest(script=name, fragment=fragment):
                    self.assertNotIn(fragment, text)

    def test_support_address_comes_only_from_environment(self):
        for name, text in self.sources().items():
            with self.subTest(script=name):
                self.assertIn("ONEC_SKILLS_SUPPORT_EMAIL", text)
                # Адрес не выдумывается: ни одного зашитого адреса в исходнике.
                self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text),
                                  "в скрипте нет почтового адреса по умолчанию")

    def test_ps1_keeps_bom(self):
        """PowerShell-вариант с кириллицей хранится с UTF-8 BOM, как прочие скрипты набора."""
        self.assertTrue(PS_SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf"),
                        "у issue-draft.ps1 пропал UTF-8 BOM")


if __name__ == "__main__":
    unittest.main()
