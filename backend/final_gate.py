"""Private C06 GatePort. Public receipts contain only generic verdicts."""

import json
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from uuid import uuid4

from benchmark.final_execution import phases
from benchmark.final_bundle import verify_bundle
from benchmark.safe_io import MAX_META, read_bytes, read_json, sha256, snapshot
from benchmark.specs import validate_grade_result
from contracts.types import Check, GateReceipt
from data_platform.fixture import encode
from digest import candidate_digest
from final_runner import IMAGE_ID, execute_cases
from final_tasks import matches_path
from gate import CandidateError, VerifiedCandidate, changed_paths, rejected
from project_flow import flow_for
from sandbox import IMAGE, SandboxError, capture
from workspace import ROOT


def validate_final_evidence(grade, execution, frozen, task_id, policy_hash):
    validate_grade_result(grade)
    if (execution["version"] != "c06-execution-v1" or execution["runner"] != "c06-docker-v1"
            or execution["task_id"] != task_id or execution["policy_sha256"] != policy_hash
            or execution["candidate_sha256"] != snapshot(frozen)["sha256"]
            or not grade["passed"] or grade["metrics"].get("execution_verified") != 1
            or grade["metrics"].get("fixture_mode") != 0
            or "primary" not in execution["cases"]
            or any(tuple(case["phase_order"]) != phases(task_id) for case in execution["cases"].values())):
        raise ValueError("unverified C06 evidence")


class FinalGate:
    def __init__(self, candidate, evaluation, area, project_id, sandbox, guard, *,
                 run_id, task_id, policy_hash):
        self.candidate, self.evaluation, self.area = candidate, evaluation, area
        self.flow = flow_for(project_id)
        self.sandbox, self.guard = sandbox, guard
        self.run_id, self.task_id = str(run_id), str(task_id)
        self.policy_hash = policy_hash
        self.latest = None
        self.attempts = 0

    def check(self):
        self.latest = None
        receipt_id = uuid4().hex
        digest = "0" * 64
        self.guard()
        if self.attempts >= self.flow.final["resources"]["repairs"] + 1:
            return rejected(receipt_id, digest, "trusted_verification")
        self.attempts += 1
        try:
            raw = read_bytes(self.evaluation, "policy.json", MAX_META)
            policy = read_json(self.evaluation, "policy.json")
            if (sha256(raw) != self.policy_hash or policy["allow_fixture_evidence"] is not False
                    or policy["task_id"] != self.flow.task_id):
                raise ValueError("C06 registration policy changed")
            digest = candidate_digest(self.candidate)
            current = snapshot(self.candidate)
            changed = changed_paths(current, policy["baseline"], self.flow.roots, self.flow.artifacts)
            if any(matches_path(path, root) for path in changed for root in self.flow.final["protected_paths"]):
                raise ValueError("C06 protected paths")
            attempt = Path(mkdtemp(prefix="c06-gate-", dir=self.area))
            frozen, private, work = attempt / "frozen", attempt / "evaluation", attempt / "execution"
            shutil.copytree(self.candidate, frozen)
            for path in (private, work):
                path.mkdir(mode=0o700)
            if candidate_digest(frozen) != digest:
                raise ValueError("C06 candidate changed")
            bundle, index, tree, _ = verify_bundle(policy["bundle_dir"])
            if tree["sha256"] != policy["bundle_sha256"]:
                raise ValueError("C06 bundle changed")
            image_id = self.sandbox.checked("image", "inspect", "--format", "{{.Id}}", IMAGE,
                                            guard=self.guard).decode().strip()
            if not IMAGE_ID.fullmatch(image_id):
                raise ValueError("C06 image ID")
            gate_policy = encode(policy | {"image_id": image_id})
            (private / "policy.json").write_bytes(gate_policy)
            execution = execute_cases(self.sandbox, self.flow.final, frozen, private, bundle,
                                      index["tasks"][self.flow.task_id], work, self.guard, image_id)
            code, raw_grade = capture(
                [sys.executable, "-B", "-m", "benchmark.grader", "--task-id", self.flow.task_id,
                 "--candidate-dir", str(frozen), "--evaluation-dir", str(private)],
                cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONUTF8": "1"}, timeout=1200,
                limit=512 * 1024, guard=self.guard,
            )
            if code != 0:
                return rejected(receipt_id, digest, "trusted_verification")
            grade = json.loads(raw_grade)
            validate_final_evidence(grade, execution, frozen, self.flow.task_id, sha256(gate_policy))
            if candidate_digest(frozen) != digest or candidate_digest(self.candidate) != digest:
                raise ValueError("C06 candidate changed during gate")
            self.guard()
            receipt = GateReceipt(receipt_id, digest, (Check("trusted_verification", True),),
                                  {"execution_verified": 1, "fixture_mode": 0})
            self.latest = VerifiedCandidate(receipt, frozen, changed, grade, execution, sha256(gate_policy))
            return receipt
        except CandidateError as error:
            detail = ("Generate the required public artifacts: " + ", ".join(self.flow.artifacts)
                      if error.category == "artifacts" else None)
            return rejected(receipt_id, digest, error.category, detail=detail)
        except (ValueError, KeyError, TypeError, OSError, SandboxError):
            return rejected(receipt_id, digest, "trusted_verification")
