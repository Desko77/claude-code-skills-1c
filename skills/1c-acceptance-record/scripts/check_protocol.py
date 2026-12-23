#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка протокола приемки 1c-acceptance-record.

Проверяет обязательную шапку, формат базы и вида данных, связи шапки с манифестом и состоянием
фикстуры, ID требований, отдельные результаты проверки структуры и сценарного прогона, ожидаемые
периоды по манифесту, ссылки на локальные свидетельства. Для структурированных JSON-свидетельств
сверяет ID, период, явный тип действия, факт выполнения и вердикт. Для произвольных журналов
сообщает, что проверены только ссылки и наличие файлов.

Использование:
  python scripts/check_protocol.py --protocol <protocol.md> [--requirements <requirements.md>]
Коды возврата: 0 - находок нет, 1 - есть находки, 2 - ошибка запуска.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REQ_HEADING = re.compile(r"^##\s+(REQ-\d+)\b", re.MULTILINE)
LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
REQ_ID = re.compile(r"\bREQ-\d+\b")
PERIOD_HEADING = re.compile(r"^####\s+Период\s+(\d{4}-\d{2})\s*$")
BASE_RE = re.compile(r"^(?P<name>[^\s()][^()]*?)\s*\(\s*роль\s*:\s*(?P<role>test|stand)\s*\)\s*$", re.IGNORECASE)
FIXTURE_NOT_PREPARED_RE = re.compile(r"^не\s+подготавливалась\s*\(([^()]+)\)\s*$", re.IGNORECASE)
HEADER_FIELDS = (
    "База",
    "Версия конфигурации",
    "Контекст запуска",
    "Фикстура",
    "Данные",
    "Дата",
)
SCENARIO_FIELDS = (
    "Исходное состояние",
    "Действие",
    "Факт",
    "Ожидание",
    "Результат",
    "Свидетельства",
    "Не проверено",
)
STRUCTURE_STATUSES = {"пройдена", "ошибка структуры"}
SCENARIO_STATUSES = {"пройден", "не пройден"}
DATA_VALUES = {"синтетические", "обезличенные"}
ACTION_TYPES = {"posting", "save", "read", "calculation", "other"}
EVIDENCE_OPERATIONS = {
    "posting": {"post document", "post_document"},
    "save": {"save document", "save_document"},
    "read": {"read document", "read_document"},
    "calculation": {"calculate document", "calculate_document", "calculation"},
}
PROTOCOL_VERBS = {
    "posting": "провести",
    "save": "сохранить",
    "read": "прочитать",
    "calculation": "рассчитать",
}
TRANSFER_RE = re.compile(r"(transfer|copy|movement\s+copy|перенос|копир)", re.IGNORECASE)
NEGATION_RE = re.compile(
    r"(not\s+performed|не\s+выполн|не\s+провед|не\s+проведен|не\s+проводил|не\s+выполнялся)",
    re.IGNORECASE,
)
POSTING_TEXT_RE = re.compile(r"\b(?:провед\w*|провест\w*|провод\w*|post(?:ing)?)\b", re.IGNORECASE)


def is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().strip(". ").strip()).lower()


def normalize_operation(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().replace("_", " ")).lower()


def key_pattern(key: str) -> str:
    return r"`?" + re.escape(key) + r"`?"


