"""Fixtures use expected nonzero status; success of the broken operation is an error."""
import argparse
import subprocess
import sys

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('label')
    parser.add_argument('--exit-code', required=True, type=int)
    parser.add_argument('--contains', required=True)
    raw = sys.argv[1:] if argv is None else argv
    if '--' not in raw:
        parser.error('Separate the command with --')
    index = raw.index('--')
    args = parser.parse_args(raw[:index])
    command = raw[index + 1:]
    if not command or args.exit_code <= 0 or not args.contains.strip():
        parser.error('Require a command, positive failure exit and diagnostic marker')
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors='replace', timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit(f'NEGATIVE PROBE FAILED: {args.label}: launch error or timeout') from None
    if (result.returncode != args.exit_code
            or args.contains.casefold() not in (result.stdout + result.stderr).casefold()):
        raise SystemExit(f'NEGATIVE PROBE FAILED: {args.label}: unexpected exit/reason ({result.returncode})')
    print(f'Negative probe {args.label}: expected exit={result.returncode} and reason verified')


if __name__ == '__main__':
    main()
