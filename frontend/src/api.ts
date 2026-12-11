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

export class ApiError extends Error {
  code: string | null;

  constructor(message: string, code: string | null) {
    super(message);
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, { cache: "no-store", ...init });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      typeof body?.message === "string" ? body.message : `HTTP ${response.status}`,
      typeof body?.code === "string" ? body.code : null,
    );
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

export interface Run {
  role: "analyst" | "engineer" | "ml_engineer" | null;
  started_at: string;
  finished_at: string | null;
  status: TaskStatus;
  result: { commit_sha: string | null; receipt_id: string | null; error: string | null } | null;
}

export interface Artifact {
  artifact_id: string;
  name: string;
}

export interface Grade {
  passed: boolean;
  checks: { name: string; passed: boolean; detail: string }[];
  candidate_sha256: string;
}

function runPath(id: string) {
  return "/runs/" + encodeURIComponent(id);
}

export const resultsApi = {
  run: (id: string, signal?: AbortSignal) => request<Run>(runPath(id), { signal }),
  artifacts: (id: string, signal?: AbortSignal) =>
    request<{ items: Artifact[] }>(runPath(id) + "/artifacts", { signal }),
  url: (runId: string, artifactId: string) =>
    "/api/v1" + runPath(runId) + "/artifacts/" + encodeURIComponent(artifactId),
  review: (id: string, decision: "accept" | "reject", comment: string) =>
    request<Task>("/tasks/" + encodeURIComponent(id) + "/review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, comment }),
    }),
};

export async function readArtifact(runId: string, artifactId: string, signal?: AbortSignal) {
  const response = await fetch(resultsApi.url(runId, artifactId), { cache: "no-store", signal });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return response.text();
}
