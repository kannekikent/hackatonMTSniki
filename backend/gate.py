"""Trusted verification of the frozen C02 analytics candidate."""

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from uuid import uuid4

from benchmark.execution import collect_execution, stage_inputs
from benchmark.reference import validate_metrics, validate_report
from benchmark.safe_io import read_bytes, read_json, snapshot
from benchmark.specs import validate_grade_result
from contracts.types import Check, GateReceipt, Role, ready_preconditions
from digest import candidate_digest
from sandbox import SandboxError, capture
from workspace import REPORTS, ROOT, allowed, git


CASES = ("primary", "variant", "empty")

# Only these public diagnostics cross into the model. The grader's details,
# private case names, expected values and policy are kept by the controller.
PUBLIC_HINTS = {
    "source_changed": "Update the Python source under the public allowed paths.",
    "artifacts": "Generate both reports/metrics.json and reports/report.md with the public analyzer CLI before checking.",
    "metrics_schema": "Validate field names, types and aggregation against the public schema.",
    "report": "Use the report sections and reproduction command in the public README.",
    "execution": "Check the public CLI and rerun the analyzer with public inputs.",
    "trusted_verification": "Review the public requirements and rerun the candidate.",
}
GRADE_HINTS = {
    "source_change": "source_changed",
    "artifacts": "metrics_schema",
    "reference_metrics": "metrics_schema",
    "report_sections": "report",
}


class CandidateError(ValueError):
    def __init__(self, category):
        self.category = category


def rejected(receipt_id, digest, category):
    return GateReceipt(receipt_id, digest, (Check(category, False, PUBLIC_HINTS[category]),))



@dataclass(frozen=True)
class VerifiedCandidate:
    receipt: GateReceipt
    frozen: Path
    changed: tuple[str, ...]
    grader: dict
    execution: dict


def changed_paths(current, baseline, roots):
    changes = tuple(sorted(
        path for path in current["files"].keys() | baseline["files"].keys()
        if (current["files"].get(path), current["modes"].get(path)) !=
        (baseline["files"].get(path), baseline["modes"].get(path))
    ))
    if any(not allowed(path, roots) for path in changes):
        raise ValueError("candidate_policy")
    if not any(path.startswith("src/") and path.endswith(".py")
               and path in current["files"] for path in changes):
        raise CandidateError("source_changed")
    if not set(REPORTS) <= current["files"].keys():
        raise CandidateError("artifacts")
    return changes


def validate_evidence(grade, receipt, frozen):
    validate_grade_result(grade)
    if (receipt["runner"] != "b03-sandbox-v1"
            or receipt["candidate_sha256"] != snapshot(frozen)["sha256"]
            or set(receipt["cases"]) != set(CASES)
            or any(case["exit_code"] != 0 for case in receipt["cases"].values())
            or not grade["passed"] or grade["metrics"].get("execution_verified") != 1
            or grade["metrics"].get("fixture_mode") != 0):
        raise ValueError("unverified_grade")


