import { useEffect, useState } from "react";
import { readArtifact, resultsApi, type Artifact, type Grade, type Run, type Task } from "./api";

const roleLabels: Record<string, string> = {
  analyst: "Аналитик",
  engineer: "Инженер данных",
  ml_engineer: "ML-инженер",
};

const viewableFiles = new Set(["report.md", "changes.diff", "daily_campaign.csv", "predictions.csv"]);

const reviewedStatuses = new Set(["ready_for_review", "accepted", "rejected"]);

export function RunResult({ task, run, onReviewed }: { task: Task; run: Run; onReviewed: () => void }) {
  const runId = task.run_id!;
  const published = reviewedStatuses.has(task.status);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [grade, setGrade] = useState<Grade | null>(null);
  const [viewer, setViewer] = useState<{name: string; text: string} | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!published) return;
    const controller = new AbortController();
    const signal = controller.signal;
    resultsApi.artifacts(runId, signal).then(async response => {
      if (signal.aborted) return;
      setArtifacts(response.items);
      const verifier = response.items.find(item => item.name === "grader.json");
      if (verifier) {
        const body = await readArtifact(runId, verifier.artifact_id, signal);
        if (!signal.aborted) setGrade(JSON.parse(body) as Grade);
      }
    }).catch(() => {
      if (!signal.aborted) setError("Не удалось загрузить артефакты.");
    });
    return () => controller.abort();
  }, [runId, published]);

  async function review(decision: "accept" | "reject") {
    setBusy(true);
    setError("");
    try {
      await resultsApi.review(task.task_id, decision, comment);
      onReviewed();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Решение не сохранено.");
    } finally {
      setBusy(false);
    }
  }

  async function view(artifact: Artifact) {
    setError("");
    try {
      setViewer({name: artifact.name, text: await readArtifact(runId, artifact.artifact_id)});
    } catch {
      setError("Не удалось открыть артефакт.");
    }
  }

  return (
    <>
      {run.role && <p>Агент — {roleLabels[run.role] ?? run.role}</p>}
      {run.result?.error && task.status === "failed" && <p>Причина — {run.result.error}</p>}
      {published && <>
        <h4>Проверенный результат</h4>
        <p>Коммит — <code>{run.result?.commit_sha}</code></p>
        {grade && <>
          <p>Проверка — {grade.passed ? "пройдена" : "не пройдена"}</p>
          <p>SHA-256 кандидата — <code>{grade.candidate_sha256}</code></p>
          {grade.execution?.case_order && <ul aria-label="Изолированные запуски">
            {grade.execution.case_order.map(name => {
              const result = grade.execution?.cases[name];
              return <li key={name}>
                {name} — {result?.phases
                  ? `train ${result.phases.train.exit_code} · predict ${result.phases.predict.exit_code}`
                  : `код ${result?.exit_code}`}
                {result?.state_source_case && " · состояние primary"}
              </li>;
            })}
          </ul>}
          <ul>{grade.checks.map(check => <li key={check.name}>{check.name} — {check.passed ? "пройдено" : "ошибка"}</li>)}</ul>
        </>}
        <ul>{artifacts.map(artifact => (
          <li key={artifact.artifact_id}>
            {viewableFiles.has(artifact.name) && (
              <button onClick={() => void view(artifact)}>Открыть {artifact.name}</button>
            )}{" "}
            <a href={resultsApi.url(runId, artifact.artifact_id)} download>Скачать {artifact.name}</a>
          </li>
        ))}</ul>
        {viewer && <section aria-label={viewer.name}><h4>{viewer.name}</h4><pre>{viewer.text}</pre></section>}
        {task.status === "ready_for_review" && <>
          <label>Комментарий к решению
            <input maxLength={10000} value={comment} onChange={event => setComment(event.target.value)} />
          </label>
          <p>
            <button disabled={busy} onClick={() => void review("accept")}>Принять</button>{" "}
            <button disabled={busy} onClick={() => void review("reject")}>Отклонить</button>
          </p>
        </>}
      </>}
      {error && <p role="alert">{error}</p>}
    </>
  );
}