def expectation_for(manifest: dict | None, req_id: str, period: str) -> tuple[str | None, str | None, list[str]]:
    """Ожидаемый тип действия и ключ объекта из независимого поля манифеста."""
    problems: list[str] = []
    if manifest is None:
        return None, None, [f"нет манифеста фикстуры для независимого ожидания {req_id}"]
    expectations = manifest.get("requirementExpectations")
    if not isinstance(expectations, dict):
        return None, None, [f"в манифесте нет объекта requirementExpectations для {req_id}"]
    expectation = expectations.get(req_id)
    if not isinstance(expectation, dict):
        return None, None, [f"в манифесте нет независимого ожидания для {req_id}"]
    action_type = expectation.get("actionType")
    if not isinstance(action_type, str) or action_type not in ACTION_TYPES:
        problems.append(
            f"в манифесте для {req_id} actionType '{action_type}' недопустим (ожидается строка из "
            + ", ".join(sorted(ACTION_TYPES))
            + ")"
        )
        action_type = None
    objects = expectation.get("objectsByPeriod")
    if not isinstance(objects, dict):
        problems.append(f"в манифесте для {req_id} нет objectsByPeriod")
        return action_type, None, problems
    object_key = objects.get(period)
    if not is_text(object_key):
        problems.append(f"в манифесте для {req_id} нет ожидаемого ключа на период '{period}'")
        return action_type, None, problems
    return action_type, object_key, problems


def check_protocol_action(
    protocol_action: str,
    expected_type: str | None,
    expected_key: str | None,
    period: str,
    problems: list[str],
    where: str,
) -> None:
    if expected_type is None or expected_key is None:
        return
    verb = PROTOCOL_VERBS.get(expected_type)
    if verb is not None:
        pattern = re.compile(
            rf"^\s*{verb}\s+документ\s+{key_pattern(expected_key)}\s+за\s+`?{re.escape(period)}`?\.?\s*$",
            re.IGNORECASE,
        )
        if pattern.match(protocol_action) is None:
            problems.append(
                f"{where}.Действие: ожидается формат '{verb} документ {expected_key} за {period}' "
                f"для типа '{expected_type}'"
            )
        return
    if expected_type == "other":
        has_key = re.search(rf"(?<![\w.-]){re.escape(expected_key)}(?![\w.-])", protocol_action) is not None
        has_period = re.search(rf"(?<![\w.-]){re.escape(period)}(?![\w.-])", protocol_action) is not None
        if not has_key or not has_period:
            problems.append(
                f"{where}.Действие: для типа 'other' укажите ожидаемый ключ '{expected_key}' и период '{period}'"
            )
        if POSTING_TEXT_RE.search(protocol_action) or TRANSFER_RE.search(protocol_action) or NEGATION_RE.search(protocol_action):
            problems.append(f"{where}.Действие: для типа 'other' недопустимо проведение, перенос или отрицание")
        return
    problems.append(f"{where}.Действие: неизвестный ожидаемый тип '{expected_type}'")


def check_evidence_operation(
    operation: str,
    action_type: str | None,
    expected_type: str | None,
    problems: list[str],
    where: str,
) -> None:
    if expected_type is None:
        return
    if action_type != expected_type:
        problems.append(
            f"{where}: action.type '{action_type}' не совпадает с ожидаемым типом '{expected_type}' из манифеста"
        )
    allowed = EVIDENCE_OPERATIONS.get(expected_type)
    if allowed is not None:
        normalized = normalize_operation(operation)
        if normalized not in allowed:
            problems.append(
                f"{where}: action.operation '{operation}' не соответствует строгому формату типа "
                f"'{expected_type}' ({', '.join(sorted(allowed))})"
            )
        if expected_type == "posting" and (TRANSFER_RE.search(operation) or NEGATION_RE.search(operation)):
            problems.append(f"{where}: перенос, копирование или отрицание не является проведением: {operation}")
    elif expected_type == "other":
        if POSTING_TEXT_RE.search(operation) or TRANSFER_RE.search(operation) or NEGATION_RE.search(operation):
            problems.append(f"{where}: operation для типа 'other' не должен описывать проведение, перенос или отрицание")


def field_values(block: str, name: str) -> list[str]:
    pattern = re.compile(rf"^\s*-\s*{re.escape(name)}:\s*(.*)$", re.MULTILINE)
    return [match.group(1).strip() for match in pattern.finditer(block)]


