import { useEffect, useState, type FormEvent } from "react";
import { RunResult } from "./RunResult";
import { api, resultsApi, type Run, type Project, type RunEvent, type Task, type TaskStatus } from "./api";

const labels: Record<TaskStatus, string> = {
  queued: "В очереди",
  routing: "Маршрутизация",
  running: "Выполняется",
  validating: "Проверяется",
  ready_for_review: "Готова к проверке",
  accepted: "Принята",
  rejected: "Отклонена",
  failed: "Ошибка выполнения",
  cancelled: "Отменена",
};

const active = new Set<TaskStatus>(["queued", "routing", "running", "validating"]);

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Запрос не выполнен.";
}

export function TasksPanel() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selected, setSelected] = useState("");
  const [task, setTask] = useState<Task | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [actionError, setActionError] = useState("");
  const [pollError, setPollError] = useState("");
  const [busy, setBusy] = useState(false);
  const [cancelRequested, setCancelRequested] = useState<string | null>(null);

  useEffect(() => {
    const abort = new AbortController();
    Promise.all([api.projects(abort.signal), api.tasks(abort.signal)])
      .then(([projects, tasks]) => {
        setProjects(projects.items);
        setTasks(tasks.items);
      })
      .catch(error => {
        if (!abort.signal.aborted) {
          setActionError(errorMessage(error));
        }
      });
    return () => abort.abort();
  }, []);

  useEffect(() => {
    setTask(null);
    setRun(null);
    setEvents([]);
    setPollError("");
    if (!selected) {
      return;
    }
    const abort = new AbortController();
    let timer: number | undefined;
    let cursor = 0;

    async function poll() {
      let continuePolling = true;
      try {
        const current = await api.task(selected, abort.signal);
        if (abort.signal.aborted) {
          return;
        }
        setTask(current);
        setTasks(items => items.map(item => item.task_id === selected ? current : item));
        let eventPagesRemain = false;
        if (current.run_id) {
          const [page, run] = await Promise.all([
            api.events(current.run_id, cursor, abort.signal),
            resultsApi.run(current.run_id, abort.signal),
          ]);
          if (abort.signal.aborted) {
            return;
          }
          setRun(run);
          cursor = page.next_after;
          eventPagesRemain = page.items.length === 100;
          setEvents(items => [...items, ...page.items]);
        }
        continuePolling = active.has(current.status) || eventPagesRemain;
        setPollError("");
      } catch (error) {
        if (!abort.signal.aborted) {
          setPollError(errorMessage(error));
        }
      }
      if (!abort.signal.aborted && continuePolling) {
        timer = window.setTimeout(poll, 1500);
      }
    }

    void poll();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, [selected, refresh]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setActionError("");
    try {
      const created = await api.create({
        title: String(values.get("title")),
        description: String(values.get("description")),
        project_id: String(values.get("project_id")),
      });
      setTasks(items => [created, ...items]);
      setSelected(created.task_id);
      form.reset();
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(id: string) {
    setActionError("");
    setCancelRequested(id);
    try {
      await api.cancel(id);
    } catch (error) {
      setActionError(errorMessage(error));
      setCancelRequested(null);
    }
  }

  return (
    <section aria-labelledby="tasks-heading">
      <h2 id="tasks-heading">Задачи</h2>
      {actionError && <p role="alert">{actionError}</p>}
      {projects === null && !actionError && <p>Загружаем проекты и задачи…</p>}
      {projects?.length === 0 && <p>Пока нет проектов, готовых к выполнению.</p>}
      {!!projects?.length && (
        <form onSubmit={create}>
          <label>Проект
            <select name="project_id" required>
              {projects.map(project => (
                <option key={project.project_id} value={project.project_id}>{project.title}</option>
              ))}
            </select>
          </label>
          <label>Название<input name="title" required maxLength={200} /></label>
          <label>Описание<textarea name="description" required maxLength={10000} rows={3} /></label>
          <button type="submit" disabled={busy}>{busy ? "Создаём…" : "Создать задачу"}</button>
        </form>
      )}
      <ul className="task-list">
        {tasks.map(item => (
          <li key={item.task_id}>
            <button type="button" onClick={() => setSelected(item.task_id)} aria-pressed={selected === item.task_id}>
              {item.title} · {labels[item.status]}
            </button>
          </li>
        ))}
      </ul>
      {pollError && <p role="alert">{pollError}</p>}
      {task && (
        <article>
          <h3>{task.title}</h3>
          <p>{task.description}</p>
          <p>Статус — {labels[task.status]}</p>
          {active.has(task.status) && (
            <button onClick={() => void cancel(task.task_id)} disabled={task.task_id === cancelRequested}>
              {task.task_id === cancelRequested ? "Отмена запрошена" : "Запросить отмену"}
            </button>
          )}
          {task.run_id && run && (
            <RunResult key={task.run_id} task={task} run={run} onReviewed={() => setRefresh(value => value + 1)} />
          )}
          <h4>События запуска</h4>
          {events.length ? (
            <ol>
              {events.map(event => <li key={event.seq}>{event.kind} — {event.message}</li>)}
            </ol>
          ) : <p>Событий пока нет.</p>}
        </article>
      )}
    </section>
  );
}
