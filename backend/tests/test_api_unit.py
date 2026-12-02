import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg import OperationalError

from contracts.types import AgentOutcome, RunContext, Status, Task
from main import app
from projects import Project, load_projects
from worker import call_agent, ensure_transition


class ApiUnitTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        password = root / "password"
        password.write_text("test-only-value")
        self.enterContext(patch.dict(os.environ, {
            "POSTGRES_PASSWORD_FILE": str(password),
            "B02_FIXTURE_MODE": "0",
        }))
        self.client = self.enterContext(TestClient(app))

    def test_design_only_is_hidden_and_rejected(self):
        planned = Project("ads-analytics", "Planned", "", ("src/",), ("check",), None, False)
        with patch.object(app.state, "projects", {"ads-analytics": planned}):
            self.assertEqual(self.client.get("/api/v1/projects").json(), {"items": []})
            response = self.client.post("/api/v1/tasks", json={
                "title": "Analytics", "description": "Evaluate", "project_id": "ads-analytics",
            })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "project_unavailable")

    def test_ready_project_requires_trusted_policy_and_baseline(self):
        top = Path(self.enterContext(TemporaryDirectory()))
        project = top / "ads-analytics"
        project.mkdir()
        manifest = project / "project.json"
        spec = {"project_id": "ads-analytics", "status": "ready", "allowed_paths": ["src/"],
                "acceptance": ["Verify counts"], "base_commit_sha": "f" * 40}
        manifest.write_text(json.dumps(spec))
        self.assertTrue(load_projects(top)["ads-analytics"].runnable)
        for fields in ({"allowed_paths": "src"}, {"allowed_paths": ["../protected"]},
                       {"acceptance": "not-an-array"}, {"base_commit_sha": None}):
            manifest.write_text(json.dumps({**spec, **fields}))
            with self.assertRaises(ValueError):
                load_projects(top)

    def test_validation_contract(self):
        self.assertEqual(self.client.get("/api/v1/tasks?limit=101").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/tasks?offset=-1").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/tasks?status=unknown").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/tasks/not-a-uuid").json()["code"], "invalid_input")
        response = self.client.post("/api/v1/tasks", json={
            "title": " ", "description": "Evaluation", "project_id": "b02-smoke",
            "allowed_paths": ["protected/"],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {"code", "message"})

    def test_api_unavailable_does_not_expose_database_details(self):
        with patch("database.psycopg.connect", side_effect=OperationalError("private connection details")):
            response = self.client.get("/api/v1/tasks")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "database_unavailable")
        self.assertNotIn("private", response.text)

    def test_openapi_contract(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertEqual(set(paths["/api/v1/tasks"]), {"get", "post"})
        self.assertIn("201", paths["/api/v1/tasks"]["post"]["responses"])
        self.assertIn("202", paths["/api/v1/tasks/{task_id}/cancel"]["post"]["responses"])
        self.assertIn("503", paths["/api/v1/runs/{run_id}/events"]["get"]["responses"])

    def test_transition_function_uses_canonical_statuses(self):
        ensure_transition(Status.RUNNING, Status.VALIDATING)
        ensure_transition(Status.VALIDATING, Status.RUNNING)
        for terminal in (Status.FAILED, Status.CANCELLED, Status.ACCEPTED, Status.REJECTED):
            with self.assertRaises(ValueError):
                ensure_transition(terminal, Status.QUEUED)
        with self.assertRaises(ValueError):
            ensure_transition(Status.QUEUED, Status.READY)

    def test_agent_entry_import_is_lazy_and_ports_are_forwarded(self):
        context = RunContext("r", Task("t", "title", "details", "ads-analytics", ("src/",), ("check",)), "a" * 40)
        ports = tuple(object() for _ in range(3))
        with patch("worker.import_module") as loader:
            loader.return_value.run_agent.return_value = AgentOutcome(False, None)
            self.assertFalse(call_agent(context, *ports).succeeded)
            loader.assert_called_once_with("agent_core.entrypoint")
            loader.return_value.run_agent.assert_called_once_with(context, *ports)
