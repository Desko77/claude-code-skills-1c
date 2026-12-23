#!/usr/bin/env node
// Внешние публичные идентификаторы: в наших исходниках не должно встречаться имён
// чужих проектов. Список лежит ВНЕ репозитория - копия внутри была бы ровно той утечкой,
// которую гард ищет, поэтому в исходник попадает только путь к нему.
//
// Задайте SKILLS_INTERNAL_DIR, чтобы загрузить guards/external-identifiers.json.
// Отсутствие настройки или файла видно как пропуск, а не как успешное сканирование.
//
// Сравнение регистрозависимое и по целому идентификатору: границы - не латинская буква,
// не цифра и не подчёркивание. Подстрочный поиск без учёта регистра давал бы ложные
// совпадения (inspection внутри имени с Nspection), а сравнение без учёта регистра
// смешивало бы варианты одного названия, различающиеся только регистром.
//
// Что сканируется: каталоги skills, rules, docs, commands, agents, .github и корневые
// README.md, CHANGELOG.md, AGENTS.md, CLAUDE.md. Каталоги на точку пропускаются все,
// кроме .github; clones - тоже. Текстовые файлы больше 1 МБ не читаются.
//
// Запуск:  node tests/skills/check-external-identifiers.mjs [--self-test]
// Выход 1 при находках, 0 при чистом дереве и при пропуске.
import { readFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, extname, join, relative, resolve, sep } from 'node:path';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const INTERNAL = process.env.SKILLS_INTERNAL_DIR?.trim();
const LIST = INTERNAL ? join(INTERNAL, 'guards', 'external-identifiers.json') : null;

const DIRS = ['skills', 'rules', 'docs', 'commands', 'agents', '.github'];
const ROOT_FILES = ['README.md', 'CHANGELOG.md', 'AGENTS.md', 'CLAUDE.md'];
const EXTENSIONS = new Set(['.md', '.mdc', '.json', '.py', '.ps1', '.mjs', '.yml', '.yaml', '.txt']);
const MAX_SIZE = 1024 * 1024;

const selfTestMode = process.argv.includes('--self-test');

// Границы имени заданы явно: \b при подчёркивании не сработал бы, а дефис в именах
// встречается, поэтому он тоже не граница. Регулярка регистрозависимая - по умолчанию.
function matcher(id, global = false) {
  const escaped = id.replace(/[.*+?^${}()|[\]\\]/g, (c) => '\\' + c);
  return new RegExp('(?<![A-Za-z0-9_])' + escaped + '(?![A-Za-z0-9_])', global ? 'g' : '');
}

// Каталог на точку пропускается целиком, кроме .github: там лежат публикуемые
// материалы, которые тоже подпадают под проверку.
function skipDir(name) {
  if (name === 'clones') return true;
  return name.startsWith('.') && name !== '.github';
}

function collectFiles(dir, into) {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return;
  }
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (skipDir(entry.name)) continue;
      collectFiles(full, into);
    } else if (entry.isFile()) {
      if (!EXTENSIONS.has(extname(entry.name).toLowerCase())) continue;
      if (statSync(full).size > MAX_SIZE) continue;
      into.push(full);
    }
  }
}

function targetFiles() {
  const files = [];
  for (const dir of DIRS) {
    const full = join(ROOT, dir);
    if (existsSync(full) && statSync(full).isDirectory()) collectFiles(full, files);
  }
  for (const name of ROOT_FILES) {
    const full = join(ROOT, name);
    if (existsSync(full) && statSync(full).isFile()) files.push(full);
  }
  return files;
}

function loadList() {
  if (!LIST || !existsSync(LIST)) {
    console.log(LIST ? 'ПРОПУСК - список внешних идентификаторов не найден'
      : 'ПРОПУСК - SKILLS_INTERNAL_DIR не задана');
    process.exit(0);
  }
  let parsed;
  try {
    parsed = JSON.parse(readFileSync(LIST, 'utf8').replace(/^\uFEFF/, ''));
  } catch (err) {
    console.error(`ERROR: список ${LIST} не разобран: ${err.message}`);
    process.exit(1);
  }
  if (!Array.isArray(parsed.entries) || parsed.entries.length === 0) {
    console.error(`ERROR: в списке ${LIST} нет записей entries`);
    process.exit(1);
  }
  const ids = parsed.entries.map((entry) => entry.id).filter((id) => typeof id === 'string' && id !== '');
  if (ids.length !== parsed.entries.length) {
    console.error(`ERROR: в списке ${LIST} есть записи без строкового id`);
    process.exit(1);
  }
  return ids;
}

function selfTest(ids) {
  const id = ids[0];
  const cases = [
    ['имя находится как отдельный токен', () => matcher(id).test(`до ${id} после`)],
    ['слово inspection не считается совпадением', () => !matcher(id).test('inspection')],
    [
      'имя внутри длинного идентификатора не находится',
      () => !matcher(id).test(`prefix${id}suffix`),
    ],
  ];
  let failed = 0;
  for (const [title, run] of cases) {
    const ok = run();
    console.log(`${ok ? 'OK' : 'ПРОВАЛ'}: ${title}`);
    if (!ok) failed++;
  }
  if (failed) {
    console.error(`\nself-test: верных свойств ${cases.length - failed} из ${cases.length}.`);
    process.exit(1);
  }
  console.log(`\nself-test: все ${cases.length} свойства верны.`);
  process.exit(0);
}

const ids = loadList();
if (selfTestMode) selfTest(ids);

const matchers = ids.map((id) => ({ id, re: matcher(id, true) }));

// Находки печатаются как путь:строка: имя. Одинаковое имя дважды на одной строке
// дало бы две неразличимые строки отчета, поэтому на строку оно выводится один раз.
const findings = [];
let checked = 0;

for (const file of targetFiles()) {
  checked++;
  const text = readFileSync(file, 'utf8').replace(/^\uFEFF/, '');
  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i++) {
    for (const { id, re } of matchers) {
      re.lastIndex = 0;
      if (!re.test(lines[i])) continue;
      findings.push(`${relative(ROOT, file).split(sep).join('/')}:${i + 1}: ${id}`);
    }
  }
}

if (findings.length) {
  for (const finding of findings) console.log(finding);
  console.log(`\nНАЙДЕНО: ${findings.length}`);
  process.exit(1);
}
console.log(`OK - внешние идентификаторы не найдены, проверено файлов: ${checked}`);
