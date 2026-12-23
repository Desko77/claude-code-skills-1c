"""Run BSL Language Server on an isolated UTF-8 snapshot or compare two reports."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote

DEFAULT_CONFIG = Path.home() / '.config/1c-bsl-check/config.json'
PROFILE = '1c-bsl-check/2:analyze-json-explicit-defaults'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_fields(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'повтор поля JSON')
    return obj


def read_json(path):
    value = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_fields)
    require(isinstance(value, dict) and 'error' not in value and 'errors' not in value
            and value.get('success', True) is True and value.get('status', 'checked') == 'checked',
            f'ошибочный JSON: {path.name}')
    return value


def dependencies(args):
    config = {}
    if args.config or not (args.java and args.jar):
        config = read_json(args.config or DEFAULT_CONFIG)
    for key in ('java', 'jar'):
        value = getattr(args, key) or config.get(key)
        require(isinstance(value, str) and Path(value).is_absolute() and Path(value).is_file(),
                f'нужен абсолютный путь к файлу {key} (--{key})')
        yield Path(value)


def digest(path):
    result = sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def outside_edt(directory):
    require(not any((directory / marker).exists() for marker in ('DT-INF', '.project', 'src/Configuration/Configuration.mdo')),
            'возможный проект EDT: используйте AI-EDT')


def modules(path):
    require(not path.is_symlink() and path.resolve() == path, f'ссылка в источнике: {path}')
    if path.is_dir():
        outside_edt(path)
        for child in sorted(path.iterdir()):
            yield from modules(child)
    elif path.suffix.lower() == '.bsl' and path.is_file():
        yield path


def snapshot(source, root):
    source = source.resolve(strict=True)
    for parent in source.parents:
        outside_edt(parent)
    base = source if source.is_dir() else source.parent
    require(not root.is_relative_to(base) or source.is_file(), 'выберите более узкий каталог')
    files = {}
    for path in modules(source):
        name = path.relative_to(base).as_posix()
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = path.read_bytes()
        data.decode('utf-8-sig')
        dest.write_bytes(data)
        files[name] = sha256(data).hexdigest()
    require(files, 'нет файлов .bsl')
    return files


def diagnostic_list(items):
    require(isinstance(items, list), 'нет списка diagnostics')
    for item in items:
        require(isinstance(item, dict) and all(isinstance(item.get(k), str) and item[k].strip()
                for k in ('code', 'severity', 'message')), 'ошибка в диагностике')
        require(item['severity'] in ('Error', 'Warning', 'Information', 'Hint'), 'неизвестная severity')
        coords = [item['range'][end][key] for end in ('start', 'end') for key in ('line', 'character')]
        require(all(type(v) is int and v >= 0 for v in coords) and coords[:2] <= coords[2:],
                'неверный диапазон диагностики')
    return items


def parse_result(raw, root, files):
    require(Path(raw['sourceDir']) == root and isinstance(raw['fileinfos'], list), 'неверный источник отчета')
    expected = {unquote((root / name).as_uri()): name for name in files}
    result = {}
    for info in raw['fileinfos']:
        require(isinstance(info, dict) and 'error' not in info and 'errors' not in info
                and info.get('success', True) is True and 'status' not in info
                and isinstance(info.get('path'), str), 'ошибка анализа файла')
        name = expected.pop(unquote(info['path']), None)
        require(name is not None, 'чужой или повторный файл в отчете')
        result[name] = diagnostic_list(info['diagnostics'])
    require(not expected, 'не все файлы проверены')
    return result


def analyze_bsl_source(args):
    output = args.output.absolute()
    require(output.suffix.lower() == '.json' and not output.exists() and not output.is_symlink(),
            'задайте новый путь .json, существующий файл не заменяется')
    for parent in output.resolve().parents:
        outside_edt(parent)
    java, jar = dependencies(args)
    with tempfile.TemporaryDirectory(prefix='bsl-check-') as tmp:
        work = Path(tmp).resolve()
        root = work / 'src'
        files = snapshot(args.source, root)
        mode = 'file' if args.source.is_file() else 'package'
        report = {'profile': PROFILE, 'mode': mode, 'java': digest(java), 'jar': digest(jar), 'files': files}
        # BSL LS 1.0 merges the home profile even with an explicit empty config.
        settings = work / 'defaults.json'
        settings.write_text('{}', encoding='utf-8')
        command = [str(java), f'-Duser.home={work}', '-jar', str(jar), '--analyze', '--srcDir', str(root),
                   '--config', str(settings), '--reporter', 'json', '--outputDir', str(work)]
        proc = subprocess.run(command, cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=600)
        require(proc.returncode == 0, f'BSL Language Server: код выхода {proc.returncode}')
        report['diagnostics'] = parse_result(read_json(work / 'bsl-json.json'), root, files)
    report['count'] = sum(map(len, report['diagnostics'].values()))
    report['status'] = 'checked'
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return {'status': 'checked', 'count': report['count'], 'output': str(output)}


def load_report(path):
    report = read_json(path)
    files = report['files']
    require(report['status'] == 'checked' and report['profile'] == PROFILE
            and report['mode'] in ('file', 'package') and isinstance(files, dict) and files
            and isinstance(report['diagnostics'], dict) and files.keys() == report['diagnostics'].keys()
            and all(name.lower().endswith('.bsl') for name in files)
            and all(re.fullmatch('[a-f0-9]{64}', value) for value in (report['jar'], report['java'], *files.values())),
            f'неверный формат отчета: {path.name}')
    items = [dict(d, file=name) for name in sorted(files)
             for d in diagnostic_list(report['diagnostics'][name])]
    require(type(report['count']) is int and report['count'] == len(items), 'неверное число диагностик')
    return (report['mode'], report['java'], report['jar'], files.keys()), items


def key(item):
    return tuple(item[k] for k in ('file', 'code', 'message', 'severity'))


def partition(items, baseline):
    counts = Counter(map(key, baseline))
    unmatched, matched = [], []
    for item in items:
        signature = key(item)
        if counts[signature]:
            counts[signature] -= 1
            matched.append(item)
        else:
            unmatched.append(item)
    return unmatched, matched


def compare_bsl_reports(before, after):
    scope, old = load_report(before)
    current, new = load_report(after)
    require(scope == current, 'разные файлы, режим или анализатор')
    added, remaining = partition(new, old)
    resolved, _ = partition(old, new)
    return {'new': added, 'resolved': resolved, 'remaining': remaining}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--source', type=Path)
    mode.add_argument('--compare', nargs=2, type=Path, metavar=('BEFORE', 'AFTER'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--java')
    parser.add_argument('--jar')
    parser.add_argument('--config', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.compare:
            require(not (args.output or args.java or args.jar or args.config), '--compare принимает только два отчета')
            result = compare_bsl_reports(*args.compare)
        else:
            require(args.output, 'укажите --output')
            result = analyze_bsl_source(args)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f'Не проверено: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
