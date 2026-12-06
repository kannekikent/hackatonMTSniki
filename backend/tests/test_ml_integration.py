"""Regression coverage for the C05 phase boundary and evidence validation."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmark.ml_protocol import CASE_ORDER, PREDICT_ARTIFACTS, PROJECT_ID, TASK_ID, TRAIN_ARTIFACTS
from ml_driver import MODEL, MODEL_KEYS, PUBLIC_PREDICT, PUBLIC_TRAIN, execute_cases, model_digest, verify_ml_evidence
from sandbox import ML_ARGV, ML_FILES, DockerSandbox, Execution, SandboxError
from workspace import command_plan


HASH = "a" * 64


def model_bytes(**fields):
    model = dict.fromkeys(MODEL_KEYS, None)
    model.update(version="c04-model-v1", fit_ids_sha256=HASH, preprocessor_fit_ids_sha256=HASH,
                 fit_rows=0, preprocessor_fit_rows=0, weights=[], intercept=0.0, train_prevalence=0.5)
    return json.dumps(model | fields).encode()


class MlTests(TestCase):
    def test_tool_commands_are_exact_and_map_to_trusted_argv(self):
        for phase, public in (("train", PUBLIC_TRAIN), ("predict", PUBLIC_PREDICT)):
            self.assertEqual(command_plan(["python", "-I", "-B", *public], ".", PROJECT_ID),
                             (ML_ARGV[phase], phase))
            for argv in (["python", *public, "--inject"], ["python", *public[:-1], "/tmp/output"]):
                with self.subTest(argv=argv), self.assertRaises(ValueError):
                    command_plan(argv, ".", PROJECT_ID)

    def test_the_sandbox_uses_fresh_outputs_and_mounts_model_only_in_predict(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (root / "inputs").mkdir()
        calls = []

        class Box(DockerSandbox):
            def __init__(self):
                pass

            @contextmanager
            def output_volume(self, guard):
                yield f"keeper-{len(calls)}", f"volume-{len(calls)}"

            def _execute(self, candidate, argv, mounts, deadline, guard, *, audit=None):
                calls.append((mounts, deadline))
                return 0, ""

            def _read_output(self, keeper, script, paths, *, limit, guard):
                self.keeper = keeper
                return dict.fromkeys(paths, b"output")

        box = Box()
        with self.assertRaisesRegex(SandboxError, "invalid_model_mount"):
            box.execute_ml(root, ML_ARGV["predict"], phase="predict")
        with self.assertRaisesRegex(SandboxError, "invalid_ml_phase"):
            box.execute_ml(root, ML_ARGV["train"], phase="predict")
        self.assertEqual(box.execute_ml(root, ML_ARGV["train"], phase="train", deadline=1000).files.keys(),
                         ML_FILES["train"].keys())
        self.assertEqual(box.keeper, "keeper-0")
        (root / "model").mkdir()
        box.execute_ml(root, ML_ARGV["predict"], phase="predict", deadline=120)
        self.assertEqual(box.keeper, "keeper-1")
        self.assertEqual([deadline for _, deadline in calls], [120, 30])
        self.assertFalse(any("dst=/model" in arg for arg in calls[0][0]))
        self.assertTrue(any("dst=/model,readonly" in arg for arg in calls[1][0]))

    def test_train_stops_before_model_handoff_and_each_case_gets_separate_state(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        staged = {}
        for case in CASE_ORDER:
            staged[case] = {}
            for phase, argv in ML_ARGV.items():
                runtime = root / case / phase
                runtime.mkdir(parents=True)
                staged[case].update({phase + "_runtime_dir": runtime, phase + "_argv": argv})
        raw = model_bytes()
        execution = []

        class Box:
            def execute_ml(self, runtime, argv, *, phase, guard, audit):
                execution.append((runtime.parent.name, phase))
                if phase == "predict":
                    assert (runtime / "model/model.json").read_bytes() == raw
                return Execution(0, "", dict.fromkeys(ML_FILES[phase], raw))

        def handoff(frozen, private, case, output, runtime):
            self.assertEqual(execution[-1], (case, "train"))
            self.assertEqual((output / MODEL).stat().st_mode & 0o777, 0o400)
            (runtime / "model").mkdir()
            (runtime / "model/model.json").write_bytes((output / MODEL).read_bytes())
            return model_digest(raw)

        with patch("ml_driver.stage_model", side_effect=handoff):
            results, records = execute_cases(Box(), root, root, staged, root, lambda: None, lambda *_: None)
        self.assertEqual(list(results), list(CASE_ORDER))
        self.assertEqual(execution, [(case, phase) for case in CASE_ORDER for phase in ("train", "predict")])
        self.assertEqual(len({result[phase + "_output_dir"] for result in results.values()
                              for phase in ML_ARGV}), len(records))

    def test_malformed_executable_or_nonfinite_model_is_rejected(self):
        self.assertEqual(len(model_digest(model_bytes())), 64)
        for raw in (b"\x80\x04.", b'{"a":1,"a":2}', model_bytes(weights=[float("nan")]),
                    model_bytes(intercept=True), model_bytes(fit_rows=-1), model_bytes(injected="data")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                model_digest(raw)

    def test_evidence_binds_policy_case_phase_and_model(self):
        def step(phase, files):
            return {"exit_code": 0, "argv": list(ML_ARGV[phase]),
                    "runtime_sha256": HASH, "files": dict.fromkeys(files, HASH)}

        evidence = {"version": "c05-execution-v1", "task_id": TASK_ID, "project_id": PROJECT_ID,
                    "policy_sha256": HASH, "case_order": list(CASE_ORDER), "cases": {
                        case: {"input_sha256": HASH, "model_sha256": HASH, "phases": {
                            "train": step("train", TRAIN_ARTIFACTS), "predict": step("predict", PREDICT_ARTIFACTS),
                        }} for case in CASE_ORDER}}
        verify_ml_evidence(evidence, HASH)
        for mapping, field, value in (
                ((), "task_id", "other"), ((), "policy_sha256", "b" * 64), ((), "case_order", list(CASE_ORDER[1:])),
                (("cases", "primary"), "model_sha256", "b" * 64),
                (("cases", "repeat", "phases", "train"), "argv", list(ML_ARGV["predict"])),
                (("cases", "empty", "phases", "predict"), "exit_code", False)):
            changed = deepcopy(evidence)
            target = changed
            for key in mapping:
                target = target[key]
            target[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_ml_evidence(changed, HASH)
