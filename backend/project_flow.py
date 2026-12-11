"""The controller's supported educational projects, independent of model routing."""
from dataclasses import dataclass
from typing import Callable

from benchmark.etl_protocol import ALLOWED as ETL_ROOTS, PROJECT_ID as ETL, TASK_ID as ETL_TASK
from benchmark.etl_reference import ARTIFACTS as ETL_ARTIFACTS
from benchmark.ml_protocol import PROJECT_ID as ML, TASK_ID as ML_TASK, ALLOWED as ML_ROOTS, ARTIFACTS as ML_ARTIFACTS
from benchmark.grader import TASK_ID as ANALYTICS_TASK
from contracts.types import Role
from final_tasks import final_tasks
from data_platform.materialize import materialize
from data_platform.materialize_etl import materialize as materialize_etl
from data_platform.materialize_ml import materialize as materialize_ml
from ml_driver import PUBLIC_TRAIN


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
    final: dict | None = None

    @property
    def publication_names(self):
        return {name.rsplit("/", 1)[-1] for name in self.artifacts} | {"changes.diff", "grader.json"}


FLOWS = {
    ANALYTICS: ProjectFlow(ANALYTICS, ANALYTICS_TASK, "Аналитика рекламных событий", Role.ANALYST,
                           ("src/", "reports/"), REPORTS, ANALYZE, materialize, "C02"),
    ETL: ProjectFlow(ETL, ETL_TASK, "Рекламный ETL", Role.ENGINEER,
                     tuple(ETL_ROOTS), tuple(ETL_ARTIFACTS), PIPELINE, materialize_etl, "C03"),
    ML: ProjectFlow(ML, ML_TASK, "Рекламный ML · прогноз CTR", Role.ML_ENGINEER,
                    tuple(ML_ROOTS), tuple(ML_ARTIFACTS), PUBLIC_TRAIN, materialize_ml, "C05"),
}


def etl_command(input_path):
    return ("python", "-I", "-B", "src/pipeline.py", "--input-dir", input_path,
            "--output-dir", "/outputs/artifacts", "--report-dir", "/outputs/reports")


def flow_for(project_id):
    if project_id in FLOWS:
        return FLOWS[project_id]
    spec = final_tasks()[project_id]
    family = FLOWS[spec["project_id"]]
    return ProjectFlow(project_id, project_id, spec["title"], family.role, tuple(spec["allowed_paths"]),
                       tuple(spec["artifacts"]), spec["commands"][0][3:], None, "C06", spec)
