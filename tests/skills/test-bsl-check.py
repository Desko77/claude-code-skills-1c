"""Технические проверки CLI. Java для них не нужна."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / 'skills/1c-bsl-check/scripts'
sys.path.insert(0, str(SCRIPTS))


def diagnostic(line, code='UnusedLocalVariable'):
    pos = {'line': line, 'character': 0}
    return {'code': code, 'message': 'Сообщение', 'severity': 'Warning',
            'range': {'start': pos, 'end': pos}}


class Check(unittest.TestCase):
    def setUp(self):
        self.assertTrue((SCRIPTS / 'check_bsl.py').is_file(), 'Нет CLI проверки BSL')
        import check_bsl
        self.main = check_bsl.main
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.package = self.base / 'пакет с пробелами'
        self.package.mkdir()
        self.module = self.package / 'Тест 1.bsl'
        self.module.write_text('А = 1;\n' * 12, encoding='utf-8')
        self.out = self.base / 'before.json'
        self.jar = self.base / 'server.jar'
        self.jar.write_bytes(b'v1')
        self.config = self.base / 'config.json'
        self.config.write_text(json.dumps({'java': sys.executable, 'jar': str(self.jar)}))
        self.args = ['--source', self.module, '--output', self.out, '--config', self.config]
        self.items = []
        self.fault = None

    def analyzer(self, command, **kwargs):
        root = Path(command[command.index('--srcDir') + 1])
        target = Path(command[command.index('--outputDir') + 1]) / 'bsl-json.json'
        self.assertFalse(target.exists())
        infos = [{'path': f.as_uri(), 'diagnostics': self.items} for f in root.rglob('*.bsl')]
        report = {'sourceDir': str(root), 'fileinfos': infos}
        if self.fault == 'missing':
            return subprocess.CompletedProcess(command, 0)
        if self.fault == 'foreign':
            infos[0]['path'] = self.module.as_uri()
        if self.fault == 'partial':
            infos.pop()
        if self.fault == 'error':
            report['error'] = 'failed'
        if self.fault == 'status':
            report['status'] = 'failed'
        if self.fault == 'file_failure':
            infos[0]['success'] = False
        if self.fault == 'bad_path':
            infos[0]['path'] = None
        target.write_text('{' if self.fault == 'invalid' else json.dumps(report))
        return subprocess.CompletedProcess(command, 3 if self.fault == 'exit' else 0)

    def invoke(self, args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('subprocess.run', self.analyzer), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = self.main(list(map(str, args)))
        self.assertEqual(expected, result, stderr.getvalue())
        if expected:
            self.assertIn('не проверено', stderr.getvalue().lower())
            self.assertNotIn('"checked"', stdout.getvalue())
        else:
            return json.loads(stdout.getvalue())

    def test_analyzer_uses_explicit_default_settings(self):
        def check_settings(command, **kwargs):
            self.assertIn('--config', command)
            settings = Path(command[command.index('--config') + 1])
            self.assertEqual(kwargs['cwd'], settings.parent)
            self.assertIn(f'-Duser.home={settings.parent}', command[1:command.index('-jar')])
            self.assertEqual({}, json.loads(settings.read_text(encoding='utf-8')))
            return self.analyzer(command, **kwargs)

        with patch('subprocess.run', check_settings), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, self.main(list(map(str, self.args))))

    def test_reject_report_with_implicit_home_settings(self):
        self.invoke(self.args)
        old = json.loads(self.out.read_text(encoding='utf-8'))
        old['profile'] = '1c-bsl-check/1:analyze-json-defaults'
        legacy = self.base / 'legacy.json'
        legacy.write_text(json.dumps(old), encoding='utf-8')
        self.invoke(['--compare', legacy, self.out], 2)

    def test_isolated_file_and_package(self):
        (self.package / 'other.bsl').write_text('// other')
        self.assertEqual(0, self.invoke(self.args)['count'])
        self.assertEqual([self.module.name], list(json.loads(self.out.read_text(encoding='utf-8'))['files']))
        self.items = [diagnostic(1)]
        result = self.invoke(['--source', self.package, '--output', self.base / 'all.json',
                              '--java', sys.executable, '--jar', self.jar])
        self.assertEqual(2, result['count'])

    def test_bad_reports_do_not_pass(self):
        for fault in ['exit', 'missing', 'invalid', 'error', 'foreign', 'partial']:
            with self.subTest(fault=fault):
                self.fault = fault
                self.invoke(self.args, 2)
                self.assertFalse(self.out.exists())
        self.fault = None
        self.items = [{'message': 'bad'}]
        self.invoke(self.args, 2)

    def test_explicit_report_failures(self):
        for fault in ['status', 'file_failure', 'bad_path']:
            with self.subTest(fault=fault):
                self.fault = fault
                self.invoke(self.args + ['--output', self.base / (fault + '.json')], 2)

    def test_no_reuse_or_overwrite(self):
        self.out.write_text('old')
        self.invoke(self.args, 2)
        self.assertEqual('old', self.out.read_text())

    def test_missing_dependency_or_edt(self):
        with patch('subprocess.run', side_effect=AssertionError('unexpected launch')):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, self.main(list(map(str, self.args + ['--java', 'java']))))
                (self.package / 'DT-INF').mkdir()
                self.assertEqual(2, self.main(list(map(str, self.args))))

    def test_delta_preserves_multiplicity_and_ignores_line_shifts(self):
        self.items = [diagnostic(0), diagnostic(1), diagnostic(2, 'Fixed')]
        self.invoke(self.args)
        self.module.write_text('// moved\n' + self.module.read_text(encoding='utf-8'), encoding='utf-8')
        self.items = [diagnostic(3), diagnostic(4), diagnostic(6), diagnostic(9, 'New')]
        after = self.base / 'after.json'
        self.invoke(self.args + ['--output', after])
        delta = self.invoke(['--compare', self.out, after])
        self.assertEqual(['UnusedLocalVariable', 'New'], [d['code'] for d in delta['new']])
        self.assertEqual(['Fixed'], [d['code'] for d in delta['resolved']])
        self.assertEqual(2, len(delta['remaining']))

    def test_missing_malformed_or_incompatible_baseline(self):
        self.invoke(self.args)
        after = self.base / 'after.json'
        compare = ['--compare', self.out, after]
        self.invoke(compare, 2)
        self.jar.write_bytes(b'v2')
        self.invoke(self.args + ['--output', after])
        self.invoke(compare, 2)
        after.write_text('{}')
        self.invoke(compare, 2)

    def test_powershell_propagates_comparison_error(self):
        wrapper = SCRIPTS / 'check-bsl.ps1'
        self.assertTrue(wrapper.exists())
        proc = subprocess.run(['pwsh', '-NoProfile', '-File', wrapper, '-Compare', self.out, self.base / 'missing.json'],
                              capture_output=True)
        self.assertEqual(2, proc.returncode, proc.stderr)


if __name__ == '__main__':
    unittest.main()