def single_field(block: str, name: str, where: str, problems: list[str], required: bool = True) -> str | None:
    values = field_values(block, name)
    if len(values) > 1:
        problems.append(f"{where}: поле {name} повторяется ({len(values)} раз)")
        return None
    if not values:
        if required:
            problems.append(f"{where}: нет поля {name}")
        return None
    if not values[0].strip():
        problems.append(f"{where}: поле {name} пустое")
        return None
    return values[0].strip()


def strip_code_fences(text: str) -> str:
    return re.sub(r"^```.*?^```\s*$", "", text, flags=re.MULTILINE | re.DOTALL)


def local_links(text: str) -> list[str]:
    links = []
    for raw in LINK.findall(strip_code_fences(text)):
        target = raw.strip().strip("<>")
        if re.match(r"^(https?://|#)", target, re.IGNORECASE):
            continue
        links.append(target)
    return links


def check_links(text: str, base: Path, where: str, problems: list[str]) -> list[str]:
    resolved_base = base.resolve()
    checked: list[str] = []
    for target_text in local_links(text):
        target = (base / target_text).resolve()
        checked.append(target_text)
        try:
            target.relative_to(resolved_base)
        except ValueError:
            problems.append(f"{where}: путь вне каталога протокола: {target_text}")
            continue
        if not target.is_file():
            problems.append(f"{where}: файл не найден: {target_text}")
        elif target.stat().st_size == 0:
            problems.append(f"{where}: пустой файл: {target_text}")
    return checked


def check_evidence_field(
    block: str,
    base: Path,
    where: str,
    problems: list[str],
    link_only: set[str],
) -> list[Path]:
    value = single_field(block, "Свидетельства", where, problems)
    if value is None:
        return []
    links = LINK.findall(value)
    if not links:
        problems.append(f"{where}.Свидетельства: нужна ссылка на локальный файл")
        return []
    paths: list[Path] = []
    for link in links:
        target_text = link.strip().strip("<>")
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target_text):
            problems.append(f"{where}.Свидетельства: URL не является локальным свидетельством: {target_text}")
            continue
        target = (base / target_text).resolve()
        try:
            target.relative_to(base.resolve())
        except ValueError:
            problems.append(f"{where}.Свидетельства: путь вне каталога протокола: {target_text}")
            continue
        if not target.is_file():
            problems.append(f"{where}.Свидетельства: файл не найден: {target_text}")
            continue
        if target.stat().st_size == 0:
            problems.append(f"{where}.Свидетельства: пустой файл: {target_text}")
            continue
        paths.append(target)
        if target.suffix.lower() != ".json":
            link_only.add(target_text)
    return paths


LOAD_ERROR = object()


def load_json(path: Path, where: str, problems: list[str]) -> object:
    """Возвращает разобранное значение (включая None для JSON null) или LOAD_ERROR."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        problems.append(f"{where}: не читается JSON-свидетельство {path.name}: {exc}")
        return LOAD_ERROR


def manifest_hash(path: Path) -> str:
    """Хеш манифеста не зависит от CRLF/LF: концы строк приводятся к LF."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return "sha256:" + hashlib.sha256(data).hexdigest()


