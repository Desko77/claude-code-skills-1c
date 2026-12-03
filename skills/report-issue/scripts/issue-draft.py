#!/usr/bin/env python3
"""Проверка черновика сообщения о сбое на приватные данные.

Черновик - заголовок и файл с текстом (markdown). Находки печатаются в stderr: место (строка или
заголовок) и вид, но не само значение, - код выхода 1, черновик не передается ни в один канал,
тема и тело не показываются. Без находок скрипт по умолчанию печатает только статус проверки и
канал: ни темы, ни тела, ни ссылки, потому что имена заказчика сканер не знает. После ручной
вычитки довод -ShowDraft показывает проверенный черновик: тему, текст и ссылку на issue при -Repo.
Адрес берется только из переменной окружения ONEC_SKILLS_SUPPORT_EMAIL, значения по умолчанию нет.
Скрипт ничего не отправляет и доставку не проверяет. Ошибка вызова - код 2.
"""
import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

URL_LIMIT = 8000
SUPPORT_EMAIL_ENV = "ONEC_SKILLS_SUPPORT_EMAIL"
ADDRESS_RE = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
ALLOWED_HOSTS = ("github.com", "t.me", "its.1c.ru", "v8.1c.ru", "1c.ru", "docs.anthropic.com",
                 "cursor.com", "localhost", "127.0.0.1")
ALLOWED_IPS = ("127.0.0.1", "0.0.0.0", "::", "::1")

