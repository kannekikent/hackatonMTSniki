export type TaskStatus = "queued" | "routing" | "running" | "validating"
  | "ready_for_review" | "accepted" | "rejected" | "failed" | "cancelled";

export interface Project {
  project_id: string;
  title: string;
  description: string;
}

export interface TaskInput {
  title: string;
  description: string;
  project_id: string;
}

export interface Task extends TaskInput {
  task_id: string;
  status: TaskStatus;
  run_id: string | null;
  created_at: string;
  updated_at: string;
  comment: string | null;
}

export interface RunEvent {
  seq: number;
  at: string;
  kind: string;
  message: string;
  data: Record<string, unknown>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, { cache: "no-store", ...init });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.message === "string" ? body.message : `HTTP ${response.status}`);
  }
  return response.json();
}

export const api = {
  projects: (signal?: AbortSignal) => request<{ items: Project[] }>("/projects", { signal }),
  tasks: (signal?: AbortSignal) => request<{ items: Task[] }>("/tasks", { signal }),
  task: (id: string, signal?: AbortSignal) => request<Task>("/tasks/" + encodeURIComponent(id), { signal }),
  events: (runId: string, after = 0, signal?: AbortSignal) =>
    request<{ items: RunEvent[]; next_after: number }>(
      "/runs/" + encodeURIComponent(runId) + "/events?after=" + after,
      { signal },
    ),
  create: (input: TaskInput) => request<Task>("/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  }),
  cancel: (id: string) => request<Task>("/tasks/" + encodeURIComponent(id) + "/cancel", { method: "POST" }),
};
