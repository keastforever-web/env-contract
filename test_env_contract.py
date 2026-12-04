import contextlib
import io
import json
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path
from env_contract import check, main, parse


class EnvContractTests(unittest.TestCase):
    def test_text_report_shows_both_duplicate_locations(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            example, actual = Path(directory) / 'example', Path(directory) / 'actual'
            example.write_text('A=', encoding='utf-8')
            actual.write_text('A=private-one\nA=private-two', encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(['--example', str(example), '--env', str(actual)])
            self.assertEqual(code, 1)
            self.assertIn('line 2', output.getvalue())
            self.assertIn('first defined on line 1', output.getvalue())
            self.assertNotIn('private-', output.getvalue())

    def test_duplicate_points_to_original_definition(self):
        result = check('A=', '# comment\nA=first\nA=second\nA=third')
        duplicates = [item for item in result['findings'] if item['kind'] == 'duplicate']
        self.assertEqual([(item['line'], item['first_line']) for item in duplicates], [(3, 2), (4, 2)])

    def test_executable_exit_codes_with_spaced_paths(self):
        with tempfile.TemporaryDirectory(prefix='env contract ', dir=Path(__file__).parent) as directory:
            example, actual = Path(directory) / 'example file', Path(directory) / 'actual file'
            example.write_text('A=', encoding='utf-8')
            actual.write_text('A=private-value', encoding='utf-8')
            command = [sys.executable, str(Path(__file__).with_name('env_contract.py')),
                       '--example', str(example), '--env', str(actual), '--json']
            success = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(success.returncode, 0)
            self.assertTrue(json.loads(success.stdout)['ok'])
            self.assertNotIn('private-value', success.stdout + success.stderr)
            actual.write_text('# no required value', encoding='utf-8')
            failure = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(failure.returncode, 1)
            self.assertFalse(json.loads(failure.stdout)['ok'])
            invalid = subprocess.run(command + ['--optional', 'UNKNOWN'], capture_output=True, text=True)
            self.assertEqual(invalid.returncode, 2)

    def test_nul_in_template_is_rejected(self):
        result = check('A=private\x00value', 'A=yes')
        self.assertFalse(result['ok'])
        self.assertTrue(any(item['kind'] == 'invalid_line' and item['source'] == 'example' for item in result['findings']))
        self.assertNotIn('private', json.dumps(result))

    def test_nul_in_optional_value_cannot_be_ignored(self):
        result = check('A=\nB=', 'A=yes\nB=private\x00value', optional=['B'])
        self.assertFalse(result['ok'])
        self.assertNotIn('private', json.dumps(result))

    def test_nul_in_value_is_rejected_without_disclosure(self):
        result = check('A=', 'A=private\x00value')
        self.assertFalse(result['ok'])
        self.assertIn('invalid_line', [item['kind'] for item in result['findings']])
        self.assertNotIn('private', json.dumps(result))

    def test_hash_without_preceding_space_is_literal(self):
        self.assertTrue(check('A=', 'A=#literal')['ok'])
        self.assertFalse(check('A=', 'A= # comment')['ok'])
        self.assertTrue(check('A=', 'A=value#suffix')['ok'])

    def test_optional_does_not_suppress_malformed_or_duplicate(self):
        for actual in ['A=yes\nB="unterminated', 'A=yes\nB=\nB=']:
            with self.subTest(actual=actual):
                self.assertFalse(check('A=\nB=', actual, optional=['B'])['ok'])

    def test_cli_repeated_optional_keys_and_typo(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            example, actual = Path(directory) / 'example', Path(directory) / 'actual'
            example.write_text('A=\nB=\nC=', encoding='utf-8')
            actual.write_text('A=yes', encoding='utf-8')
            arguments = ['--example', str(example), '--env', str(actual), '--json']
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(arguments + ['--optional', 'B', '--optional', 'C'])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output.getvalue())['ok'])
            error = io.StringIO()
            with contextlib.redirect_stderr(error), self.assertRaises(SystemExit) as caught:
                main(arguments + ['--optional', 'private-typo'])
            self.assertEqual(caught.exception.code, 2)
            self.assertNotIn('private-typo', error.getvalue())

    def test_optional_key_can_be_missing_or_empty(self):
        for actual in ['A=yes', 'A=yes\nB=']:
            self.assertTrue(check('A=\nB=', actual, optional=['B'])['ok'])

    def test_unknown_optional_key_rejected(self):
        with self.assertRaises(ValueError):
            check('A=', 'A=yes', optional=['TYPO'])

    def test_cli_missing_file_has_safe_error(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            output = io.StringIO()
            with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as caught:
                main(['--example', str(Path(directory) / 'private-template')])
            self.assertEqual(caught.exception.code, 2)
            self.assertNotIn(directory, output.getvalue())
            self.assertNotIn('private-template', output.getvalue())

    def test_cli_invalid_utf8_has_safe_error(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            example = Path(directory) / 'example'
            example.write_bytes(b'A=private-value\xff')
            output = io.StringIO()
            with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as caught:
                main(['--example', str(example)])
            self.assertEqual(caught.exception.code, 2)
            self.assertNotIn('private-value', output.getvalue())
            self.assertNotIn(directory, output.getvalue())

    def test_cli_findings_exit_one(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            example, actual = Path(directory) / 'example', Path(directory) / 'actual'
            example.write_text('REQUIRED=', encoding='utf-8')
            actual.write_text('# empty', encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(['--example', str(example), '--env', str(actual), '--json'])
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(output.getvalue())['findings'][0]['kind'], 'missing')

    def test_empty_contract_cannot_pass(self):
        result = check('# template accidentally empty', 'TOKEN=present')
        self.assertFalse(result['ok'])
        self.assertEqual(result['findings'][0]['kind'], 'empty_contract')

    def test_cli_template_only_without_env_file(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / '.env.example'
            command = [sys.executable, str(Path(__file__).with_name('env_contract.py').resolve()),
                       '--template-only', '--json', '--optional', 'PORT']
            template.write_text('PORT=\n', encoding='utf-8')
            result = subprocess.run(command, cwd=directory, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout),
                             {'ok': True, 'expected_keys': 1, 'actual_keys': 0, 'findings': []})

            template.write_text('PORT=\nPORT=synthetic-private-value\n', encoding='utf-8')
            result = subprocess.run(command, cwd=directory, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout)['findings'], [
                {'kind': 'duplicate', 'key': 'PORT', 'line': 2, 'first_line': 1, 'source': 'example'},
            ])
            self.assertNotIn('synthetic-private-value', result.stdout)
            for arguments in (['--strict'], ['--env', '.env']):
                result = subprocess.run(command + arguments, cwd=directory,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)

    def test_matching_contract(self):
        self.assertTrue(check('A=\nB=example', 'export A=one\nB="two" # comment')['ok'])

    def test_missing_and_empty(self):
        result = check('A=\nB=', 'A=""')
        self.assertEqual([x['kind'] for x in result['findings']], ['empty', 'missing'])

    def test_extra_opt_in(self):
        self.assertTrue(check('A=', 'A=yes\nB=more')['ok'])
        self.assertFalse(check('A=', 'A=yes\nB=more', True)['ok'])

    def test_duplicates_both_files(self):
        result = check('A=\nA=', 'A=x\nA=y')
        self.assertEqual([x['source'] for x in result['findings']], ['example', 'env'])

    def test_values_never_in_report(self):
        result = check('A=', 'bad secret-line\nA="secret-value\nA=another-secret')
        report = json.dumps(result)
        self.assertNotIn('secret', report)
        self.assertFalse(result['ok'])

    def test_bom_and_comments(self):
        keys, findings = parse('\ufeff# hi\n\nA=value#literal\nB= # blank\nC="a#b"')
        self.assertEqual(keys, {'A': True, 'B': False, 'C': True})
        self.assertEqual(findings, [])

    def test_bad_quote_and_trailing_garbage(self):
        self.assertFalse(check('A=', 'A="ok" garbage')['ok'])
        self.assertFalse(check('A=', "A='unterminated")['ok'])

    def test_cli_json_and_exit_code(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            example = Path(directory) / 'example'
            actual = Path(directory) / 'actual'
            example.write_text('A=', encoding='utf-8')
            actual.write_text('A=secret-value', encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(['--example', str(example), '--env', str(actual), '--json'])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output.getvalue())['ok'])
            self.assertNotIn('secret-value', output.getvalue())


    def test_cli_checks_utf8_dotenv_from_stdin_without_echoing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            example = Path(directory) / '.env.example'
            example.write_text('APP_NAME=\n', encoding='utf-8')
            command = [sys.executable, str(Path(__file__).with_name('env_contract.py')),
                       '--example', str(example), '--env', '-', '--json']
            supplied = 'APP_NAME=\u6d4b\u8bd5-private'
            ok = subprocess.run(command, input=supplied.encode('utf-8-sig'), capture_output=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertTrue(json.loads(ok.stdout)['ok'])
            missing = subprocess.run(command, input=b'OTHER=private', capture_output=True)
            self.assertEqual(missing.returncode, 1, missing.stderr)
            self.assertEqual(json.loads(missing.stdout)['findings'][0]['key'], 'APP_NAME')
            invalid = subprocess.run(command, input=b'private\xff', capture_output=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertFalse(invalid.stdout)
            for result in (ok, missing, invalid):
                self.assertNotIn(b'private', result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