def check_state_file(
    path: Path,
    data: object,
    manifest_fixture_id: object,
    manifest_name: object,
    manifest_role: object,
    expected_hash: str | None,
    base_name: str | None,
    base_role: str | None,
    problems: list[str],
) -> None:
    where = f"Шапка.Фикстура.{path.name}"
    if not isinstance(data, dict):
        problems.append(f"{where}: состояние должно быть JSON-объектом")
        return
    if data.get("schema") != "1c-fixture-state/1":
        problems.append(f"{where}: schema должна быть '1c-fixture-state/1'")
    if not is_text(data.get("fixtureId")) or data.get("fixtureId") != manifest_fixture_id:
        problems.append(
            f"{where}: fixtureId '{data.get('fixtureId')}' не совпадает с манифестом '{manifest_fixture_id}'"
        )
    if not is_text(data.get("runId")):
        problems.append(f"{where}: нужен непустой runId")
    expected_hash_value = expected_hash
    if not is_text(data.get("manifestHash")) or data.get("manifestHash") != expected_hash_value:
        problems.append(
            f"{where}: manifestHash '{data.get('manifestHash')}' не совпадает с манифестом '{expected_hash_value}'"
        )
    infobase = data.get("infobase")
    if not isinstance(infobase, dict):
        problems.append(f"{where}: нужен объект infobase")
    else:
        state_name = infobase.get("name")
        state_role = infobase.get("role")
        if str(state_name) != str(manifest_name):
            problems.append(f"{where}: имя базы '{state_name}' не совпадает с манифестом '{manifest_name}'")
        if str(state_role).lower() != str(manifest_role).lower():
            problems.append(f"{where}: роль базы '{state_role}' не совпадает с манифестом '{manifest_role}'")
        if base_name is not None and str(state_name).strip() != base_name:
            problems.append(f"{where}: имя базы '{state_name}' не совпадает с шапкой '{base_name}'")
        if base_role is not None and str(state_role).lower() != base_role:
            problems.append(f"{where}: роль базы '{state_role}' не совпадает с шапкой '{base_role}'")
    if not isinstance(data.get("entities"), list) or not data["entities"]:
        problems.append(f"{where}: нужен непустой список entities")
    if not isinstance(data.get("verification"), list):
        problems.append(f"{where}: нужен список verification")
    rollback = data.get("rollback")
    if not isinstance(rollback, dict):
        problems.append(f"{where}: нужен объект rollback")
    else:
        for field in ("explicitKeys", "explicitRefs", "sharedKeys"):
            if not isinstance(rollback.get(field), list):
                problems.append(f"{where}.rollback.{field}: нужен список")


