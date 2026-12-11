"""Opt-in tests against an isolated, disposable PostgreSQL instance."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from psycopg.errors import InsufficientPrivilege, UniqueViolation
from psycopg.rows import dict_row

from contracts.types import AgentOutcome, Check, GateReceipt, RunContext, Status
from controller import RunGuard, agent_event, invoke_agent, publish
from database import DatabaseSettings, read_password
from failure_diagnostics import DIRECTORY, MAX_RUNTIME_ERRORS, FailureDiagnostics
from main import app
from migrate import migrate
from projects import FIXTURE_ID
from runtime_diagnostics import AGENT_ERRORS
from sandbox import Execution
from workspace import PUBLIC_TESTS, WorkspaceTools
from worker import LostLease, Queue, acquire_worker, tick


@skipUnless(os.environ.get("B02_PG_INTEGRATION") == "1", "requires the isolated B02 PostgreSQL database")
class PostgresTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = DatabaseSettings(
            "127.0.0.1", int(os.environ.get("B02_TEST_PORT", "55432")),
            "mts_platform", "mts_platform", read_password("B02_TEST_ADMIN_FILE"),
        )
        cls.app_settings = replace(cls.admin, user="mts_app",
                                   password=read_password("B02_TEST_APP_FILE"))
        with cls.admin.connect() as db:
            if db.execute("SELECT to_regclass('mts.tasks')").fetchone()[0] is not None:
                raise RuntimeError("Integration tests require a clean, disposable PostgreSQL volume.")
        migrate(cls.admin, cls.app_settings.password)

    def setUp(self):
        with self.admin.connect() as db:
            db.execute("TRUNCATE mts.tasks, mts.runs, mts.events, mts.comments, mts.artifacts")
        self.enterContext(patch.dict(os.environ, {"B02_FIXTURE_MODE": "1"}))
        self.enterContext(patch("main.DatabaseSettings.from_env", return_value=self.app_settings))
        self.client = self.enterContext(TestClient(app))
        self.db = self.enterContext(self.app_settings.connect(autocommit=True, row_factory=dict_row))
        self.queue = Queue(self.db)

    def create(self, title="Test"):
        response = self.client.post("/api/v1/tasks", json={
            "title": title, "description": "Synthetic integration input", "project_id": FIXTURE_ID,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["task_id"]

    def task(self, task_id):
        return self.client.get(f"/api/v1/tasks/{task_id}").json()

    def run_view(self, run_id):
        return self.client.get(f"/api/v1/runs/{run_id}").json()

    def test_clean_schema_and_repeat_migration_preserves_data(self):
        task_id = self.create()
        migrate(self.admin, self.app_settings.password)
        with self.admin.connect() as db:
            self.assertEqual(db.execute("SELECT version FROM mts.schema_migrations").fetchall(),
                             [("001_platform.sql",), ("002_sandbox.sql",)])
        self.assertEqual(self.task(task_id)["status"], "queued")

    def test_app_user_cannot_create_or_modify_admin_tables(self):
        row = self.db.execute("""
            SELECT current_user AS app_role, rolsuper,
                   has_schema_privilege(current_user, 'mts', 'CREATE') AS can_create,
                   has_database_privilege(current_user, current_database(), 'TEMP') AS can_temp
            FROM pg_roles WHERE rolname = current_user
        """).fetchone()
        self.assertEqual(row, {"app_role": "mts_app", "rolsuper": False,
                               "can_create": False, "can_temp": False})
        for statement in (
            "CREATE TABLE mts.unauthorized (id int)",
            "CREATE TABLE public.unauthorized (id int)",
            "SELECT * FROM mts.schema_migrations",
            "DELETE FROM mts.tasks",
        ):
            with self.assertRaises(InsufficientPrivilege):
                self.db.execute(statement)

    def test_trusted_publication_and_human_decisions(self):
        for decision, status in (("accept", "accepted"), ("reject", "rejected")):
            with self.subTest(decision=decision):
                task_id = self.create(decision)
                job = self.queue.claim(FIXTURE_ID)
                self.assertTrue(self.queue.advance(job, Status.RUNNING))
                agent_event(self.queue, job, {"kind": "routed", "data": {"role": "analyst"}})
                self.assertTrue(self.queue.advance(job, Status.VALIDATING))
                receipt = GateReceipt("test-receipt", "f" * 64, (Check("typed_data", True),))
                guard = RunGuard(self.queue, job, Event(), 30)
                verify = f"/api/v1/tasks/{task_id}/review"
                request = {"decision": decision, "comment": "Review test"}
                self.assertEqual(self.client.post(verify, json=request).status_code, 409)
                with self.assertRaisesRegex(ValueError, "publication_artifacts_required"):
                    publish(self.queue, job, receipt, "a" * 40, [], guard)
                self.assertEqual(self.task(task_id)["status"], "validating")
                paths = ("report.md", "metrics.json", "changes.diff", "grader.json")
                files = [(name, "text/plain", b"test content") for name in paths]
                publish(self.queue, job, receipt, "a" * 40, files, guard)
                self.assertEqual(self.task(task_id)["status"], "ready_for_review")
                artifact_url = f"/api/v1/runs/{job.run_id}/artifacts"
                returned = self.client.get(artifact_url).json()["items"]
                self.assertEqual({item["name"] for item in returned}, set(paths))
                self.assertEqual(self.client.post(verify, json=request).json()["status"], status)
                self.assertEqual(self.run_view(job.run_id)["status"], status)
                self.assertEqual(self.client.post(verify, json=request).status_code, 409)

    def test_final_task_mapping_and_transactional_publication(self):
        from final_tasks import final_acceptance, final_tasks
        from project_flow import flow_for

        final_id = "final-etl-005"
        spec = final_tasks()[final_id]
        flow = flow_for(final_id)
        base = "a" * 40
        def unregister():
            with self.admin.connect() as db:
                db.execute("DELETE FROM mts.registered_projects WHERE project_id = %s", (final_id,))

        self.addCleanup(unregister)
        self.assertNotIn(final_id, {item["project_id"] for item in self.client.get("/api/v1/projects").json()["items"]})
        # Test fixture only. Real baseline verification remains on the worker entry path.
        self.db.execute("""
            INSERT INTO mts.registered_projects
                (project_id, title, description, base_repo, base_commit_sha, evaluation_dir, allowed_paths,
                 acceptance, evaluation_task, materialization)
            VALUES (%s, %s, %s, '/fixture/repo', %s, '/fixture/private', %s, %s, %s, '{}'::jsonb)
        """, (final_id, spec["title"], spec["description"], base, spec["allowed_paths"],
              list(final_acceptance(spec)), final_id))
        reply = self.client.post("/api/v1/tasks", json={"project_id": final_id, "title": "Override",
                                                        "description": "Untrusted alternate requirements"})
        self.assertEqual(reply.status_code, 201)
        task = reply.json()
        self.assertEqual(task["description"], spec["description"])
        self.assertEqual(task["project_id"], final_id)
        self.assertNotIn("/fixture/private", reply.text)
        job = self.queue.claim(final_id)
        self.assertEqual((job.task.task_id, job.base_commit_sha), (task["task_id"], base))
        self.assertTrue(self.queue.advance(job, Status.RUNNING))
        agent_event(self.queue, job, {"kind": "routed", "data": {"role": "engineer"}},
                    expected_role=flow.role)
        self.assertTrue(self.queue.advance(job, Status.VALIDATING))
        guard = RunGuard(self.queue, job, Event(), 30)
        receipt = GateReceipt("receipt", "a" * 64, (Check("trusted_verification", True),),
                              {"execution_verified": 1, "fixture_mode": 0})
        commit = "b" * 40
        content = b"synthetic publication bytes"
        files = [(name, "text/plain", content) for name in sorted(flow.publication_names - {"grader.json"})]
        proof = {"task_id": task["task_id"], "run_id": str(job.run_id), "final_task_id": final_id,
                 "base_commit_sha": base, "candidate_sha256": receipt.candidate_sha256, "commit_sha": commit,
                 "receipt_id": receipt.receipt_id,
                 "artifact_sha256": {name: sha256(value).hexdigest() for name, _, value in files}}
        artifacts_url = f"/api/v1/runs/{job.run_id}/artifacts"
        forged = ("grader.json", "application/json", json.dumps(proof | {"final_task_id": "final-etl-004"}).encode())
        with self.assertRaisesRegex(ValueError, "publication binding"):
            publish(self.queue, job, receipt, commit, [*files, forged], guard)
        self.assertEqual(self.client.get(artifacts_url).json()["items"], [])
        good = ("grader.json", "application/json", json.dumps(proof).encode())
        publish(self.queue, job, receipt, commit, [*files, good], guard)
        self.assertEqual(self.task(task["task_id"])["status"], "ready_for_review")
        self.assertEqual(self.run_view(job.run_id)["result"]["commit_sha"], commit)
        self.assertEqual({row["name"] for row in self.client.get(artifacts_url).json()["items"]},
                         flow.publication_names)

    def test_creation_trusted_config_and_stable_list_filters(self):
        one, two, three = [self.create(title) for title in ("One", "Two", "Three")]
        projects = self.client.get("/api/v1/projects").json()["items"]
        self.assertIn(FIXTURE_ID, {project["project_id"] for project in projects})
        row = self.db.execute("SELECT allowed_paths, acceptance FROM mts.tasks WHERE task_id = %s",
                              (one,)).fetchone()
        self.assertEqual(row["allowed_paths"], ["reports/"])
        self.assertTrue(row["acceptance"])
        response = self.client.get(f"/api/v1/tasks?limit=1&offset=1&status=queued&project_id={FIXTURE_ID}")
        self.assertEqual([item["task_id"] for item in response.json()["items"]], [two])
        self.assertEqual(self.client.get("/api/v1/tasks?status=failed").json()["items"], [])
        self.assertEqual(self.client.get(f"/api/v1/tasks/{three}").json()["run_id"], None)
        self.assertEqual(self.client.get(f"/api/v1/tasks/{uuid4()}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/runs/{uuid4()}").status_code, 404)

    def test_atomic_claim_and_independent_worker_lock(self):
        first, second = self.create("First"), self.create("Second")
        self.assertTrue(acquire_worker(self.db))
        with self.app_settings.connect(autocommit=True, row_factory=dict_row) as other:
            self.assertFalse(acquire_worker(other))
        self.db.execute("SELECT pg_advisory_unlock_all()")
        with self.app_settings.connect(autocommit=True, row_factory=dict_row) as other:
            self.assertTrue(acquire_worker(other))

        barrier = Barrier(2)

        def claim():
            with self.app_settings.connect(autocommit=True, row_factory=dict_row) as db:
                barrier.wait(timeout=5)
                return Queue(db).claim(FIXTURE_ID)

        with ThreadPoolExecutor(2) as pool:
            jobs = list(pool.map(lambda _: claim(), range(2)))
        self.assertEqual([job.task.task_id for job in jobs if job], [first])
        self.assertEqual(self.task(first)["status"], "routing")
        self.assertEqual(self.task(second)["status"], "queued")
        self.assertIsNone(self.queue.claim(FIXTURE_ID))

    def test_lease_fencing_and_recovery(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        self.queue.recover()
        self.assertEqual(self.task(task_id)["status"], "routing")
        self.assertFalse(self.queue.renew(job))
        self.db.execute("UPDATE mts.runs SET lease_expires_at = clock_timestamp() WHERE run_id = %s",
                        (job.run_id,))
        with self.assertRaises(LostLease):
            self.queue.advance(job, Status.RUNNING)
        self.queue.recover()
        self.queue.recover()
        self.assertEqual(self.run_view(job.run_id)["result"]["error"], "lease_expired")
        self.assertEqual(self.task(task_id)["status"], "failed")
        self.assertIsNone(self.queue.claim(FIXTURE_ID))

    def test_stale_lease_respects_committed_cancellation(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        self.assertEqual(self.client.post(f"/api/v1/tasks/{task_id}/cancel").status_code, 202)
        self.db.execute("UPDATE mts.runs SET lease_expires_at = clock_timestamp() WHERE run_id = %s",
                        (job.run_id,))
        self.queue.recover()
        self.assertEqual(self.task(task_id)["status"], "cancelled")
        self.assertEqual(self.run_view(job.run_id)["result"]["error"], "cancel_requested")

    def test_queued_cancel_is_separate_and_terminal_is_immutable(self):
        task_id = self.create()
        url = f"/api/v1/tasks/{task_id}/cancel"
        self.assertEqual(self.client.post(url).status_code, 202)
        self.assertEqual(self.client.post(url).json()["status"], "queued")
        self.assertIsNone(self.queue.claim(FIXTURE_ID))
        self.queue.recover()
        self.assertEqual(self.task(task_id)["status"], "cancelled")
        self.assertIsNone(self.task(task_id)["run_id"])
        self.assertEqual(self.client.post(url).status_code, 409)

    def test_active_cancel_wins_and_event_pages_are_monotonic(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        for target in (Status.RUNNING, Status.VALIDATING, Status.RUNNING):
            self.assertTrue(self.queue.advance(job, target))
        with self.assertRaises(ValueError):
            self.queue.advance(job, Status.READY)
        response = self.client.post(f"/api/v1/tasks/{task_id}/cancel")
        self.assertEqual((response.status_code, response.json()["status"]), (202, "running"))
        self.queue.finish_failure(job, "runner_error")
        self.assertEqual(self.run_view(job.run_id)["status"], "cancelled")
        url = f"/api/v1/runs/{job.run_id}/events"
        first = self.client.get(url + "?limit=2").json()
        second = self.client.get(url + "?after=2&limit=100").json()
        self.assertEqual((first["next_after"], second["next_after"]), (2, 5))
        self.assertEqual([event["seq"] for event in first["items"] + second["items"]], list(range(1, 6)))
        self.assertEqual(second["items"][-1]["data"]["status"], "cancelled")
        self.assertEqual(self.client.get(url + "?after=5").json(), {"items": [], "next_after": 5})
        with self.assertRaises(UniqueViolation):
            self.db.execute("""
                INSERT INTO mts.events (run_id, seq, kind, message, data)
                VALUES (%s, 1, 'status', 'duplicate', '{}')
            """, (job.run_id,))

    def test_routing_diagnostics_survive_postgres_and_the_events_api(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        route = {"selected_role": "ml_engineer", "supported": True, "supported_type": "boolean",
                 "reason_category": "within_scope", "allowed_capabilities": ["campaign_metrics"],
                 "refusal_category": "routing_role_project_mismatch",
                 "classification_attempt": 2, "classification_limit": 2}
        limit = {"limit_reached": True, "refusal_category": "routing_role_project_mismatch",
                 "classification_attempt": 2, "classification_limit": 2}
        agent_event(self.queue, job, {"kind": "status", "data": {"routing": route | {"raw": "discard"}}})
        agent_event(self.queue, job, {"kind": "error", "message": "Routing classification limit reached",
                                       "data": {"routing": limit}})
        agent_event(self.queue, job, {"kind": "model_usage", "data": {
            "http_status": 429, "error": "rate_limited", "body": "discard",
        }})
        response = self.client.get(f"/api/v1/runs/{job.run_id}/events?after=1")
        self.assertEqual(response.status_code, 200)
        events = response.json()["items"]
        self.assertEqual([event["data"] for event in events], [
            {"routing": route}, {"routing": limit},
            {"http_status": 429, "error": "rate_limited",
             "prompt_tokens": None, "completion_tokens": None, "total_tokens": None},
        ])
        self.assertIsNone(self.run_view(job.run_id)["role"])
        self.assertEqual(self.task(task_id)["status"], "routing")

    def test_agent_runtime_errors_reach_postgres_rest_and_private_diagnostics(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        self.assertTrue(self.queue.advance(job, Status.RUNNING))
        context = RunContext(str(job.run_id), job.task, "a" * 40, max_calls=3)
        operator = FailureDiagnostics()
        process = Mock()
        process.poll.return_value = 0
        private = "synthetic private response not for persistence"
        phases = (
            ("initialization", "initialization"), ("routing", "routing"),
            ("discovery_model", "discovery"), ("execution_model", "execution"),
            ("implementation_plan", "planning"), ("model_decode", "discovery"),
            ("tool_validation", "discovery"), ("tool_dispatch", "execution"),
            ("tool_result", "execution"), ("report_write", "finalization"),
            ("gate_check", "finalization"), ("finalize", "finalization"),
        )
        expected = []
        messages = []
        for index, code in enumerate(sorted(AGENT_ERRORS)):
            stage, phase = phases[index % len(phases)]
            runtime = {"code": code, "stage": stage, "phase": phase, "recoverable": True,
                       "correction_attempt": 1, "correction_limit": 2, "model_attempts": 3,
                       "tool_name": "read_file", "exception_type": "AgentError"}
            expected.append(runtime)
            messages.append({"action": "emit", "kind": "error", "message": private,
                             "data": {"runtime": runtime | {"arguments": private}, "raw": private}})
        terminal = {"code": "empty_model_response", "stage": "model_decode", "phase": "discovery",
                    "recoverable": False, "tool_name": None}
        expected.append(terminal)
        messages.extend([
            {"action": "emit", "kind": "error", "message": private, "data": {"runtime": terminal | {
                "model_attempts": 4, "exception_type": private, "correction_attempt": True, "traceback": private,
            }}},
            {"action": "emit", "kind": "error", "message": private, "data": {"runtime": {"code": private}}},
            {"action": "outcome", "result": {"succeeded": False, "role": None, "receipt_id": None,
                                            "report_path": None, "error": terminal["code"], "raw": private}},
        ])
        with patch("controller.subprocess.Popen", return_value=process), \
                patch("controller.agent_messages", return_value=iter(messages)), patch("controller.send"):
            outcome = invoke_agent(Path("unused"), context, Mock(), Mock(), self.queue, job, lambda: None,
                                   diagnostics=operator)
        self.assertEqual(outcome.error, terminal["code"])
        self.assertEqual(self.queue.finish_failure(job, outcome.error), Status.FAILED)
        self.assertEqual(self.run_view(job.run_id)["result"]["error"], terminal["code"])

        response = self.client.get(f"/api/v1/runs/{job.run_id}/events?after=2&limit=100")
        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual([item["message"] for item in items[:-2]], [record["code"] for record in expected])
        self.assertEqual([item["data"] for item in items[:-2]], [
            {"error": record["code"], "runtime": record} for record in expected
        ])
        self.assertEqual(items[-2]["data"], {"error": "agent_failed"})
        self.assertEqual(items[-1]["data"], {"status": "failed", "code": terminal["code"]})
        self.assertNotIn(private, response.text)

        with TemporaryDirectory() as external:
            state = Path(external)
            operator.save(state, task_id, job.run_id, outcome.error)
            log = (state / DIRECTORY / f"unverified-{job.run_id}.json").read_text()
        self.assertNotIn(private, log)
        record = json.loads(log)
        self.assertEqual(record["error"], terminal["code"])
        self.assertEqual(record["runtime"], expected[-MAX_RUNTIME_ERRORS:])
        self.assertEqual(record["omitted_runtime_errors"], len(expected) - MAX_RUNTIME_ERRORS)

    def test_context_patch_and_transport_diagnostics_round_trip(self):
        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        self.assertTrue(self.queue.advance(job, Status.RUNNING))
        context = RunContext(str(job.run_id), job.task, "a" * 40, max_repairs=5)
        operator = FailureDiagnostics()
        process = Mock()
        process.poll.return_value = 0
        private = "synthetic sensitive content"
        statuses = [
            {"context_bytes": 70000, "context_categories": {"user": 60000, "functions": 2000}},
            {"context_bytes": 40000, "context_categories": {"old_history": 70000, "sources": 17000},
             "history_reset": True},
            {"transport_category": "protocol"},
        ]
        patch_runtime = {
            "code": "patch_context_mismatch", "stage": "tool_validation", "reason": "multiple_matches",
            "match_count": 2, "current_source_sha256": sha256(b"public source bytes").hexdigest(),
        }
        terminal = {"code": "repeated_failed_patch", "stage": "tool_validation"}
        messages = [
            {"action": "emit", "kind": "status", "data": {"context_bytes": 70000,
             "context_categories": {"user": 60000, "functions": 2000, private: 5}, "body": private}},
            {"action": "emit", "kind": "status", "data": {"context_bytes": 40000, "history_reset": True,
             "categories": {"old_history": 70000, "sources": 17000, "diagnostic": private}}},
            {"action": "emit", "kind": "status", "data": {"transport_category": "protocol", "http_body": private}},
            {"action": "emit", "kind": "error", "data": {
                "runtime": patch_runtime | {"current_source": private, "old": private, "new": private},
            }},
            {"action": "emit", "kind": "error", "data": {"runtime": terminal, "raw": private}},
            {"action": "outcome", "result": {"succeeded": False, "role": None,
             "receipt_id": None, "report_path": None, "error": terminal["code"]}},
        ]
        for message in messages[:-1]:
            message["message"] = private
        with patch("controller.subprocess.Popen", return_value=process), \
                patch("controller.agent_messages", return_value=iter(messages)), patch("controller.send"):
            outcome = invoke_agent(Path("unused"), context, Mock(), Mock(), self.queue, job, lambda: None,
                                   diagnostics=operator)
        self.assertEqual(outcome.error, terminal["code"])
        self.assertEqual(self.queue.finish_failure(job, outcome.error), Status.FAILED)
        self.assertEqual(self.run_view(job.run_id)["result"]["error"], terminal["code"])
        response = self.client.get(f"/api/v1/runs/{job.run_id}/events?after=2")
        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual([item["data"] for item in items[:-1]], [
            *statuses, {"error": patch_runtime["code"], "runtime": patch_runtime},
            {"error": terminal["code"], "runtime": terminal},
        ])
        self.assertNotIn(private, response.text)
        with TemporaryDirectory() as external:
            state = Path(external)
            operator.save(state, task_id, job.run_id, outcome.error)
            log = (state / DIRECTORY / f"unverified-{job.run_id}.json").read_text()
        self.assertNotIn(private, log)
        self.assertEqual(json.loads(log)["runtime_status"], statuses)
        self.assertEqual(json.loads(log)["runtime"], [patch_runtime, terminal])

    def test_public_command_and_repair_metadata_round_trip(self):
        from test_public_repair import ASSERTION, SECRET

        task_id = self.create()
        job = self.queue.claim(FIXTURE_ID)
        self.assertTrue(self.queue.advance(job, Status.RUNNING))
        context = RunContext(str(job.run_id), job.task, "a" * 40, max_repairs=5)
        box = Mock()
        box.execute.return_value = Execution(1, ASSERTION + SECRET, {})
        tools = WorkspaceTools(Path("/candidate"), ("src/",), box)
        operator = FailureDiagnostics()
        process = Mock()
        process.poll.return_value = 0
        request = {"name": "run_command", "args": {"argv": ["python", *PUBLIC_TESTS],
                                                   "cwd": ".", "timeout_s": 10}}
        fixed = {"code": "public_artifact_consistency_failed", "phase": "execution",
                 "stage": "tool_result", "correction_attempt": 5, "correction_limit": 5}
        messages = [
            {"action": "tool", "request": request},
            {"action": "emit", "kind": "tool_finished", "data": {
                "name": "run_command", "ok": False, "public_diagnostic": {"actual": SECRET}}},
            {"action": "emit", "kind": "error", "message": SECRET,
             "data": {"runtime": fixed, "public_mismatch": {"actual": SECRET}}},
            {"action": "outcome", "result": {"succeeded": False, "role": None,
                                            "receipt_id": None, "report_path": None, "error": fixed["code"]}},
        ]
        with patch("controller.subprocess.Popen", return_value=process), \
                patch("controller.agent_messages", return_value=iter(messages)), patch("controller.send") as send:
            outcome = invoke_agent(Path("unused"), context, tools, Mock(), self.queue, job, lambda: None,
                                   diagnostics=operator)
        self.assertEqual(send.call_args_list[0].args[1]["max_repairs"], 5)
        result = send.call_args_list[1].args[1]["data"]
        self.assertEqual(result["public_diagnostic"], {"visibility": "public", "test_path": "tests/test_analysis.py",
                         "test_name": "test_counts_delivered_rows", "expected": 3, "actual": 2})
        self.assertEqual(self.queue.finish_failure(job, outcome.error), Status.FAILED)
        self.assertEqual(self.run_view(job.run_id)["result"]["error"], fixed["code"])
        response = self.client.get(f"/api/v1/runs/{job.run_id}/events?after=2")
        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual([item["data"] for item in items[:3]], [
            {"name": "run_command", **result}, {"name": "run_command", "ok": False},
            {"error": fixed["code"], "runtime": fixed},
        ])
        self.assertNotIn(SECRET, response.text)
        self.assertEqual(operator.tools[0]["public_diagnostic"], result["public_diagnostic"])
        self.assertEqual(self.task(task_id)["status"], "failed")

    def test_fake_success_does_not_publish_ready_and_failure_is_sanitized(self):
        first = self.create()
        self.assertTrue(tick(self.queue, lambda *_: AgentOutcome(True, None)))
        task = self.task(first)
        self.assertEqual(task["status"], "failed")
        self.assertEqual(self.run_view(task["run_id"])["result"]["outcome"]["succeeded"], False)
        review = self.client.post(f"/api/v1/tasks/{first}/review",
                                  json={"decision": "accept", "comment": "Review"})
        self.assertEqual(review.status_code, 409)

        second = self.create()

        def failing(*_):
            raise RuntimeError("private runner details")

        tick(self.queue, failing)
        run_id = self.task(second)["run_id"]
        self.assertEqual(self.run_view(run_id)["result"]["error"], "runner_error")
        self.assertNotIn("private", self.client.get(f"/api/v1/runs/{run_id}/events").text)

    def test_artifacts_are_accessed_by_run_and_ids_only(self):
        task_id = self.create()
        tick(self.queue)
        run_id = UUID(self.task(task_id)["run_id"])
        artifact_id, content = uuid4(), b"<script>sample</script>"
        url = f"/api/v1/runs/{run_id}/artifacts"
        self.assertEqual(self.client.get(url).json(), {"items": []})
        with self.admin.connect() as db:
            db.execute("""
                INSERT INTO mts.artifacts (artifact_id, run_id, name, media_type, size_bytes, sha256, content)
                VALUES (%s, %s, 'report.html', 'text/html', %s, %s, %s)
            """, (artifact_id, run_id, len(content), sha256(content).hexdigest(), content))
        response = self.client.get(f"{url}/{artifact_id}")
        self.assertEqual(response.content, content)
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertEqual(self.client.get(f"/api/v1/runs/{uuid4()}/artifacts/{artifact_id}").status_code, 404)
