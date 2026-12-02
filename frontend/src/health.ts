export type HealthStatus = "online" | "database-unavailable" | "offline";

export async function fetchHealth(signal: AbortSignal): Promise<HealthStatus> {
  try {
    const response = await fetch("/health", {
      cache: "no-store",
      signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
    });
    if (response.status === 200) {
      const body = await response.json();
      return body?.status === "ok" ? "online" : "offline";
    }
    if (response.status === 503) {
      const body = await response.json();
      if (body?.code === "database_unavailable") {
        return "database-unavailable";
      }
    }
  } catch {
    // Network failures, timeouts, and invalid JSON are unavailable states.
  }
  return "offline";
}