def parse_header(
    header: str,
    base: Path,
    problems: list[str],
    link_only: set[str],
) -> tuple[dict, dict | None, set[str] | None, bool]:
    values: dict[str, str] = {}
    for name in HEADER_FIELDS:
        value = single_field(header, name, "Шапка", problems)
        if value is not None:
            values[name] = value

    base_name: str | None = None
    base_role: str | None = None
    if "База" in values:
        base_match = BASE_RE.match(values["База"].strip())
        if base_match is None:
            problems.append(
                "Шапка.База: ожидается '<непустое имя> (роль: test|stand)' без лишних слов"
            )
        else:
            base_name = base_match.group("name").strip().strip("`\"' ").strip()
            base_role = base_match.group("role").lower()
            if not base_name:
                problems.append("Шапка.База: не указано имя базы")
                base_name = None
    if "Данные" in values and normalize(values["Данные"]) not in DATA_VALUES:
        problems.append("Шапка.Данные: допустимы только 'синтетические' или 'обезличенные'")

    check_links(header, base, "Шапка", problems)

    manifest: dict | None = None
    periods: set[str] | None = None
    not_prepared = False
    fixture_value = values.get("Фикстура")
    if fixture_value is not None:
        marker = FIXTURE_NOT_PREPARED_RE.match(fixture_value.strip())
        if marker is not None:
            if not marker.group(1).strip():
                problems.append("Шапка.Фикстура: в форме 'не подготавливалась (...)' нужна причина")
            else:
                not_prepared = True
        elif fixture_value.strip().lower().startswith("не подготавливалась"):
            problems.append(
                "Шапка.Фикстура: форма без подготовки должна иметь вид 'не подготавливалась (<причина>)'"
            )
        else:
            links = LINK.findall(fixture_value)
            if not links:
                problems.append(
                    "Шапка.Фикстура: нужны ссылки на манифест и состояние фикстуры "
                    "или форма 'не подготавливалась (<причина>)'"
                )
            manifest_data: dict | None = None
            manifest_path: Path | None = None
            state_entries: list[tuple[Path, dict]] = []
            for link in links:
                target_text = link.strip().strip("<>")
                target = (base / target_text).resolve()
                if not target.is_file():
                    continue
                if target.suffix.lower() != ".json":
                    problems.append(
                        f"Шапка.Фикстура: ссылка '{target_text}' не является JSON манифеста или состояния"
                    )
                    continue
                data = load_json(target, "Шапка.Фикстура", problems)
                if data is LOAD_ERROR:
                    continue
                if not isinstance(data, dict):
                    problems.append(f"Шапка.Фикстура: {target_text} должен быть JSON-объектом")
                    continue
                schema = data.get("schema")
                if schema == "1c-fixture/1":
                    if manifest_data is not None:
                        problems.append("Шапка.Фикстура: найдено несколько манифестов фикстуры")
                    else:
                        manifest_data = data
                        manifest_path = target
                elif schema == "1c-fixture-state/1":
                    state_entries.append((target, data))
                else:
                    problems.append(
                        f"Шапка.Фикстура: неизвестная schema '{schema}' в {target_text}; "
                        "ожидается 1c-fixture/1 или 1c-fixture-state/1"
                    )
            if manifest_data is None:
                problems.append("Шапка.Фикстура: не найдена ссылка на манифест фикстуры (schema 1c-fixture/1)")
                manifest_data = None
                manifest_path = None
            if not state_entries:
                problems.append(
                    "Шапка.Фикстура: не найдена ссылка на состояние фикстуры (schema 1c-fixture-state/1)"
                )
            if manifest_data is not None:
                manifest = manifest_data
                fixture_id = manifest.get("fixtureId")
                if not is_text(fixture_id):
                    problems.append("Шапка.Фикстура: в манифесте нет fixtureId")
                manifest_infobase = manifest.get("infobase")
                manifest_name = manifest_role = None
                manifest_role_raw = manifest_infobase.get("role") if isinstance(manifest_infobase, dict) else None
                if (
                    not isinstance(manifest_infobase, dict)
                    or not is_text(manifest_infobase.get("name"))
                    or not isinstance(manifest_role_raw, str)
                    or manifest_role_raw not in {"test", "stand"}
                ):
                    problems.append(
                        "Шапка.Фикстура: в манифесте нет корректных infobase.name и infobase.role "
                        "(role - строка test или stand)"
                    )
                else:
                    manifest_name = manifest_infobase.get("name")
                    manifest_role = manifest_infobase.get("role")
                    if base_name is not None and base_name != str(manifest_name).strip():
                        problems.append(
                            f"Шапка.База: имя '{base_name}' не совпадает с манифестом '{manifest_name}'"
                        )
                    if base_role is not None and base_role != str(manifest_role).lower():
                        problems.append(
                            f"Шапка.База: роль '{base_role}' не совпадает с манифестом '{manifest_role}'"
                        )
                expected_hash = manifest_hash(manifest_path) if manifest_path is not None else None
                for state_path, state_data in state_entries:
                    check_state_file(
                        state_path,
                        state_data,
                        fixture_id,
                        manifest_name,
                        manifest_role,
                        expected_hash,
                        base_name,
                        base_role,
                        problems,
                    )
                manifest_periods: set[str] = set()
                for entity in manifest.get("entities", []) if isinstance(manifest.get("entities"), list) else []:
                    if isinstance(entity, dict) and isinstance(entity.get("period"), str) and entity["period"].strip():
                        manifest_periods.add(entity["period"].strip())
                movements = manifest.get("expectedMovements", [])
                for movement in movements if isinstance(movements, list) else []:
                    if isinstance(movement, dict) and isinstance(movement.get("period"), str) and movement["period"].strip():
                        manifest_periods.add(movement["period"].strip())
                periods = manifest_periods or None
    return values, manifest, periods, not_prepared


