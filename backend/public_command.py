"""Reduce candidate command output to fixed public diagnostic fields."""

import ast
from pathlib import Path
import re


SOURCE_PATHS = {
    "ads-analytics": frozenset({"src/analyze.py"}),
    "ads-etl": frozenset({"src/pipeline.py", "src/normalize.py"}),
    "ads-ml": frozenset({"src/train.py", "src/predict.py", "src/features.py", "src/learner.py"}),
}
PUBLIC_TEST_FILES = {
    "ads-analytics": "tests/test_analysis.py",
    "ads-etl": "tests/test_pipeline.py",
    "ads-ml": "tests/test_features.py",
}
TEMPLATES = Path(__file__).resolve().parents[1] / "data_platform/projects"

EXCEPTIONS = {
    "SyntaxError": "invalid_python", "IndentationError": "invalid_python", "TabError": "invalid_python",
    "ModuleNotFoundError": "python_import", "ImportError": "python_import",
    "AssertionError": "public_assertion", "FileNotFoundError": "file_access",
    "PermissionError": "file_access", "OSError": "file_access",
    "KeyError": "python_runtime", "IndexError": "python_runtime", "NameError": "python_runtime",
    "AttributeError": "python_runtime", "TypeError": "python_runtime", "ValueError": "python_runtime",
    "ZeroDivisionError": "python_runtime", "OverflowError": "python_runtime",
    "RuntimeError": "python_runtime",
}
COMMAND_HINTS = {
    "invalid_python": "Check the syntax near the reported public source line.",
    "python_import": "Check imports in the public command. Isolated Python may omit sibling modules from its search path.",
    "public_assertion": "Compare the candidate behavior with the named public test.",
    "file_access": "Check the public CLI and its permitted input and output paths.",
    "python_runtime": "Inspect the reported public source line and the public input schema.",
    "nonzero_exit": "Check the public CLI and its documented exit codes.",
}

EXCEPTION = re.compile(r"(?m)^(" + "|".join(EXCEPTIONS) + r")(?::[^\r\n]*|)[ \t]*$")
FRAME = re.compile(r'(?m)^  File "(?:/candidate/)?([^"\r\n]+)", line ([1-9][0-9]{0,5})(?:,|$)')
TEST_NAME = r"test_[a-zA-Z0-9_]{1,63}"
TEST_FAILURE = re.compile(r"(?m)^(?:FAIL|ERROR): (" + TEST_NAME + r") \(([^()\r\n]{1,160})\)$")
SCALAR = r"(?:True|False|-?(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,8})?)"
ASSERT_EQUAL = re.compile(r"AssertionError: (" + SCALAR + r") != (" + SCALAR + r")[ \t]*")


def public_scalar(value):
    return type(value) is bool or (type(value) in (int, float) and abs(value) <= 1_000_000)


def public_assertion(project_id, test_path, test_name, qualified, line):
    """Match the traceback to a method and line in the shipped public test."""
    try:
        tree = ast.parse((TEMPLATES / project_id / "template" / test_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, SyntaxError):
        return False, None
    module = Path(test_path).stem
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or qualified != f"{module}.{cls.name}.{test_name}":
            continue
        for test in cls.body:
            if not (isinstance(test, ast.FunctionDef) and test.name == test_name
                    and line is not None and test.lineno <= line <= test.end_lineno):
                continue
            for call in ast.walk(test):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"
                        and call.func.attr == "assertEqual" and call.lineno == line
                        and len(call.args) == 2 and not call.keywords):
                    try:
                        value = ast.literal_eval(call.args[1])
                    except (ValueError, SyntaxError):
                        return True, None
                    return True, value if public_scalar(value) else None
            return True, None
    return False, None


def command_failure(output, *, project_id, stage, exit_code, public_tests=True):
    if not -255 <= exit_code <= 255:
        return {"command_stage": stage, "failure_category": "nonzero_exit"}
    safe = {"exit_code": exit_code, "command_stage": stage, "failure_category": "nonzero_exit"}
    output = output[-16_384:]
    test_path = PUBLIC_TEST_FILES[project_id]
    test_failure = TEST_FAILURE.search(output) if stage == "unittest" and public_tests else None
    if test_failure:
        end = TEST_FAILURE.search(output, test_failure.end())
        output = output[test_failure.end():end.start() if end else len(output)]
    errors = list(EXCEPTION.finditer(output))
    if not errors:
        return safe
    error = errors[-1]
    exception = error[1]
    safe.update(exception_type=exception, failure_category=EXCEPTIONS[exception])
    frames = [(match[1], int(match[2])) for match in FRAME.finditer(output, 0, error.start())]
    source = next(((path, line) for path, line in reversed(frames)
                   if path in SOURCE_PATHS[project_id] and line <= 100_000), None)
    if source:
        safe.update(path=source[0], line=source[1])

    if test_failure and exception == "AssertionError":
        name, qualified = test_failure.groups()
        test_line = next((line for path, line in reversed(frames) if path == test_path), None)
        matched, expected = public_assertion(project_id, test_path, name, qualified, test_line)
        if matched:
            pair = ASSERT_EQUAL.fullmatch(error[0])
            diagnostic = {"visibility": "public", "test_path": test_path, "test_name": name}
            if expected is not None and pair:
                actual, reported = map(ast.literal_eval, pair.groups())
                if (type(expected) is type(reported) and expected == reported
                        and public_scalar(actual) and actual != expected):
                    diagnostic.update(expected=expected, actual=actual)
            safe["public_diagnostic"] = diagnostic
    return safe
