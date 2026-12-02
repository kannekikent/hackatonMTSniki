import argparse
import os
import ipaddress
import fnmatch
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CONNECT = socket.socket.connect
CONNECT_EX = socket.socket.connect_ex


def offline_connect(sock, address, *, original=CONNECT):
    # Windows asyncio uses a loopback socketpair internally. Permit loopback
    # and Unix sockets, while preventing real external provider connections.
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        try:
            local = ipaddress.ip_address(address[0]).is_loopback
        except ValueError:
            local = False
        if not local:
            raise RuntimeError("External network forbidden in CI unit tests")
    return original(sock, address)


class SuiteLoader(unittest.TestLoader):
    def __init__(self, exclude):
        super().__init__()
        self.exclude = exclude

    def _match_path(self, path, full_path, pattern):
        return (super()._match_path(path, full_path, pattern)
                and not (self.exclude and fnmatch.fnmatch(path, self.exclude)))


def run_suite(directory, pattern="test*.py", exclude=None, min_tests=1):
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise ValueError(f"Missing test directory: {directory}")
    sys.path.insert(0, str(directory.parent))
    # Unit suites are offline. Real provider smoke is a separate manual operation.
    with patch.object(socket.socket, "connect", offline_connect), patch.object(
        socket.socket, "connect_ex", lambda sock, addr: offline_connect(sock, addr, original=CONNECT_EX)
    ):
        suite = SuiteLoader(exclude).discover(str(directory), pattern=pattern)
        if suite.countTestCases() < min_tests:
            raise ValueError(f"Expected at least {min_tests} tests: {directory}")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.skipped:
        print(f"ERROR: {len(result.skipped)} skipped tests; install dependencies / fix configuration", file=sys.stderr)
    return 0 if result.wasSuccessful() and not result.skipped else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Offline unittest discovery; empty/skip is an error")
    parser.add_argument("directory")
    parser.add_argument("--pattern", default="test*.py")
    parser.add_argument("--exclude-pattern")
    parser.add_argument("--min-tests", type=int, default=1)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("GIGACHAT_"):
            del os.environ[key]
    if args.min_tests < 1:
        parser.error('--min-tests must be positive')
    raise SystemExit(run_suite(args.directory, args.pattern, args.exclude_pattern, args.min_tests))
