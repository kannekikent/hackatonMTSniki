"""Trusted verification of frozen C02 and C03 candidates."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from uuid import uuid4

from benchmark.etl_protocol import CASE_ORDER as ETL_CASES, policy as etl_policy
from benchmark.execution import collect_execution, stage_inputs
from benchmark.ml_feedback import public_ml_feedback
from benchmark.reference import validate_metrics, validate_report
from benchmark.safe_io import read_bytes, read_json, sha256, snapshot
from benchmark.specs import validate_grade_result
from contracts.types import Check, GateReceipt, ready_preconditions
from digest import candidate_digest
from ml_driver import execute_cases, verify_ml_evidence
from project_flow import ANALYTICS, ETL, FLOWS, ML, REPORTS, etl_command
from sandbox import ETL_FILES, ML_FILES, SandboxError, capture
from workspace import ROOT, allowed, git


CASES = ("primary", "variant", "empty")

# Only these public diagnostics cross into the model. The grader's details,
# private case names, expected values and policy are kept by the controller.
PUBLIC_HINTS = {
    "source_changed": "Update the Python source under the public allowed paths.",
    "artifacts": "Generate both reports/metrics.json and reports/report.md with the public analyzer CLI before checking.",
    "metrics_schema": "Validate field names, types and aggregation against the public schema.",
    "report": "Use the report sections and reproduction command in the public README.",
    "execution": "Check the public CLI and rerun the program with public inputs.",
    "trusted_verification": "Review the public requirements and rerun the candidate.",
}
GRADE_HINTS = {
    "source_change": "source_changed",
    "artifacts": "metrics_schema",
    "reference_metrics": "metrics_schema",
    "report_sections": "report",
    "etl_source_change": "source_changed",
    "etl_primary": "metrics_schema",
    "etl_idempotent_order_independent": "execution",
    "ml_source_change": "source_changed",
    "ml_model_features_train_only_predictions_metrics": "metrics_schema",
}


class CandidateError(ValueError):
    def __init__(self, category):
        self.category = category


def rejected(receipt_id, digest, category, *, detail=None):
    return GateReceipt(receipt_id, digest, (Check(category, False, detail or PUBLIC_HINTS[category]),))



@dataclass(frozen=True)
class VerifiedCandidate:
    receipt: GateReceipt
    frozen: Path
    changed: tuple[str, ...]
    grader: dict
    execution: dict
    policy_hash: str | None
    phase_jobs: tuple[dict, ...] = ()


def changed_paths(current, baseline, roots, required=REPORTS):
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
    if not set(required) <= current["files"].keys():
        raise CandidateError("artifacts")
    return changes


def validate_evidence(grade, receipt, frozen, *, project_id=ANALYTICS, policy_hash=None):
    validate_grade_result(grade)
    if (receipt["runner"] != "b03-sandbox-v1"
            or receipt["candidate_sha256"] != snapshot(frozen)["sha256"]
            or not grade["passed"] or grade["metrics"].get("execution_verified") != 1
            or grade["metrics"].get("fixture_mode") != 0):
        raise ValueError("unverified_grade")

    if project_id == ML:
        verify_ml_evidence(receipt, policy_hash)
        return
    cases = receipt["cases"]
    if project_id == ANALYTICS:
        if set(cases) != set(CASES) or any(row["exit_code"] != 0 for row in cases.values()):
            raise ValueError("unverified_grade")
        return

    if (receipt["version"] != "c03-execution-v1" or receipt["task_id"] != FLOWS[ETL].task_id
            or receipt["project_id"] != ETL or not policy_hash or receipt["policy_sha256"] != policy_hash
            or receipt["case_order"] != list(ETL_CASES) or cases.keys() != set(ETL_CASES)):
        raise ValueError("etl_evidence_binding")
    for case, evidence in cases.items():
        required = set(ETL_FILES) if case != "conflict" else set()
        if (type(evidence["exit_code"]) is not int
                or evidence["exit_code"] != (2 if case == "conflict" else 0)
                or evidence["state_source_case"] != ("primary" if case == "repeat" else None)
                or set(evidence["files"]) != required):
            raise ValueError("etl_case_evidence")


class TrustedGate:
    def __init__(self, candidate, evaluation, area, roots, sandbox, guard, *, project_id=ANALYTICS,
                 run_id=None, task_id=None, progress=lambda phase, state: None):
        self.candidate = candidate
        self.evaluation = evaluation
        self.area = area
        self.roots = roots
        self.sandbox = sandbox
        self.guard = guard
        self.progress = progress
        self.flow = FLOWS[project_id]
        self.run_id = str(run_id) if run_id is not None else None
        self.task_id = str(task_id) if task_id is not None else None
        self.latest: VerifiedCandidate | None = None

    def _analytics_cases(self, frozen, policy, sources, attempt):
        results = {}
        for case in CASES:
            self.guard()
            argv = ("python", "-I", "-B", "src/analyze.py",
                    "--input", f"/inputs/{case}.json", "--output-dir", f"/outputs/{case}")
            if list(argv) != policy["cases"][case]["argv"]:
                raise ValueError("unsafe_case_command")
            executed = self.sandbox.execute(frozen, argv, case=case, source=Path(sources[case]),
                                            guard=self.guard)
            if executed.exit_code != 0:
                raise CandidateError("execution")
            output = attempt / ("output-" + case)
            output.mkdir(mode=0o700)
            for name, content in executed.files.items():
                (output / name).write_bytes(content)
            results[case] = {"exit_code": executed.exit_code, "output_dir": output}
        return results

    def _etl_cases(self, frozen, policy, sources, attempt):
        results = {}

        def run_case(case, volume=None):
            self.guard()
            argv = etl_command(f"/inputs/{case}")
            spec = policy["cases"][case]
            if list(argv) != spec["argv"]:
                raise ValueError("unsafe_case_command")
            result = self.sandbox.execute_etl(frozen, argv, case=case, source=Path(sources[case]),
                                              volume=volume, guard=self.guard)
            if result.exit_code != spec["expected_exit_code"]:
                raise CandidateError("execution")
            output = attempt / ("output-" + case)
            output.mkdir(mode=0o700)
            for name, data in result.files.items():
                if name not in ETL_FILES:
                    raise ValueError("unexpected_etl_output")
                target = output / name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o400)
            results[case] = {"exit_code": result.exit_code, "output_dir": output,
                             "state_source_case": "primary" if case == "repeat" else None}

        # The primary snapshot is copied out before running repeat on the same live tmpfs.
        with self.sandbox.output_volume(self.guard) as volume:
            for case in ETL_CASES[:2]:
                run_case(case, volume)
        for case in ETL_CASES[2:]:
            run_case(case)
        return results

    def check(self) -> GateReceipt:
        self.latest = None
        receipt_id = uuid4().hex
        digest = "0" * 64
        try:
            self.guard()
            policy = read_json(self.evaluation, "policy.json")
            if policy["allow_fixture_evidence"] is not False or policy["task_id"] != self.flow.task_id:
                raise ValueError("fixture_policy")
            digest = candidate_digest(self.candidate)
            changed = changed_paths(snapshot(self.candidate), policy["baseline"], self.roots, self.flow.artifacts)
            if self.flow.project_id == ANALYTICS:
                try:
                    validate_metrics(read_json(self.candidate, REPORTS[0], 256 * 1024))
                except (ValueError, KeyError, TypeError, OSError) as error:
                    raise CandidateError("metrics_schema") from error
            try:
                entrypoint = self.flow.command[0].rsplit("/", 1)[-1]
                validate_report(read_bytes(self.candidate, REPORTS[1], 1024 * 1024), entrypoint=entrypoint)
            except (ValueError, OSError) as error:
                raise CandidateError("report") from error
            attempt = Path(mkdtemp(prefix="gate-", dir=self.area))
            frozen, private, inputs = attempt / "frozen", attempt / "private", attempt / "inputs"
            shutil.copytree(self.candidate, frozen)
            shutil.copytree(self.evaluation, private)
            if candidate_digest(frozen) != digest or policy != read_json(private, "policy.json"):
                raise ValueError("snapshot_changed")
            policy_hash = None
            jobs = []
            if self.flow.project_id == ML:
                from benchmark.ml_protocol import policy as ml_policy

                policy, policy_hash = ml_policy(private)
            elif self.flow.project_id == ETL:
                policy, policy_hash = etl_policy(private)
            sources = stage_inputs(frozen, private, inputs)
            if self.flow.project_id != ML:
                for path in map(Path, sources.values()):
                    if self.flow.project_id == ETL:
                        path.chmod(0o755)
                        for file in path.iterdir():
                            file.chmod(0o644)
                    else:
                        path.chmod(0o644)
            try:
                if self.flow.project_id == ML:
                    results, jobs = execute_cases(self.sandbox, frozen, private, sources, attempt,
                                                  self.guard, self.progress)
                else:
                    driver = self._etl_cases if self.flow.project_id == ETL else self._analytics_cases
                    results = driver(frozen, policy, sources, attempt)
            except SandboxError as error:
                raise CandidateError("execution") from error
            execution = collect_execution(frozen, private, results, runner="b03-sandbox-v1")
            if execution != read_json(private, "execution.json"):
                raise ValueError("execution_record_changed")
            code, raw = capture(
                [sys.executable, "-B", "-m", "benchmark.grader", "--task-id", policy["task_id"],
                 "--candidate-dir", str(frozen), "--evaluation-dir", str(private)],
                cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONUTF8": "1"},
                timeout=300 if self.flow.project_id == ML else 60, guard=self.guard,
            )
            if code not in {0, 1}:
                raise ValueError("grader_failed")
            grade = json.loads(raw)
            validate_grade_result(grade)
            if code == 1 and not grade["passed"]:
                failed = next((check for check in grade["checks"] if not check["passed"]), None)
                if self.flow.project_id == ML and (feedback := public_ml_feedback(failed)) is not None:
                    return rejected(receipt_id, digest, feedback["name"], detail=feedback["detail"])
                return rejected(receipt_id, digest, GRADE_HINTS.get(
                    failed["name"] if failed else None, "trusted_verification"))
            if code != 0:
                raise ValueError("grader_inconsistent")
            validate_evidence(grade, execution, frozen, project_id=self.flow.project_id, policy_hash=policy_hash)
            if candidate_digest(frozen) != digest or candidate_digest(self.candidate) != digest:
                raise ValueError("candidate_changed")
            receipt = GateReceipt(receipt_id, digest, (Check("trusted_verification", True),),
                                  {"execution_verified": 1, "fixture_mode": 0})
            self.latest = VerifiedCandidate(receipt, frozen, changed, grade, execution, policy_hash, tuple(jobs))
            return receipt
        except CandidateError as error:
            detail = None
            if error.category == "artifacts" and self.flow.project_id in {ETL, ML}:
                detail = "Generate the required public artifacts: " + ", ".join(self.flow.artifacts)
            return rejected(receipt_id, digest, error.category, detail=detail)
        except (ValueError, KeyError, TypeError, OSError, SandboxError):
            return rejected(receipt_id, digest, "trusted_verification")


# Keep the B03 entry point for existing callers using the default analytics flow.
AnalyticsGate = TrustedGate


def prepare_publication(gate, checkout, base, outcome, guard):
    guard()
    approved = gate.latest
    if approved is None or outcome.role != gate.flow.role or outcome.report_path != REPORTS[1]:
        raise ValueError("trusted_gate_required")
    binding = {}
    if gate.flow.final or gate.flow.project_id in {ETL, ML}:
        if gate.run_id is None or gate.task_id is None:
            raise ValueError("publication_run_required")
        binding = {"run_id": gate.run_id, "task_id": gate.task_id}
    digest = candidate_digest(approved.frozen)
    if digest != approved.receipt.candidate_sha256 or candidate_digest(gate.candidate) != digest:
        raise ValueError("candidate_changed_after_gate")
    if gate.flow.final:
        from final_gate import validate_final_evidence

        validate_final_evidence(approved.grader, approved.execution, approved.frozen,
                                gate.flow.task_id, approved.policy_hash)
    else:
        validate_evidence(approved.grader, approved.execution, approved.frozen,
                          project_id=gate.flow.project_id, policy_hash=approved.policy_hash)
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
    git(checkout, "commit", "-m", f"Implement verified {gate.flow.project_id} result", guard=guard)
    commit = git(checkout, "rev-parse", "HEAD", guard=guard).decode().strip()
    if (git(checkout, "rev-parse", "HEAD^", guard=guard).decode().strip() != base
            or candidate_digest(checkout) != digest or candidate_digest(approved.frozen) != digest
            or candidate_digest(gate.candidate) != digest):
        raise ValueError("publication_tree_changed")
    # A full ML diff also contains the bounded predictions CSV for the 30k dataset.
    diff_limit = 16 * 1024 * 1024 if gate.flow.final else 8 * 1024 * 1024 if gate.flow.project_id == ML else 256 * 1024
    diff = git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, commit, "--",
               guard=guard, limit=diff_limit)
    if not diff or not ready_preconditions(outcome, approved.receipt, digest, commit_sha=commit,
                                           report_exists=True, code_changed=True, cancelled=False):
        raise ValueError("publication_preconditions")
    if gate.flow.final:
        return prepare_final_artifacts(gate, approved, digest, commit, base, diff, binding, guard)
    metadata = {"phase_jobs": approved.phase_jobs} if gate.flow.project_id == ML else {}
    files = [
        ("changes.diff", "text/plain", diff),
        ("grader.json", "application/json", json.dumps({
            **approved.grader, "receipt_id": approved.receipt.receipt_id,
            "candidate_sha256": digest,
            f"{gate.flow.verifier.lower()}_snapshot_sha256": approved.execution["candidate_sha256"],
            "commit_sha": commit, "execution": approved.execution, **binding, **metadata,
        }, ensure_ascii=False, allow_nan=False).encode("utf-8")),
    ]
    limits = {REPORTS[0]: 256 * 1024, REPORTS[1]: 1024 * 1024}
    limits.update(ETL_FILES if gate.flow.project_id == ETL else {})
    if gate.flow.project_id == ML:
        limits.update(ML_FILES["train"])
        limits["artifacts/predictions.csv"] = ML_FILES["predict"]["predictions.csv"]
    media = {".md": "text/markdown", ".csv": "text/csv", ".json": "application/json"}
    for path in gate.flow.artifacts:
        name = Path(path)
        files.append((name.name, media[name.suffix], read_bytes(approved.frozen, path, limits[path])))
    return approved.receipt, commit, files


def prepare_final_artifacts(gate, approved, digest, commit, base, diff, binding, guard):
    from benchmark.final_execution import artifact_limit

    hashes = {name: checksum for phase in approved.execution["cases"]["primary"]["phases"].values()
              for name, checksum in phase["files"].items()}
    public = {"passed": True, "checks": [{"name": "trusted_verification", "passed": True, "detail": ""}],
              "metrics": approved.receipt.metrics, "final_task_id": gate.flow.task_id, **binding,
              "base_commit_sha": base, "commit_sha": commit, "candidate_sha256": digest,
              "receipt_id": approved.receipt.receipt_id}
    files = [("changes.diff", "text/plain", diff)]
    media = {".md": "text/markdown", ".csv": "text/csv", ".json": "application/json"}
    for path in gate.flow.artifacts:
        guard()
        content = read_bytes(approved.frozen, path, artifact_limit(path))
        if sha256(content) != hashes[path]:
            raise ValueError("C06 publication artifact mismatch")
        filename = Path(path)
        files.append((filename.name, media[filename.suffix], content))
    public["artifact_sha256"] = {name: sha256(content) for name, _, content in files}
    publication = json.dumps(public, ensure_ascii=False, allow_nan=False).encode()
    files.append(("grader.json", "application/json", publication))
    # Keep private evidence outside both candidate and API-visible artifacts.
    proof = gate.area / "c06-evidence.json"
    with os.fdopen(os.open(proof, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(json.dumps({**public, "registration_policy_sha256": gate.policy_hash,
                                 "execution": approved.execution, "grade": approved.grader},
                                ensure_ascii=False, allow_nan=False).encode())
    guard()
    return approved.receipt, commit, files
