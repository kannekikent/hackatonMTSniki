"""The controller's supported educational projects, independent of model routing."""
from dataclasses import dataclass
from typing import Callable

from benchmark.etl_protocol import ALLOWED as ETL_ROOTS, PROJECT_ID as ETL, TASK_ID as ETL_TASK
from benchmark.etl_reference import ARTIFACTS as ETL_ARTIFACTS
from benchmark.grader import TASK_ID as ANALYTICS_TASK
from contracts.types import Role
from data_platform.materialize import materialize
from data_platform.materialize_etl import materialize as materialize_etl


ANALYTICS = "ads-analytics"
REPORTS = ("reports/metrics.json", "reports/report.md")
ANALYZE = ["src/analyze.py", "--input", "data/smoke.json", "--output-dir", "reports"]
PIPELINE = ["src/pipeline.py", "--input-dir", "data/raw", "--output-dir", "artifacts", "--report-dir", "reports"]


@dataclass(frozen=True)
class ProjectFlow:
    project_id: str
    task_id: str
    title: str
    role: Role
    roots: tuple[str, ...]
    artifacts: tuple[str, ...]
    command: list[str]
    materialize: Callable
    verifier: str

    @property
    def publication_names(self):
        return {name.rsplit("/", 1)[-1] for name in self.artifacts} | {"changes.diff", "grader.json"}


FLOWS = {
    ANALYTICS: ProjectFlow(ANALYTICS, ANALYTICS_TASK, "Аналитика рекламных событий", Role.ANALYST,
                           ("src/", "reports/"), REPORTS, ANALYZE, materialize, "C02"),
    ETL: ProjectFlow(ETL, ETL_TASK, "Рекламный ETL", Role.ENGINEER,
                     tuple(ETL_ROOTS), tuple(ETL_ARTIFACTS), PIPELINE, materialize_etl, "C03"),
}


def etl_command(input_path):
    return ("python", "-I", "-B", "src/pipeline.py", "--input-dir", input_path,
            "--output-dir", "/outputs/artifacts", "--report-dir", "/outputs/reports")
