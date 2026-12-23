#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка манифеста фикстуры 1c-fixture-prepare.

Проверяет структуру, типы, уникальность ключей и отборов, ссылки и зависимости, покрытие
требований ожиданиями, периоды и измерения движений. План удаления в манифесте не хранится: он
вычисляется по состоянию запуска. В информационную базу не обращается.

Использование:
  python scripts/check_fixture.py <manifest.json>
Коды возврата: 0 - находок нет, 1 - есть находки, 2 - ошибка запуска.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORBIDDEN_ROLLBACK_FIELDS = {"byName", "byParam", "singleParam", "prefix", "mask"}
MANIFEST_ROLLBACK_FIELDS = {"createdOnly", "sharedKeys", "note"}
ACTION_TYPES = {"posting", "save", "read", "calculation", "other"}
KEY_PREFIX = re.compile(r"^(catalog|doc|document|register|accumulationregister|enum|constant)\.", re.IGNORECASE)
WILDCARDS = ("*", "%", "?")


def is_int(value: object) -> bool:
    return type(value) is int


def is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def check_manifest(payload: object) -> list[str]:
    problems: list[str] = []
    if not isinstance(payload, dict):
        return ["манифест должен быть JSON-объектом"]

    if payload.get("schema") != "1c-fixture/1":
        problems.append("schema: ожидается '1c-fixture/1'")
    if not is_text(payload.get("fixtureId")):
        problems.append("fixtureId: обязательная непустая строка")
    source = payload.get("source")
    if not isinstance(source, str) or source not in {"synthetic", "anonymized"}:
        problems.append("source: ожидается synthetic или anonymized")

    infobase = payload.get("infobase")
    if not isinstance(infobase, dict):
        problems.append("infobase: обязательный объект с name и role")
    else:
        if not is_text(infobase.get("name")):
            problems.append("infobase.name: нужна непустая строка")
        role = infobase.get("role")
        if not isinstance(role, str) or role not in {"test", "stand"}:
            problems.append(f"infobase.role: '{role}' не тестовая база (ожидается строка test или stand)")
        if "expectedConfig" in infobase and not is_text(infobase.get("expectedConfig")):
            problems.append("infobase.expectedConfig: ожидается непустая строка")

    requirements = payload.get("requirementIds")
    requirement_set: set[str] = set()
    if not isinstance(requirements, list) or not requirements or not all(is_text(item) for item in requirements):
        problems.append("requirementIds: нужен непустой список строковых ID требований")
    else:
        for item in requirements:
            if item in requirement_set:
                problems.append(f"requirementIds: повтор ID '{item}'")
            requirement_set.add(item)

    entities = payload.get("entities")
    if not isinstance(entities, list) or not entities:
        problems.append("entities: нужен непустой список объектов")
        entities = []

    keys: dict[str, dict] = {}
    lookups: dict[tuple[str, str, str], str] = {}
    for index, entity in enumerate(entities):
        where = f"entities[{index}]"
        if not isinstance(entity, dict):
            problems.append(f"{where}: ожидается объект")
            continue
        key = entity.get("key")
        if not is_text(key):
            problems.append(f"{where}.key: нужна непустая строка")
            continue
        if key in keys:
            problems.append(f"{where}.key: повтор ключа '{key}'")
            continue
        keys[key] = entity
        if not is_text(entity.get("kind")):
            problems.append(f"{key}.kind: нужна непустая строка")
        lookup = entity.get("lookup")
        if not isinstance(lookup, dict):
            problems.append(f"{key}.lookup: нужен объект с field и value")
        elif not is_text(lookup.get("field")) or lookup.get("value") in (None, "") or not isinstance(
            lookup.get("value"), (str, int, float)
        ) or isinstance(lookup.get("value"), bool):
            problems.append(f"{key}.lookup: нужны непустые field и строковое/числовое value")
        else:
            lookup_key = (str(entity.get("kind", "")), lookup["field"], str(lookup["value"]))
            if lookup_key in lookups:
                problems.append(
                    f"{key}.lookup: отбор {lookup['field']}={lookup['value']} уже занят ключом '{lookups[lookup_key]}'"
                )
            else:
                lookups[lookup_key] = key
        if not isinstance(entity.get("fields", {}), dict):
            problems.append(f"{key}.fields: ожидается объект")
        if "period" in entity and not is_text(entity.get("period")):
            problems.append(f"{key}.period: ожидается непустая строка периода")

    # Ссылки, зависимости и их согласованность.
    for key, entity in keys.items():
        deps = entity.get("dependsOn", [])
        if not isinstance(deps, list):
            problems.append(f"{key}.dependsOn: ожидается список")
            deps = []
        dep_texts: list[str] = []
        for dep in deps:
            if not isinstance(dep, str) or not dep.strip():
                problems.append(f"{key}.dependsOn: элемент должен быть непустой строкой ключа")
                continue
            if dep not in keys:
                problems.append(f"{key}.dependsOn: неизвестный ключ '{dep}'")
            if dep == key:
                problems.append(f"{key}.dependsOn: ссылка на себя")
            dep_texts.append(dep)
        refs = entity.get("refs", {})
        if not isinstance(refs, dict):
            problems.append(f"{key}.refs: ожидается объект поле-ссылка")
            refs = {}
        for field_name, target in refs.items():
            if not is_text(field_name):
                problems.append(f"{key}.refs: имя поля должно быть непустой строкой")
                continue
            if not is_text(target):
                problems.append(f"{key}.refs.{field_name}: ссылка должна быть непустой строкой ключа")
                continue
            if target not in keys:
                problems.append(f"{key}.refs.{field_name}: неизвестный ключ '{target}'")
            if target not in dep_texts:
                problems.append(f"{key}.refs.{field_name}: ссылка '{target}' не отражена в dependsOn")
    cycle = _find_cycle(keys)
    if cycle:
        problems.append("entities: цикл зависимостей: " + " -> ".join(cycle))

    covered_requirements: set[str] = set()
    expected_records = payload.get("expectedRecords")
    if not isinstance(expected_records, list) or not expected_records:
        problems.append("expectedRecords: нужна хотя бы одна ожидаемая запись")
    else:
        for index, record in enumerate(expected_records):
            where = f"expectedRecords[{index}]"
            if not isinstance(record, dict):
                problems.append(f"{where}: ожидается объект")
                continue
            req = record.get("requirementId")
            if not is_text(req):
                problems.append(f"{where}.requirementId: нужен ID требования")
            elif req not in requirement_set:
                problems.append(f"{where}.requirementId: неизвестный ID требования '{req}'")
            else:
                covered_requirements.add(req)
            if not is_text(record.get("key")) or record.get("key") not in keys:
                problems.append(f"{where}.key: неизвестный ключ '{record.get('key')}'")
            count = record.get("count", 1)
            if not is_int(count) or count < 0:
                problems.append(f"{where}.count: ожидается целое >= 0 (не булево)")
            if "fields" in record and not isinstance(record.get("fields"), dict):
                problems.append(f"{where}.fields: ожидается объект")

    expected_movements = payload.get("expectedMovements", [])
    if not isinstance(expected_movements, list):
        problems.append("expectedMovements: ожидается список")
        expected_movements = []
    manifest_periods: set[str] = set()
    for entity in keys.values():
        if is_text(entity.get("period")):
            manifest_periods.add(entity["period"])
    for index, movement in enumerate(expected_movements):
        where = f"expectedMovements[{index}]"
        if not isinstance(movement, dict):
            problems.append(f"{where}: ожидается объект")
            continue
        req = movement.get("requirementId")
        if not is_text(req):
            problems.append(f"{where}.requirementId: нужен ID требования")
        elif req not in requirement_set:
            problems.append(f"{where}.requirementId: неизвестный ID требования '{req}'")
        else:
            covered_requirements.add(req)
        if not is_text(movement.get("register")):
            problems.append(f"{where}.register: нужна непустая строка")
        recorder_key = movement.get("recorderKey")
        if not is_text(recorder_key) or recorder_key not in keys:
            problems.append(f"{where}.recorderKey: неизвестный ключ '{recorder_key}'")
        period = movement.get("period")
        if not is_text(period):
            problems.append(f"{where}.period: нужен непустой период движения")
        else:
            manifest_periods.add(period)
        if not is_text(period):
            pass
        elif is_text(recorder_key) and recorder_key in keys:
            recorder_period = keys[recorder_key].get("period")
            if is_text(recorder_period) and period != recorder_period:
                problems.append(
                    f"{where}.period: '{period}' не совпадает с периодом регистратора '{recorder_period}'"
                )
        if "direction" in movement and not is_text(movement.get("direction")):
            problems.append(f"{where}.direction: ожидается непустая строка")
        count = movement.get("expectedCount")
        if not is_int(count) or count < 0:
            problems.append(f"{where}.expectedCount: ожидается целое >= 0 (не булево)")
        _check_movement_values(movement, where, keys, problems)

    missing_requirements = sorted(requirement_set - covered_requirements)
    if missing_requirements:
        problems.append(
            "requirementIds: нет ожидаемого результата для ID: " + ", ".join(missing_requirements)
        )

    expectations = payload.get("requirementExpectations")
    if not isinstance(expectations, dict):
        problems.append("requirementExpectations: нужен объект ожиданий по ID требований")
    else:
        unknown_ids = sorted(key for key in expectations if not is_text(key) or key not in requirement_set)
        if unknown_ids:
            problems.append("requirementExpectations: неизвестные ID: " + ", ".join(str(k) for k in unknown_ids))
        missing_ids = sorted(requirement_set - {key for key in expectations if isinstance(key, str)})
        if missing_ids:
            problems.append("requirementExpectations: нет ожиданий для ID: " + ", ".join(missing_ids))
        for req_id, expectation in expectations.items():
            if not is_text(req_id) or req_id not in requirement_set:
                continue
            where = f"requirementExpectations.{req_id}"
            if not isinstance(expectation, dict):
                problems.append(f"{where}: ожидается объект")
                continue
            action_type = expectation.get("actionType")
            if not isinstance(action_type, str) or action_type not in ACTION_TYPES:
                problems.append(
                    f"{where}.actionType: ожидается строка из " + ", ".join(sorted(ACTION_TYPES))
                )
            objects = expectation.get("objectsByPeriod")
            if not isinstance(objects, dict) or not objects:
                problems.append(f"{where}.objectsByPeriod: нужен непустой объект период-ключ")
                continue
            object_periods: set[str] = set()
            for period, object_key in objects.items():
                if not is_text(period):
                    problems.append(f"{where}.objectsByPeriod: период должен быть непустой строкой")
                    continue
                object_periods.add(period)
                if not is_text(object_key) or object_key not in keys:
                    problems.append(f"{where}.objectsByPeriod.{period}: неизвестный ключ '{object_key}'")
                    continue
                entity_period = keys[object_key].get("period")
                if is_text(entity_period) and entity_period != period:
                    problems.append(
                        f"{where}.objectsByPeriod.{period}: ключ '{object_key}' относится к периоду '{entity_period}'"
                    )
            if manifest_periods:
                missing_periods = sorted(manifest_periods - object_periods)
                extra_periods = sorted(object_periods - manifest_periods)
                if missing_periods:
                    problems.append(
                        f"{where}.objectsByPeriod: нет ожидаемого ключа для периодов: "
                        + ", ".join(missing_periods)
                    )
                if extra_periods:
                    problems.append(
                        f"{where}.objectsByPeriod: периоды вне манифеста: " + ", ".join(extra_periods)
                    )

    rollback = payload.get("rollback")
    if not isinstance(rollback, dict):
        problems.append("rollback: обязательный объект политики отката")
    else:
        for forbidden in FORBIDDEN_ROLLBACK_FIELDS:
            if forbidden in rollback and rollback.get(forbidden):
                problems.append(f"rollback.{forbidden}: откат по одному имени/маске запрещен")
        for removal_plan_field in ("explicitKeys", "explicitRefs"):
            if removal_plan_field in rollback:
                problems.append(
                    f"rollback.{removal_plan_field}: план удаления хранится в fixture-state.json запуска, "
                    "а не в манифесте"
                )
        unknown_fields = set(rollback) - MANIFEST_ROLLBACK_FIELDS - FORBIDDEN_ROLLBACK_FIELDS - {
            "explicitKeys", "explicitRefs"
        }
        if unknown_fields:
            problems.append("rollback: неизвестные поля: " + ", ".join(sorted(unknown_fields)))
        if rollback.get("createdOnly") is not True:
            problems.append("rollback.createdOnly: должен быть true")
        shared = rollback.get("sharedKeys", [])
        if not isinstance(shared, list):
            problems.append("rollback.sharedKeys: ожидается список")
        else:
            for key in shared:
                if not is_text(key) or key not in keys:
                    problems.append(f"rollback.sharedKeys: неизвестный ключ '{key}'")
                elif any(symbol in key for symbol in WILDCARDS):
                    problems.append(f"rollback.sharedKeys: маска или шаблон '{key}' запрещены")
        if "note" in rollback and not is_text(rollback.get("note")):
            problems.append("rollback.note: ожидается непустая строка")
    return problems


