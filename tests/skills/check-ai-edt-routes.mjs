#!/usr/bin/env node
// Таблица маршрутов AI-EDT покрывает все файлы фасадов ровно по одному разу.
// Каждый файл сохраняет свой набор h3. Запуск: node tests/skills/check-ai-edt-routes.mjs [--update]
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HERE = dirname(fileURLToPath(import.meta.url));
const SKILL = join(HERE, '..', '..', 'skills', 'ai-edt-tools');
const REF = join(SKILL, 'references');
const BASELINE = join(HERE, 'facades-h3-baseline.json');
const facadeName = /^facades-.*\.md$/;

function fail(message) {
  console.error(message);
  process.exitCode = 1;
}

const refs = new Set(readdirSync(REF, { withFileTypes: true })
  .filter((entry) => entry.isFile()).map((entry) => entry.name).sort());
const files = [...refs].filter((file) => facadeName.test(file));
const lines = readFileSync(join(SKILL, 'SKILL.md'), 'utf8').split(/\r?\n/);
const header = lines.findIndex((line) => /^\s*\|\s*Нужно\s*\|\s*Файл\s*\|\s*$/.test(line));
const routes = new Map();
let rowCount = 0;
if (header < 0 || !/^\s*\|\s*:?-+:?\s*\|\s*:?-+:?\s*\|\s*$/.test(lines[header + 1])) {
  fail('SKILL.md: нет таблицы маршрутов «Нужно | Файл»');
} else {
  for (let i = header + 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) {
    rowCount++;
    const cells = lines[i].trim().slice(1).replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/);
    const cell = cells.at(-1).trim();
    const match = cells.length === 2 && /^`references\/([^/`]+\.md)`$/.exec(cell);
    if (!match) {
      fail(`SKILL.md:${i + 1}: неверный файл маршрута: ${cell}`);
      continue;
    }
    const file = match[1];
    if (!refs.has(file)) fail(`SKILL.md:${i + 1}: ${file} не найден в references`);
    if (facadeName.test(file)) routes.set(file, (routes.get(file) || 0) + 1);
  }
}
for (const file of files) {
  if (!routes.has(file)) fail(`SKILL.md: ${file} отсутствует в таблице маршрутов`);
}
for (const [file, count] of routes) {
  if (count > 1) fail(`SKILL.md: ${file} упомянут в таблице маршрутов ${count} раз`);
}
if (process.exitCode) process.exit(1);

const actual = Object.fromEntries(files.map((file) => [file, readFileSync(join(REF, file), 'utf8')
  .split(/\r?\n/).filter((line) => line.startsWith('### ')).map((line) => line.slice(4))]));
const baseline = JSON.parse(readFileSync(BASELINE, 'utf8'));
const update = process.argv.includes('--update');
const changes = [];

function headingCounts(titles) {
  const counts = new Map();
  for (const title of titles) counts.set(title, (counts.get(title) || 0) + 1);
  return counts;
}

if (Array.isArray(baseline)) {
  changes.push('базовая линия: плоский список заменен распределением h3 по файлам');
} else {
  for (const file of new Set([...Object.keys(baseline), ...files])) {
    if (!Object.hasOwn(baseline, file)) changes.push(`${file}: новый файл`);
    if (!Object.hasOwn(actual, file)) changes.push(`${file}: файла больше нет`);
    const before = headingCounts(baseline[file] ?? []);
    const after = headingCounts(actual[file] ?? []);
    for (const title of new Set([...before.keys(), ...after.keys()])) {
      const oldCount = before.get(title) || 0;
      const newCount = after.get(title) || 0;
      if (oldCount !== newCount) {
        changes.push(`${file}: ${newCount > oldCount ? '+' : '-'} h3 ${title} (${oldCount} -> ${newCount})`);
      }
    }
  }
}

if (update) {
  writeFileSync(BASELINE, `${JSON.stringify(actual, null, 2)}\n`);
  if (changes.length) console.log(`Обновлена базовая линия:\n${changes.join('\n')}`);
  else console.log('Распределение h3 не изменилось');
} else if (changes.length) {
  for (const change of changes) fail(change);
  process.exit(1);
}

const h3Count = Object.values(actual).flat().length;
console.log(`OK - маршруты AI-EDT: ${rowCount} строк таблицы, ${files.length} файлов фасадов, ${h3Count} h3`);