def check_scenario_evidence(
    paths: list[Path],
    req_id: str,
    period: str,
    result: str,
    expected_type: str | None,
    expected_key: str | None,
    link_only: set[str],
    problems: list[str],
    where: str,
) -> None:
    for path in paths:
        if path.suffix.lower() != ".json":
            link_only.add(str(path.name))
            continue
        data = load_json(path, where, problems)
        if data is LOAD_ERROR:
            continue
        if not isinstance(data, dict):
            problems.append(f"{where}: JSON-свидетельство должно быть объектом")
            continue
        if data.get("requirementId") != req_id:
            problems.append(
                f"{where}: requirementId свидетельства '{data.get('requirementId')}' не равен '{req_id}'"
            )
        evidence_period = data.get("period")
        if evidence_period != period:
            problems.append(f"{where}: период свидетельства '{evidence_period}' не равен '{period}'")
        action = data.get("action")
        if not isinstance(action, dict):
            problems.append(f"{where}: в свидетельстве нет объекта action")
        else:
            if action.get("executed") is not True:
                problems.append(f"{where}: action.executed не равен true; действие не подтверждено")
            action_type_raw = action.get("type")
            action_type = normalize(action_type_raw) if isinstance(action_type_raw, str) else None
            if action_type not in ACTION_TYPES:
                problems.append(
                    f"{where}: action.type '{action_type_raw}' недопустим; ожидается одно из "
                    + ", ".join(sorted(ACTION_TYPES))
                )
            operation = action.get("operation")
            if not isinstance(operation, str) or not operation.strip():
                problems.append(f"{where}: в action нет строки operation")
            else:
                check_evidence_operation(operation, action_type, expected_type, problems, where)
            action_object = action.get("object")
            if not is_text(action_object):
                problems.append(f"{where}: в action нет непустого строкового object")
            elif expected_key is not None and action_object != expected_key:
                problems.append(
                    f"{where}: action.object '{action_object}' не совпадает с ожидаемым ключом '{expected_key}'"
                )
            action_period = action.get("period")
            if not is_text(action_period):
                problems.append(f"{where}: в action нет непустого period")
            elif action_period != period:
                problems.append(f"{where}: action.period '{action_period}' не равен '{period}'")
        verdict = data.get("verdict")
        verdict_norm = normalize(verdict) if isinstance(verdict, str) else ""
        if verdict_norm in {"passed", "пройден"}:
            evidence_result = "пройден"
        elif verdict_norm in {"failed", "не пройден"}:
            evidence_result = "не пройден"
        else:
            problems.append(f"{where}: неизвестный verdict свидетельства: {verdict!r}")
            continue
        if evidence_result != result:
            problems.append(
                f"{where}: результат протокола '{result}' расходится с verdict свидетельства '{verdict}'"
            )