PATTERNS = [
    ("путь", re.compile(r"(?<![\w/])[A-Za-z]:[\\/][^\s\"'`|*?]*")),
    ("сетевой путь", re.compile(r"(?<![\w\\/])\\\\[\w.$-]+\\[^\s\"'`|]*")),
    ("домашний каталог", re.compile(r"(?<![\w.])/(?:home|Users)/[\w.-]+")),
    ("путь", re.compile(r"(?<![\w.:/<-])/(?!(?:home|Users)/)(?:[\w.-]+/)+[\w.-]+")),
    ("IP-адрес", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    ("IP-адрес", re.compile(r"(?<![\w:.])(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
                            r"|(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4}::(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4})(?![\w:])")),
    ("адрес почты", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("секрет", re.compile(r"(?i)[\"']?\b(?:password|passwd|pwd|token|secret|api[_-]?key|пароль)[\"']?\s*[:=]\s*\S+")),
    ("токен", re.compile(r"\b(?:ghp_|github_pat_|sk-)[A-Za-z0-9_-]{16,}|(?i:\bbearer)\s+[A-Za-z0-9._-]{16,}")),
    ("строка соединения", re.compile(r"(?i)\b(?:Srvr|Ref|Usr|Pwd)\s*=\s*\"?[^;\"\s]+")),
    ("UUID", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("ссылка", re.compile(r"https?://[^\s)>\]\"'`]+")),
]


def allowed(kind, text):
    """Обобщенные значения, которые находкой не считаются."""
    if kind == "путь":
        normalized = text.replace("\\", "/").lower()
        return normalized.startswith("c:/projects/") or normalized == "c:/projects" or "<" in text
    if kind == "IP-адрес":
        return text in ALLOWED_IPS
    if kind == "UUID":
        return set(text.replace("-", "")) <= {"0"}
    if kind == "ссылка":
        # Незакрытая скобка и другие битые формы дают ValueError в urlsplit: такая ссылка
        # не разрешается в хост и остается находкой, как в PowerShell-варианте.
        # Порт проверяется отдельно: hostname его не смотрит, а [Uri]::TryCreate отвергает
        # ссылку с нечисловым или недопустимым портом целиком.
        try:
            parts = urlsplit(text)
            _port = parts.port  # нечисловой или недопустимый порт: ValueError
            host = (parts.hostname or "").lower()
        except ValueError:
            return False
        return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)
    return False


def find_private_data(title, body):
    """Находки черновика: (место, вид, значение) в порядке строк и позиций.

    Значение нужно для поиска пересечений находок и в вывод не попадает.
    """
    findings = []
    lines = [("заголовок", title)] + [(f"строка {n}", line) for n, line in enumerate(body.split("\n"), 1)]
    for place, line in lines:
        hits = []
        for kind, pattern in PATTERNS:
            for match in pattern.finditer(line):
                value = match.group(0).rstrip(".,;:")
                if not allowed(kind, value):
                    hits.append((match.start(), kind, value))
        covered = []
        for start, kind, value in sorted(hits):
            end = start + len(value)
            if any(s <= start and end <= e for s, e in covered):
                continue
            covered.append((start, end))
            findings.append((place, kind, value))
    return findings


def support_address(env=None):
    """Почтовый адрес поддержки из переменной окружения; пусто - канал не настроен.

    Значения по умолчанию нет: незаданная, пустая или некорректная переменная не дают адреса.
    """
    value = (env if env is not None else os.environ).get(SUPPORT_EMAIL_ENV, "")
    value = value.strip()
    return value if ADDRESS_RE.fullmatch(value) else ""


def build_url(repo, title, body, labels):
    """Ссылка на новую issue; тело не входит, если ссылка длиннее предела GitHub."""
    base = f"https://github.com/{repo}/issues/new?title={quote(title, safe='')}"
    tail = f"&labels={quote(','.join(labels), safe='')}" if labels else ""
    full = base + f"&body={quote(body, safe='')}" + tail
    if len(full) <= URL_LIMIT:
        return full, True
    return base + tail, False


def print_channel(address, copy_hint=False):
    """Канал отправки: адрес из переменной окружения либо сообщение, что канала нет."""
    if address:
        print(f"Почтовый канал: {address} (из {SUPPORT_EMAIL_ENV}). Отправьте черновик сами.")
    else:
        print(f"Почтовый канал не настроен: переменная {SUPPORT_EMAIL_ENV} не задана или некорректна.")
        if copy_hint:
            print("Скопируйте заголовок и текст ниже.")


def print_checked(address):
    """Статус проверки без черновика: ни темы, ни тела, ни ссылки с содержимым.

    Имена заказчика сканер не знает, поэтому до ручной вычитки черновик не показывается:
    иначе нераспознанное имя ушло бы в журнал вызова вместе с телом.
    """
    print("Черновик не отправлен: скрипт ничего не отправляет и доставку не проверяет.")
    print_channel(address)
    print("Черновик не показан: имена заказчика скрипт не знает. Перечитайте заголовок и тело вручную.")
    print("После ручной вычитки повторите вызов с -ShowDraft: будут показаны тема, текст и ссылка.")


def print_delivery(address, title, body, repo, labels):
    """Показать проверенный черновик после ручной вычитки. Ничего не отправляет."""
    print("Черновик не отправлен: скрипт ничего не отправляет и доставку не проверяет.")
    if repo:
        url, with_body = build_url(repo, title, body, labels)
        if not with_body:
            print(f"Текст длиннее, чем принимает ссылка GitHub ({URL_LIMIT} символов): в ссылке только "
                  "заголовок и метки, текст вставьте вручную либо создайте issue через "
                  "gh issue create --body-file.")
        print("Ссылка для создания issue:")
        print(url)
    print_channel(address, copy_hint=True)
    print(f"Тема: {title}")
    print("--- текст черновика ---")
    print(body)
    print("--- конец черновика ---")


def main():
    """Разбор доводов, проверка черновика, вывод находок либо черновика; возвращает код выхода."""
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(description="Проверка черновика сообщения о сбое")
    parser.add_argument("-Repo", default="", help="владелец/имя репозитория для публичного канала")
    parser.add_argument("-Title", required=True)
    parser.add_argument("-BodyFile", required=True)
    parser.add_argument("-Labels", default="")
    parser.add_argument("-ShowDraft", action="store_true",
                        help="показать черновик после ручной вычитки: тема, текст и ссылка")
    args = parser.parse_args()

    if args.Repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.Repo):
        print(f"Неверный репозиторий: {args.Repo} (нужно владелец/имя)", file=sys.stderr)
        return 2
    title = args.Title.strip()
    if not title:
        print("Пустой заголовок", file=sys.stderr)
        return 2
    path = Path(args.BodyFile)
    try:
        body = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"Файл текста не читается: {args.BodyFile} ({exc.strerror})", file=sys.stderr)
        return 2
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    labels = [label.strip() for label in args.Labels.split(",") if label.strip()]

    findings = find_private_data(title, body)
    if findings:
        print(f"Находок: {len(findings)}", file=sys.stderr)
        for place, kind, _value in findings:
            print(f"  {place}: {kind}", file=sys.stderr)
        print("Черновик не отправлять: замените находки обобщенными значениями и повторите проверку. "
              "Значения не печатаются: ищите их по номеру строки. Текст не показан.", file=sys.stderr)
        return 1

    print("Проверка на приватные данные: находок нет.")
    address = support_address()
    if args.ShowDraft:
        print_delivery(address, title, body, args.Repo, labels)
    else:
        print_checked(address)
    return 0


if __name__ == "__main__":
    sys.exit(main())