def _check_movement_values(
    movement: dict, where: str, keys: dict[str, dict], problems: list[str]
) -> None:
    dimensions = movement.get("dimensions")
    if dimensions is not None:
        if not isinstance(dimensions, dict):
            problems.append(f"{where}.dimensions: ожидается объект")
        else:
            for name, value in dimensions.items():
                if not is_text(name):
                    problems.append(f"{where}.dimensions: имя измерения должно быть непустой строкой")
                    continue
                _check_reference_value(value, f"{where}.dimensions.{name}", keys, problems)
    resources = movement.get("resources")
    if resources is not None:
        if not isinstance(resources, dict):
            problems.append(f"{where}.resources: ожидается объект")
        else:
            for name, value in resources.items():
                if not is_text(name):
                    problems.append(f"{where}.resources: имя ресурса должно быть непустой строкой")
                elif isinstance(value, (dict, list)) or value is None:
                    problems.append(f"{where}.resources.{name}: ожидается скалярное значение")


def _check_reference_value(
    value: object, where: str, keys: dict[str, dict], problems: list[str]
) -> None:
    if isinstance(value, dict):
        ref = value.get("ref")
        if set(value) != {"ref"} or not is_text(ref):
            problems.append(f"{where}: объект ссылки должен иметь вид {{\"ref\": \"<ключ>\"}}")
        elif ref not in keys:
            problems.append(f"{where}: неизвестный ключ ссылки '{ref}'")
        return
    if isinstance(value, list):
        problems.append(f"{where}: списки в измерении не поддерживаются")
        return
    if isinstance(value, str):
        if value in keys:
            return
        if KEY_PREFIX.match(value):
            problems.append(f"{where}: неизвестный ключ '{value}'")
            return
        if any(symbol in value for symbol in WILDCARDS) and len(value) > 1:
            problems.append(f"{where}: шаблон '{value}' не является допустимым значением измерения")


def _find_cycle(keys: dict[str, dict]) -> list[str]:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str]:
        state[node] = 1
        stack.append(node)
        deps = keys[node].get("dependsOn", [])
        if isinstance(deps, list):
            for dep in deps:
                if not isinstance(dep, str) or dep not in keys:
                    continue
                if state.get(dep) == 1:
                    start = stack.index(dep)
                    return stack[start:] + [dep]
                if not state.get(dep):
                    found = visit(dep)
                    if found:
                        return found
        stack.pop()
        state[node] = 2
        return []

    for node in keys:
        if not state.get(node):
            found = visit(node)
            if found:
                return found
    return []


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Использование: python check_fixture.py <manifest.json>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Не читается манифест {path}: {exc}", file=sys.stderr)
        return 2
    problems = check_manifest(payload)
    if problems:
        print(f"Найдено проблем: {len(problems)}")
        for problem in problems:
            print(f"- {problem}")
        return 1
    print(f"OK: манифест {path.name} корректен, сущностей {len(payload['entities'])}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv))
