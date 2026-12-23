#!/usr/bin/env node
// Каталог фасадов AI-EDT разложен по пяти файлам. Инварианты:
//   1. Множество заголовков h3 по пяти файлам равно базовой линии, без дублей и потерь.
//   2. Каждый из пяти файлов не больше 30720 байт.
//   3. Сумма Markdown в skills/ai-edt-tools не больше 321985 байт.
//      Порог - это +10% к базовым 292714. Перенос в пять файлов добавляет заголовок
//      и строку-указатель на каждый файл, поэтому разовый прирост около 22,5 КБ законен.
//      Дальнейший рост сверх +10% запрещен.
//   4. Ссылки references/<файл>.md из SKILL.md, rules/mcp-tool-priority.md и
//      rules/edt-thick-client-monopoly.md разрешаются в существующий файл.
//   5. Файла references/facades.md нет, и ссылок на него нет.
// Выход 1 при расхождении. Запуск: node tests/skills/check-ai-edt-facades.mjs [--list]
import { spawnSync } from 'node:child_process';
import { readFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const REF = join(ROOT, 'skills', 'ai-edt-tools', 'references');
const SKILL = join(ROOT, 'skills', 'ai-edt-tools');
const FILE_LIMIT = 30720;
const CORPUS_LIMIT = 321985;

const FILES = [
  'facades-workspace-and-git.md',
  'facades-infobase-health-and-reference.md',
  'facades-code-debug-diagnostics.md',
  'facades-metadata-and-dcs.md',
  'facades-artifacts-and-support.md',
];

const LINK_SOURCES = [
  'skills/ai-edt-tools/SKILL.md',
  'rules/mcp-tool-priority.md',
  'rules/edt-thick-client-monopoly.md',
];

const listMode = process.argv.includes('--list');

function fail(message) {
  console.error(message);
  process.exitCode = 1;
}

function headings(file) {
  return readFileSync(join(REF, file), 'utf8')
    .split(/\r?\n/)
    .filter((line) => line.startsWith('### '))
    .map((line) => line.slice(4));
}

if (listMode) {
  for (const file of FILES) console.log(file);
  process.exit(0);
}

const baselineByFile = JSON.parse(readFileSync(join(ROOT, 'tests', 'skills', 'facades-h3-baseline.json'), 'utf8'));
const baseline = Object.values(baselineByFile).flat();
const found = [];
for (const file of FILES) {
  const path = join(REF, file);
  if (!existsSync(path)) {
    fail(`НЕТ ФАЙЛА: skills/ai-edt-tools/references/${file}`);
    continue;
  }
  const size = statSync(path).size;
  if (size > FILE_LIMIT) fail(`${file}: ${size} байт, лимит ${FILE_LIMIT}`);
  found.push(...headings(file));
}

const counts = new Map();
for (const title of found) counts.set(title, (counts.get(title) || 0) + 1);
const dupes = [...counts].filter(([, n]) => n > 1).map(([title]) => title);
const missing = baseline.filter((title) => !counts.has(title));
const extra = [...counts.keys()].filter((title) => !baseline.includes(title));
if (dupes.length) fail(`дубли h3: ${dupes.join(' | ')}`);
if (missing.length) fail(`нет h3 из базовой линии: ${missing.join(' | ')}`);
if (extra.length) fail(`h3 вне базовой линии: ${extra.join(' | ')}`);
if (!dupes.length && !missing.length && !extra.length && found.length !== baseline.length) {
  fail(`h3: ${found.length}, базовая линия: ${baseline.length}`);
}

function markdownBytes(dir) {
  let sum = 0;
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    const stat = statSync(path);
    if (stat.isDirectory()) sum += markdownBytes(path);
    else if (name.endsWith('.md')) sum += stat.size;
  }
  return sum;
}

const corpus = markdownBytes(SKILL);
if (corpus > CORPUS_LIMIT) fail(`Markdown skills/ai-edt-tools: ${corpus} байт, лимит ${CORPUS_LIMIT}`);

const linkRe = /references\/([A-Za-z0-9_.-]+\.md)/g;
for (const rel of LINK_SOURCES) {
  const text = readFileSync(join(ROOT, rel), 'utf8');
  const names = new Set();
  for (const match of text.matchAll(linkRe)) names.add(match[1]);
  for (const name of names) {
    const target = join(ROOT, 'skills', 'ai-edt-tools', 'references', name);
    if (!existsSync(target)) fail(`${rel}: references/${name} не найден`);
  }
}

if (existsSync(join(REF, 'facades.md'))) fail('references/facades.md еще существует');

// Репозиторий - отслеживаемые файлы. Игнорируемые worktree (`.claude-wt`) держат чужие
// копии и в этот набор не входят: править их задача не разрешает.
const listed = spawnSync('git', ['grep', '-l', '-F', '-I', 'facades.md', '--', '*.md'], {
  cwd: ROOT,
  encoding: 'utf8',
});
if (listed.error) fail(`git grep не запустился: ${listed.error.message}`);
else if (listed.status > 1) fail(`git grep завершился с кодом ${listed.status}`);
else if (listed.status === 0 && listed.stdout.trim()) {
  fail(`ссылки на facades.md: ${listed.stdout.trim().split(/\r?\n/).join(', ')}`);
}

if (process.exitCode) process.exit(process.exitCode);
console.log(`OK - фасады: ${found.length} h3, Markdown ${corpus} байт, ссылки разрешаются`);