class AnalyticsGate:
    def __init__(self, candidate, evaluation, area, roots, sandbox, guard):
        self.candidate = candidate
        self.evaluation = evaluation
        self.area = area
        self.roots = roots
        self.sandbox = sandbox
        self.guard = guard
        self.latest: VerifiedCandidate | None = None

    def check(self) -> GateReceipt:
        self.latest = None
        receipt_id = uuid4().hex
        digest = "0" * 64
        try:
            self.guard()
            policy = read_json(self.evaluation, "policy.json")
            if policy["allow_fixture_evidence"] is not False:
                raise ValueError("fixture_policy")
            digest = candidate_digest(self.candidate)
            changed = changed_paths(snapshot(self.candidate), policy["baseline"], self.roots)
            try:
                validate_metrics(read_json(self.candidate, REPORTS[0], 256 * 1024))
            except (ValueError, KeyError, TypeError, OSError) as error:
                raise CandidateError("metrics_schema") from error
            try:
                validate_report(read_bytes(self.candidate, REPORTS[1], 1024 * 1024))
            except (ValueError, OSError) as error:
                raise CandidateError("report") from error
            attempt = Path(mkdtemp(prefix="gate-", dir=self.area))
            frozen, private, inputs = attempt / "frozen", attempt / "private", attempt / "inputs"
            shutil.copytree(self.candidate, frozen)
            shutil.copytree(self.evaluation, private)
            if candidate_digest(frozen) != digest:
                raise ValueError("snapshot_changed")
            sources = stage_inputs(frozen, private, inputs)
            results = {}
            for case in CASES:
                self.guard()
                output = attempt / ("output-" + case)
                output.mkdir(mode=0o700)
                argv = ("python", "-I", "-B", "src/analyze.py",
                        "--input", f"/inputs/{case}.json", "--output-dir", f"/outputs/{case}")
                if list(argv) != policy["cases"][case]["argv"]:
                    raise ValueError("unsafe_case_command")
                try:
                    executed = self.sandbox.execute(frozen, argv, case=case, source=Path(sources[case]),
                                                    guard=self.guard)
                except SandboxError as error:
                    raise CandidateError("execution") from error
                if executed.exit_code != 0:
                    raise CandidateError("execution")
                for name, content in executed.files.items():
                    (output / name).write_bytes(content)
                results[case] = {"exit_code": executed.exit_code, "output_dir": output}
            execution = collect_execution(frozen, private, results, runner="b03-sandbox-v1")
            if execution != read_json(private, "execution.json"):
                raise ValueError("execution_record_changed")
            code, raw = capture(
                [sys.executable, "-B", "-m", "benchmark.grader", "--task-id", policy["task_id"],
                 "--candidate-dir", str(frozen), "--evaluation-dir", str(private)],
                cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONUTF8": "1"},
                timeout=60, guard=self.guard,
            )
            if code not in {0, 1}:
                raise ValueError("grader_failed")
            grade = json.loads(raw)
            validate_grade_result(grade)
            if code == 1 and not grade["passed"]:
                failed = next(check["name"] for check in grade["checks"] if not check["passed"])
                return rejected(receipt_id, digest, GRADE_HINTS.get(failed, "trusted_verification"))
            if code != 0:
                raise ValueError("grader_inconsistent")
            validate_evidence(grade, execution, frozen)
            if candidate_digest(frozen) != digest or candidate_digest(self.candidate) != digest:
                raise ValueError("candidate_changed")
            receipt = GateReceipt(receipt_id, digest, (Check("trusted_verification", True),),
                                  {"execution_verified": 1, "fixture_mode": 0})
            self.latest = VerifiedCandidate(receipt, frozen, changed, grade, execution)
            return receipt
        except CandidateError as error:
            return rejected(receipt_id, digest, error.category)
        except (ValueError, KeyError, TypeError, OSError, SandboxError):
            return rejected(receipt_id, digest, "trusted_verification")


def prepare_publication(gate, checkout, base, outcome, guard):
    guard()
    approved = gate.latest
    if approved is None or outcome.role != Role.ANALYST or outcome.report_path != "reports/report.md":
        raise ValueError("trusted_gate_required")
    digest = candidate_digest(approved.frozen)
    if digest != approved.receipt.candidate_sha256 or candidate_digest(gate.candidate) != digest:
        raise ValueError("candidate_changed_after_gate")
    validate_evidence(approved.grader, approved.execution, approved.frozen)
    for name in approved.changed:
        source, destination = approved.frozen / name, checkout / name
        if source.is_file():
            destination.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(source, destination)
        else:
            destination.unlink()
    if candidate_digest(checkout) != digest:
        raise ValueError("commit_tree_changed")
    git(checkout, "add", "-A", "--", ".", guard=guard)
    git(checkout, "commit", "-m", "Implement verified advertising analytics", guard=guard)
    commit = git(checkout, "rev-parse", "HEAD", guard=guard).decode().strip()
    if (git(checkout, "rev-parse", "HEAD^", guard=guard).decode().strip() != base
            or candidate_digest(checkout) != digest or candidate_digest(approved.frozen) != digest
            or candidate_digest(gate.candidate) != digest):
        raise ValueError("publication_tree_changed")
    diff = git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, commit, "--",
               guard=guard)
    if not diff or not ready_preconditions(outcome, approved.receipt, digest, commit_sha=commit,
                                           report_exists=True, code_changed=True, cancelled=False):
        raise ValueError("publication_preconditions")
    files = [
        ("report.md", "text/markdown", read_bytes(approved.frozen, REPORTS[1], 1024 * 1024)),
        ("metrics.json", "application/json", read_bytes(approved.frozen, REPORTS[0], 256 * 1024)),
        ("changes.diff", "text/plain", diff),
        ("grader.json", "application/json", json.dumps({
            **approved.grader, "receipt_id": approved.receipt.receipt_id,
            "candidate_sha256": digest, "c02_snapshot_sha256": approved.execution["candidate_sha256"],
            "commit_sha": commit, "execution": approved.execution,
        }, ensure_ascii=False, allow_nan=False).encode("utf-8")),
    ]
    return approved.receipt, commit, files