def check_requirement_block(
    req_id: str,
    block: str,
    base: Path,
    manifest: dict | None,
    expected_periods: set[str] | None,
    link_only: set[str],
    problems: list[str],
) -> str | None:
    structure_matches = list(re.finditer(r"^###\s+Проверка структуры\s*$", block, re.MULTILINE))
    scenario_matches = list(re.finditer(r"^###\s+Сценарный прогон\s*$", block, re.MULTILINE))
    if len(structure_matches) != 1 or len(scenario_matches) != 1:
        problems.append(f"{req_id}: нужны ровно по одному разделу ### Проверка структуры и ### Сценарный прогон")
        return None
    if structure_matches[0].start() > scenario_matches[0].start():
        problems.append(f"{req_id}: проверка структуры должна идти до сценарного прогона")
        return None
    structure = block[structure_matches[0].end():scenario_matches[0].start()]
    scenario = block[scenario_matches[0].end():]

    structure_status_raw = single_field(structure, "Результат", f"{req_id}.Структура", problems)
    meta_errors = single_field(structure, "Ошибки метаданных", f"{req_id}.Структура", problems)
    structure_evidence = check_evidence_field(structure, base, f"{req_id}.Структура", problems, link_only)
    structure_status = normalize(structure_status_raw) if structure_status_raw else ""
    if structure_status_raw and structure_status not in STRUCTURE_STATUSES:
        problems.append(
            f"{req_id}.Структура: нераспознанный результат '{structure_status_raw}' "
            "(ожидается 'пройдена' или 'ошибка структуры')"
        )
    if meta_errors is not None:
        meta_norm = normalize(meta_errors)
        if structure_status == "пройдена" and meta_norm != "нет":
            problems.append(
                f"{req_id}.Структура: результат 'пройдена' не согласован с ошибками метаданных '{meta_errors}'"
            )
        if structure_status == "ошибка структуры" and meta_norm in {"", "нет"}:
            problems.append(f"{req_id}.Структура: ошибка структуры без описания ошибки метаданных")

    if structure_status == "ошибка структуры":
        scenario_status_raw = single_field(scenario, "Результат", f"{req_id}.Сценарий", problems)
        single_field(scenario, "Причина", f"{req_id}.Сценарий", problems)
        single_field(scenario, "Не проверено", f"{req_id}.Сценарий", problems)
        scenario_evidence = check_evidence_field(scenario, base, f"{req_id}.Сценарий", problems, link_only)
        if scenario_status_raw is not None and normalize(scenario_status_raw) != "не выполнялся":
            problems.append(
                f"{req_id}.Сценарий: при ошибке структуры результат должен быть 'не выполнялся', "
                f"а не '{scenario_status_raw}'"
            )
        if re.search(r"^####\s+", scenario, re.MULTILINE):
            problems.append(f"{req_id}.Сценарий: при ошибке структуры секции периодов не допускаются")
        structure_targets = {path.resolve() for path in structure_evidence}
        scenario_targets = {path.resolve() for path in scenario_evidence}
        if structure_targets and scenario_targets and structure_targets == scenario_targets:
            problems.append(f"{req_id}.Сценарий: нужно отдельное свидетельство сценарного раздела")
        return structure_status

    if structure_status != "пройдена":
        return structure_status or None

    period_blocks: list[tuple[str, str]] = []
    lines = scenario.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("#### "):
            match = PERIOD_HEADING.match(line)
            if not match:
                problems.append(
                    f"{req_id}.Сценарий: заголовок периода должен иметь вид '#### Период YYYY-MM': {line}"
                )
                index += 1
                continue
            period = match.group(1)
            body_lines: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].startswith("#### ") and not lines[index].startswith("### "):
                body_lines.append(lines[index])
                index += 1
            period_blocks.append((period, "\n".join(body_lines)))
            continue
        index += 1
    if not period_blocks:
        problems.append(f"{req_id}: после пройденной структуры нет сценарного прогона по периодам")
        return structure_status
    seen_periods: list[str] = []
    for period, body in period_blocks:
        if period in seen_periods:
            problems.append(f"{req_id}: период {period} повторяется")
        seen_periods.append(period)
        where = f"{req_id}.{period}"
        values: dict[str, str] = {}
        for field in SCENARIO_FIELDS:
            value = single_field(body, field, where, problems)
            if value is not None:
                values[field] = value
        result_raw = values.get("Результат")
        result = normalize(result_raw) if result_raw else ""
        if result_raw and result not in SCENARIO_STATUSES:
            problems.append(
                f"{where}: нераспознанный результат сценария '{result_raw}' (ожидается 'пройден' или 'не пройден')"
            )
        state_text = values.get("Исходное состояние", "")
        if state_text and not LINK.findall(state_text):
            problems.append(f"{where}.Исходное состояние: нужна ссылка на свидетельство состояния")
        expected_type, expected_key, expectation_problems = expectation_for(manifest, req_id, period)
        problems.extend(f"{where}: {item}" for item in expectation_problems)
        protocol_action = values.get("Действие", "")
        if protocol_action and expected_type is not None and expected_key is not None:
            check_protocol_action(protocol_action, expected_type, expected_key, period, problems, where)
        check_links(body, base, where, problems)
        if "Свидетельства" in values:
            evidence_paths = check_evidence_field(body, base, where, problems, link_only)
            if result in SCENARIO_STATUSES:
                check_scenario_evidence(
                    evidence_paths,
                    req_id,
                    period,
                    result,
                    expected_type,
                    expected_key,
                    link_only,
                    problems,
                    where,
                )
    if expected_periods is not None:
        actual = set(seen_periods)
        missing = sorted(expected_periods - actual)
        extra = sorted(actual - expected_periods)
        if missing:
            problems.append(f"{req_id}: в протоколе нет периодов из фикстуры: " + ", ".join(missing))
        if extra:
            problems.append(f"{req_id}: периоды протокола отсутствуют в фикстуре: " + ", ".join(extra))
    return structure_status


