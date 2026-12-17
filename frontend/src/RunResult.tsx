import { useEffect, useMemo, useState } from "react";
import { readArtifact, resultsApi, type Artifact, type Grade, type Run, type Task } from "./api";
import { requestError, statusLabels } from "./demo";
import { diffChunks } from "./diff";

const fileLabels = new Map([
  ["report.md", "Отчёт агента"],
  ["changes.diff", "Изменения кода"],
  ["metrics.json", "Метрики"],
  ["grader.json", "Данные независимой проверки"],
]);
const viewableFiles = new Set(["changes.diff", "metrics.json", "daily_campaign.csv", "predictions.csv"]);
const decisionLabels = { accept: "Принять", reject: "Отклонить" };
type Decision = keyof typeof decisionLabels;

function Report({ text }: { text: string }) {
  return <div className="report-text">
    {text.trim().split(/(?=^#{1,6}\s)/m).map((part, index) => {
      const match = /^(#{1,6})[ \t]+([^\n]+)\n?/.exec(part);
      const body = match ? part.slice(match[0].length).trim() : part.trim();
      return <div key={index}>
        {match && <h4>{match[2]}</h4>}
        {body && <p>{body}</p>}
      </div>;
    })}
  </div>;
}

export function RunResult({ task, run, onReviewed }: { task: Task; run: Run | null; onReviewed: (task: Task) => void }) {
  const runId = task.run_id!;
  const [artifacts, setArtifacts] = useState<Artifact[] | null>(null);
  const [grade, setGrade] = useState<Grade | null>(null);
  const [report, setReport] = useState<string | null>(null);
  const [reportError, setReportError] = useState("");
  const [gradeError, setGradeError] = useState("");
  const [artifactError, setArtifactError] = useState("");
  const [viewer, setViewer] = useState<{name: string; text: string} | null>(null);
  const highlightedDiff = useMemo(() => viewer?.name === "changes.diff" ? diffChunks(viewer.text) : null, [viewer]);
  const [previewError, setPreviewError] = useState("");
  const [comment, setComment] = useState("");
  const [savedComment, setSavedComment] = useState("");
  const [decision, setDecision] = useState<Decision | null>(null);
  const [busy, setBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;

    async function load() {
      const {items} = await resultsApi.artifacts(runId, signal);
      if (signal.aborted) return;
      setArtifacts(items);
      const reportFile = items.find(item => item.name === "report.md");
      const graderFile = items.find(item => item.name === "grader.json");
      if (reportFile) {
        void readArtifact(runId, reportFile.artifact_id, signal).then(text => {
          if (!signal.aborted) setReport(text);
        }).catch(() => {
          if (!signal.aborted) setReportError("Не удалось открыть отчёт агента.");
        });
      }
      if (graderFile) {
        void readArtifact(runId, graderFile.artifact_id, signal).then(text => {
          const parsed = JSON.parse(text) as Grade;
          if (!Array.isArray(parsed.checks) || typeof parsed.passed !== "boolean") throw new Error();
          if (!signal.aborted) setGrade(parsed);
        }).catch(() => {
          if (!signal.aborted) setGradeError("Не удалось прочитать данные независимой проверки.");
        });
      }
    }

    void load().catch(() => {
      if (!signal.aborted) setArtifactError("Не удалось загрузить список артефактов.");
    });
    return () => controller.abort();
  }, [runId]);

  async function review() {
    if (!decision || busy) return;
    setBusy(true);
    setReviewError("");
    try {
      const updated = await resultsApi.review(task.task_id, decision, comment);
      setSavedComment(comment.trim());
      setDecision(null);
      onReviewed(updated);
    } catch (reason) {
      setReviewError(requestError(reason, "Решение не сохранено. Повторите запрос."));
    } finally {
      setBusy(false);
    }
  }

  async function view(artifact: Artifact) {
    setPreviewError("");
    try {
      const text = await readArtifact(runId, artifact.artifact_id);
      setViewer({name: artifact.name, text});
    } catch {
      setPreviewError("Не удалось открыть файл.");
    }
  }

  const reportFile = artifacts?.find(item => item.name === "report.md");
  const graderFile = artifacts?.find(item => item.name === "grader.json");
  const passedChecks = grade?.checks.filter(check => check.passed === true).length;
  const commit = run?.result?.commit_sha;
  const reviewed = task.status === "accepted" || task.status === "rejected";

  return <>
    <section className="verification" aria-label="Независимая проверка" data-passed={grade?.passed}>
      <strong>Независимая проверка</strong>
      {grade ? <span>{grade.passed ? "Пройдена" : "Не пройдена"} · {passedChecks} из {grade.checks.length}</span>
        : <span>{gradeError || (artifactError || (artifacts && !graderFile) ? "Сводка недоступна" : "Загружаем сводку…")}</span>}
    </section>
    <section className="report" aria-labelledby="report-heading">
      <div className="section-heading">
        <h3 id="report-heading">Отчёт агента</h3>
        {reportFile && <a href={resultsApi.url(runId, reportFile.artifact_id)} download>Скачать отчёт</a>}
      </div>
      {report ? <Report text={report} /> : <p className="muted">
        {reportError || (artifactError || (artifacts && !reportFile) ? "Отчёт недоступен." : "Загружаем отчёт…")}
      </p>}
    </section>
    <section className="result-section" aria-labelledby="files-heading">
      <h3 id="files-heading">Артефакты</h3>
      {artifactError && <p className="notice" role="alert">{artifactError}</p>}
      {artifacts?.length === 0 && <p className="muted">Опубликованных файлов нет.</p>}
      <ul className="artifact-list">{artifacts?.filter(file => file.name !== "report.md").map(file => (
        <li key={file.artifact_id}>
          <div><strong>{fileLabels.get(file.name) ?? file.name}</strong>
            {fileLabels.has(file.name) && <small>{file.name}</small>}</div>
          <div className="file-actions">
            {viewableFiles.has(file.name) && <button type="button" onClick={() => void view(file)}>Открыть</button>}
            <a href={resultsApi.url(runId, file.artifact_id)} download aria-label={"Скачать " + file.name}>Скачать</a>
          </div>
        </li>
      ))}</ul>
      {previewError && <p className="notice" role="alert">{previewError}</p>}
      {viewer && <section className="preview" aria-label={viewer.name}>
        <div className="section-heading"><h4>{viewer.name}</h4>
          <button type="button" onClick={() => setViewer(null)}>Закрыть</button></div>
        {highlightedDiff ? <pre className="diff" tabIndex={0}><code>
          {highlightedDiff.map(({kind, text}, index) => <span key={index} data-diff={kind}>{text}</span>)}
        </code></pre> : <pre tabIndex={0}>{viewer.text}</pre>}
      </section>}
    </section>
    {(commit || grade?.candidate_sha256 || !!grade?.checks.length) && <details className="technical">
      <summary>Технические подробности</summary>
      {commit && <p>SHA коммита <code>{commit}</code></p>}
      {grade?.candidate_sha256 && <p>Digest кандидата <code>{grade.candidate_sha256}</code></p>}
      {grade?.checks.length ? <ul>
        {grade.checks.map((check, index) => <li key={index}>{check.name} — {check.passed ? "пройдено" : "ошибка"}</li>)}
      </ul> : null}
    </details>}
    <section className="review" aria-labelledby="review-heading">
      <h3 id="review-heading">Решение проверяющего</h3>
      {reviewed ? <p><strong>{statusLabels[task.status]}</strong>{savedComment && <> — {savedComment}</>}</p> : <>
        <label>Комментарий <span className="muted">(необязательно)</span>
          <textarea maxLength={10000} rows={2} value={comment} disabled={busy}
            onChange={event => setComment(event.target.value)} />
        </label>
        {decision && <p role="status">Подтвердите решение «{decisionLabels[decision].toLowerCase()}».</p>}
        <div className="review-actions">
          {decision ? <>
            <button type="button" disabled={busy} onClick={() => setDecision(null)}>Вернуться</button>
            <button type="button" className="primary" disabled={busy} onClick={() => void review()}>
              {busy ? "Сохраняем…" : "Подтвердить"}
            </button>
          </> : <>
            <button type="button" onClick={() => setDecision("reject")}>Отклонить</button>
            <button type="button" className="primary" onClick={() => setDecision("accept")}>Принять</button>
          </>}
        </div>
      </>}
      {reviewError && <p className="notice" role="alert">{reviewError}</p>}
    </section>
  </>;
}
