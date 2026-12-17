import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { fetchHealth, type HealthStatus } from "./health";
import { TasksPanel } from "./TasksPanel";
import "./style.css";

const statusText = {
  checking: "Проверяем подключение…",
  online: "Сервер и PostgreSQL доступны",
  "database-unavailable": "Сервер отвечает, PostgreSQL недоступен",
  offline: "Сервер недоступен",
} satisfies Record<HealthStatus | "checking", string>;

function App() {
  const [status, setStatus] = useState<keyof typeof statusText>("checking");

  useEffect(() => {
    const controller = new AbortController();
    let nextCheck: number;

    async function check() {
      const result = await fetchHealth(controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      setStatus(result);
      nextCheck = window.setTimeout(check, 5000);
    }

    void check();
    return () => {
      controller.abort();
      window.clearTimeout(nextCheck);
    };
  }, []);

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <span className="brand">MTS Digital ML Team</span>
          <p role="status" data-state={status}>{statusText[status]}</p>
        </div>
      </header>
      <TasksPanel />
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