def check_protocol(text: str, protocol_path: Path, requirements: set[str] | None) -> tuple[list[str], set[str]]:
    problems: list[str] = []
    link_only: set[str] = set()
    base = protocol_path.parent
    matches = list(REQ_HEADING.finditer(text))
    if not matches:
        return ["нет ни одного раздела требования ## REQ-NN"], link_only
    header = text[:matches[0].start()]
    values, manifest, expected_periods, not_prepared = parse_header(header, base, problems, link_only)

    ids: list[str] = []
    statuses: list[str | None] = []
    for index, match in enumerate(matches):
        req_id = match.group(1)
        ids.append(req_id)
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]
        statuses.append(
            check_requirement_block(req_id, block, base, manifest, expected_periods, link_only, problems)
        )

    if not_prepared and (not statuses or any(status != "ошибка структуры" for status in statuses)):
        problems.append(
            "Шапка.Фикстура: форма 'не подготавливалась (<причина>)' допустима только при ошибке "
            "структуры и блокированном сценарном прогоне"
        )

    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    if duplicates:
        problems.append("повторяющиеся ID требований: " + ", ".join(duplicates))
    if requirements is not None:
        missing = sorted(requirements - set(ids))
        extra = sorted(set(ids) - requirements)
        if missing:
            problems.append("в протоколе нет требований: " + ", ".join(missing))
        if extra:
            problems.append("в протоколе есть неизвестные требования: " + ", ".join(extra))
    if manifest is not None and isinstance(manifest.get("requirementIds"), list):
        manifest_ids = {item for item in manifest["requirementIds"] if isinstance(item, str)}
        unknown = sorted(set(ids) - manifest_ids)
        if unknown:
            problems.append("в протоколе есть требования, отсутствующие в манифесте: " + ", ".join(unknown))
    return problems, link_only


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Проверка протокола приемки 1c-acceptance-record")
    parser.add_argument("--protocol", required=True, help="путь к markdown-протоколу")
    parser.add_argument("--requirements", help="файл с ID требований (REQ-NN)")
    args = parser.parse_args(argv[1:])
    path = Path(args.protocol)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"Не читается протокол {path}: {exc}", file=sys.stderr)
        return 2
    requirements: set[str] | None = None
    if args.requirements:
        try:
            requirements = set(REQ_ID.findall(Path(args.requirements).read_text(encoding="utf-8-sig")))
        except OSError as exc:
            print(f"Не читается файл требований {args.requirements}: {exc}", file=sys.stderr)
            return 2
        if not requirements:
            print(f"В {args.requirements} не найдено ни одного REQ-NN", file=sys.stderr)
            return 2
    problems, link_only = check_protocol(text, path, requirements)
    if link_only:
        print(
            "Проверены только ссылки и наличие файлов (без разбора содержимого): "
            + ", ".join(sorted(link_only))
        )
    if problems:
        print(f"Найдено проблем: {len(problems)}")
        for problem in problems:
            print(f"- {problem}")
        return 1
    print(f"OK: протокол {path.name} корректен")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv))
