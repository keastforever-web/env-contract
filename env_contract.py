"""Check a simple dotenv contract without revealing values. Python 3.10+."""
import argparse
import json
import re
import sys
from pathlib import Path

ASSIGNMENT = re.compile(r'^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$')


def parse(text):
    keys, findings = {}, []
    first_lines = {}
    for number, raw in enumerate(text.lstrip('\ufeff').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if '\x00' in line:
            findings.append({'kind': 'invalid_line', 'line': number})
            continue
        match = ASSIGNMENT.fullmatch(line)
        if not match:
            findings.append({'kind': 'invalid_line', 'line': number})
            continue
        key, value = match.groups()
        raw_value = value
        value = value.strip()
        if key in keys:
            findings.append({'kind': 'duplicate', 'key': key, 'line': number, 'first_line': first_lines[key]})
        first_lines.setdefault(key, number)
        if value.startswith(('"', "'")):
            quote = value[0]
            # Deliberately support one-line values only; never evaluate expansions.
            closing = None
            escaped = False
            for i, char in enumerate(value[1:], 1):
                if escaped:
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == quote:
                    closing = i
                    break
            if closing is None or (value[closing + 1:].strip() and not value[closing + 1:].strip().startswith('#')):
                findings.append({'kind': 'invalid_value', 'key': key, 'line': number})
                keys[key] = False
                continue
            nonempty = bool(value[1:closing].strip())
        else:
            nonempty = bool(re.split(r'\s+#', raw_value, maxsplit=1)[0].strip())
        keys[key] = nonempty
    return keys, findings


def check(example, actual=None, strict=False, optional=None):
    """Validate the example alone when no actual file contents are supplied."""
    expected, template_findings = parse(example)
    optional = set(optional or [])
    if optional - expected.keys():
        raise ValueError('optional keys must exist in the example')
    findings = [dict(item, source='example') for item in template_findings]
    if not expected:
        findings.append({'kind': 'empty_contract', 'source': 'example'})
    if actual is None:
        return {'ok': not findings, 'expected_keys': len(expected),
                'actual_keys': 0, 'findings': findings}
    present, actual_findings = parse(actual)
    findings += [dict(item, source='env') for item in actual_findings]
    for key in sorted(expected):
        if key in optional:
            continue
        if key not in present:
            findings.append({'kind': 'missing', 'key': key, 'source': 'env'})
        elif not present[key]:
            findings.append({'kind': 'empty', 'key': key, 'source': 'env'})
    if strict:
        findings += [{'kind': 'extra', 'key': key, 'source': 'env'} for key in sorted(present.keys() - expected.keys())]
    return {'ok': not findings, 'expected_keys': len(expected), 'actual_keys': len(present), 'findings': findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--example', default='.env.example')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--env', default='.env', help='UTF-8 environment file or - for stdin (default: .env)')
    source.add_argument('--template-only', action='store_true',
                        help='validate the example without reading an environment file')
    parser.add_argument('--strict', action='store_true', help='also reject keys absent from the example')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--optional', action='append', default=[], metavar='KEY',
                        help='allow an example key to be missing or empty; repeatable')
    args = parser.parse_args(argv)
    if args.template_only and args.strict:
        parser.error('--strict requires an actual environment file')
    try:
        example = Path(args.example).read_text(encoding='utf-8-sig')
        if args.template_only:
            actual = None
        elif args.env == '-':
            actual = sys.stdin.buffer.read().decode('utf-8-sig')
        else:
            actual = Path(args.env).read_text(encoding='utf-8-sig')
        result = check(example, actual, args.strict, args.optional)
    except (OSError, UnicodeError):
        # Do not include exception text: it can include private paths or file bytes.
        parser.exit(2, 'env-contract: could not read input as UTF-8\n')
    except ValueError:
        parser.exit(2, 'env-contract: optional keys must exist in the example\n')
    if args.json:
        print(json.dumps(result))
    else:
        print('env-contract: ' + ('OK' if result['ok'] else 'CHECK FAILED'))
        for finding in result['findings']:
            print(f"{finding['source']}: {finding['kind']}" + (f" {finding['key']}" if 'key' in finding else '') + (f" (line {finding['line']})" if 'line' in finding else '') + (f" (first defined on line {finding['first_line']})" if 'first_line' in finding else ''))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
