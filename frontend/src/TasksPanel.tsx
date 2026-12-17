import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { RunResult } from "./RunResult";
import { api, resultsApi, type Run, type Project, type RunEvent, type Task } from "./api";
import {
  activeStatuses, assignmentReason, durationLabel, eventLabel, eventTime, isFinalProject,
  publishedStatuses, requestError, roleLabels, runError, statusLabels,
} from "./demo";

type Section = "final" | "dev";
type Tab = "activity" | "result";

function belongsTo(projectId: string, section: Section): boolean {
  return isFinalProject(projectId) === (section === "final");
}

function RunDuration({ run, active }: { run: Run; active: boolean }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active || run.finished_at) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active, run.finished_at]);
  const duration = durationLabel(run.started_at, run.finished_at, active ? now : null);
  return duration && <span className="run-duration">Время выполнения <strong>{duration}</strong></span>;
}

export function TasksPanel() {
  const [section, setSection] = useState<Section>("dev");
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [creating, setCreating] = useState(false);
  const [projectId, setProjectId] = useState("");
  const [selected, setSelected] = useState("");
  const [task, setTask] = useState<Task | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [catalogRefresh, setCatalogRefresh] = useState(0);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [catalogError, setCatalogError] = useState("");
  const [actionError, setActionError] = useState("");
  const [pollError, setPollError] = useState("");
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<Tab>("activity");
  const [cancelRequested, setCancelRequested] = useState<ReadonlySet<string>>(new Set());

  function selectTask(id: string) {
    if (id === selected) return;
    setSelected(id);
    setTask(null);
    setRun(null);
    setEvents([]);
    setPollError("");
    setTab("activity");
  }

  useEffect(() => {
    const abort = new AbortController();
    Promise.all([api.projects(abort.signal), api.tasks(abort.signal)])
      .then(([projects, tasks]) => {
        if (abort.signal.aborted) return;
        const initial = projects.items.some(project => isFinalProject(project.project_id)) ? "final" : "dev";
        setProjects(projects.items);
        setTasks(tasks.items);
        setSection(initial);
        setSelected(tasks.items.find(item => belongsTo(item.project_id, initial))?.task_id ?? "");
        setCatalogError("");
      })
      .catch(error => {
        if (!abort.signal.aborted) setCatalogError(requestError(error, "Не удалось загрузить список задач."));
      });
    return () => abort.abort();
  }, [catalogRefresh]);

  useEffect(() => {
    if (!selected) return;
    const abort = new AbortController();
    let timer: number | undefined;
    let cursor = 0;

    async function poll() {
      let continuePolling = true;
      try {
        const current = await api.task(selected, abort.signal);
        if (abort.signal.aborted) return;
        setTask(current);
        setTasks(items => items.map(item => item.task_id === selected ? current : item));
        continuePolling = activeStatuses.has(current.status);
        if (current.run_id) {
          const [page, currentRun] = await Promise.all([
            api.events(current.run_id, cursor, abort.signal),
            resultsApi.run(current.run_id, abort.signal),
          ]);
          if (abort.signal.aborted) return;
          setRun(currentRun);
          cursor = page.next_after;
          setEvents(items => [...items, ...page.items.filter(item => item.seq > (items.at(-1)?.seq ?? 0))]);
          continuePolling ||= page.items.length === 100;
        }
        setPollError("");
      } catch (error) {
        if (!abort.signal.aborted) {
          setPollError(requestError(error, "Не удалось обновить задачу. Повторяем подключение."));
          continuePolling = true;
        }
      }
      if (!abort.signal.aborted && continuePolling) timer = window.setTimeout(poll, 1500);
    }

    void poll();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, [selected, refresh]);

  const sectionProjects = projects?.filter(project => belongsTo(project.project_id, section)) ?? [];
  const selectedProject = sectionProjects.find(project => project.project_id === projectId);

  function switchSection(next: Section) {
    if (next === section || busy) return;
    setSection(next);
    setCreating(false);
    setActionError("");
    selectTask(tasks.find(item => belongsTo(item.project_id, next))?.task_id ?? "");
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedProject) return;
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setActionError("");
    try {
      const created = await api.create({
        title: section === "final" ? selectedProject.title : String(values.get("title")),
        description: section === "final" ? selectedProject.description : String(values.get("description")),
        project_id: selectedProject.project_id,
      });
      setTasks(items => [created, ...items]);
      selectTask(created.task_id);
      setCreating(false);
    } catch (error) {
      setActionError(requestError(error, "Не удалось создать задачу. Проверьте поля и повторите запрос."));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(id: string) {
    setActionError("");
    setCancelRequested(ids => new Set([...ids, id]));
    try {
      const updated = await api.cancel(id);
      setTasks(items => items.map(item => item.task_id === id ? updated : item));
    } catch (error) {
      setActionError(requestError(error, "Не удалось запросить отмену. Повторите запрос."));
      setCancelRequested(ids => new Set([...ids].filter(requested => requested !== id)));
    }
  }

  function reviewSaved(updated: Task) {
    setTask(current => current?.task_id === updated.task_id ? updated : current);
    setTasks(items => items.map(item => item.task_id === updated.task_id ? updated : item));
    setRefresh(value => value + 1);
  }

  function navigateTabs(event: KeyboardEvent, current: Tab) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? "activity" : event.key === "End" ? "result"
      : current === "activity" ? "result" : "activity";
    setTab(next);
    document.getElementById("tab-" + next)?.focus();
  }

  const roleReason = assignmentReason(events, run?.role ?? null);
  const sectionTasks = tasks.filter(item => belongsTo(item.project_id, section));

  return (
    <main className="workspace">
      <div className="workspace-heading">
        <h1>Задачи</h1>
        <button className="primary" type="button" disabled={!sectionProjects.length}
          aria-expanded={creating} aria-controls={creating ? "task-form" : undefined}
          onClick={() => { setProjectId(sectionProjects[0]?.project_id ?? ""); setActionError(""); setCreating(value => !value); }}>
          {creating ? "Закрыть форму" : "Создать задачу"}
        </button>
      </div>
      <nav className="switcher" aria-label="Раздел задач">
        <button aria-pressed={section === "final"} disabled={busy} onClick={() => switchSection("final")}>Финальные</button>
        <button aria-pressed={section === "dev"} disabled={busy} onClick={() => switchSection("dev")}>Разработка</button>
      </nav>
      {catalogError && <p className="notice" role="alert">{catalogError}{" "}
        <button type="button" onClick={() => setCatalogRefresh(value => value + 1)}>Повторить загрузку</button>
      </p>}
      {actionError && <p className="notice" role="alert">{actionError}</p>}
      {creating && (
        <form id="task-form" className="task-form" aria-label="Новая задача" onSubmit={create}>
          <label>{section === "final" ? "Задание" : "Проект"}
            <select value={projectId} onChange={event => setProjectId(event.target.value)} disabled={busy} required>
              {sectionProjects.map(project => <option key={project.project_id} value={project.project_id}>{project.title}</option>)}
            </select>
          </label>
          {section === "final" ? <p>{selectedProject?.description}</p> : <>
            <label>Название<input name="title" required maxLength={200} disabled={busy} /></label>
            <label>Описание<textarea name="description" rows={3} required maxLength={10000} disabled={busy} /></label>
          </>}
          <button className="primary" type="submit" disabled={busy || !selectedProject}>
            {busy ? "Ставим в очередь…" : "Поставить в очередь"}
          </button>
        </form>
      )}
      <div className="workspace-columns">
        <section className="task-queue" aria-label="Список задач">
          <h2>Список задач</h2>
          {projects === null && !catalogError && <p role="status">Загружаем задачи…</p>}
          {projects !== null && sectionTasks.length === 0 && <p className="muted">
            {sectionProjects.length ? "Задач пока нет." : "В этом разделе пока нет доступных проектов."}
          </p>}
          <ul className="task-list">
            {sectionTasks.map(item => (
              <li key={item.task_id}>
                <button type="button" onClick={() => { setActionError(""); selectTask(item.task_id); }}
                  aria-pressed={selected === item.task_id}>
                  <span>{item.title}</span><small>{statusLabels[item.status]}</small>
                </button>
              </li>
            ))}
          </ul>
        </section>
        <section className="task-detail" aria-label="Выбранная задача">
          {pollError && <p className="notice" role="alert">{pollError}</p>}
          {!task && !pollError && <p className="muted">
            {selected ? "Загружаем задачу…" : "Выберите задачу в списке."}
          </p>}
          {task && <>
            <div className="task-heading">
              <h2>{task.title}</h2>
              <span className="status-label" data-status={task.status}>{statusLabels[task.status]}</span>
            </div>
            <p className="task-meta">
              <span>Специализация <strong>{run?.role ? roleLabels[run.role] : activeStatuses.has(task.status)
                ? "Ожидает назначения" : "Не назначена"}</strong></span>
              {run && <RunDuration key={task.run_id} run={run} active={activeStatuses.has(task.status)} />}
            </p>
            {roleReason && <p className="role-reason"><strong>Причина назначения</strong> {roleReason}</p>}
            <div className="switcher" role="tablist" aria-label="Сведения о задаче">
              {(["activity", "result"] as const).map(item => (
                <button key={item} type="button" id={"tab-" + item} role="tab" aria-selected={tab === item}
                  aria-controls={"panel-" + item} tabIndex={tab === item ? 0 : -1}
                  onClick={() => setTab(item)} onKeyDown={event => navigateTabs(event, item)}>
                  {item === "activity" ? "Ход работы" : "Результат"}
                </button>
              ))}
            </div>
            <div className="tab-content" role="tabpanel" id="panel-activity" aria-labelledby="tab-activity" hidden={tab !== "activity"}>
              <h3>Задание</h3>
              <p className="task-description">{task.description}</p>
              {task.status === "failed" && <p className="notice">{runError(run?.result?.error)}</p>}
              {task.status === "validating" && <p className="verification">Идёт независимая проверка</p>}
              {activeStatuses.has(task.status) && <button type="button" disabled={cancelRequested.has(task.task_id)}
                onClick={() => void cancel(task.task_id)}>
                {cancelRequested.has(task.task_id) ? "Отмена запрошена" : "Запросить отмену"}
              </button>}
              <h3 className="journal-heading">Журнал запуска</h3>
              {events.length ? <ol className="timeline">
                {events.map(event => <li key={event.seq}>
                  <time dateTime={event.at}>{eventTime(event.at)}</time>
                  <span>{eventLabel(event)}</span>
                </li>)}
              </ol> : <p className="muted">Событий пока нет.</p>}
            </div>
            <div className="tab-content" role="tabpanel" id="panel-result" aria-labelledby="tab-result" hidden={tab !== "result"}>
              {publishedStatuses.has(task.status) && task.run_id
                ? <RunResult key={task.run_id} task={task} run={run} onReviewed={reviewSaved} />
                : <p className={task.status === "failed" ? "notice" : "muted"}>
                  {task.status === "failed" ? runError(run?.result?.error) : task.status === "cancelled"
                    ? "Запуск отменён." : "Результат появится после успешной независимой проверки."}
                </p>}
            </div>
          </>}
        </section>
      </div>
    </main>
  );
}
