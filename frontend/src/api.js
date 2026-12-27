const BASE = import.meta.env.VITE_API_URL ?? "";

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* body was not JSON */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json();
}

const enc = encodeURIComponent;

export const api = {
  summary: () => request("/api/summary"),
  tables: () => request("/api/tables"),
  table: (key) => request(`/api/tables/${enc(key)}`),
  metrics: (key, hours = 6) => request(`/api/tables/${enc(key)}/metrics?hours=${hours}`),
  runs: (key, limit = 30) => request(`/api/tables/${enc(key)}/runs?limit=${limit}`),
  runNow: (key) => request(`/api/tables/${enc(key)}/run`, { method: "POST" }),
  acceptSchema: (key, check) =>
    request(`/api/tables/${enc(key)}/checks/${enc(check)}/accept-schema`, { method: "POST" }),
  incidents: (params = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return request(`/api/incidents${qs ? `?${qs}` : ""}`);
  },
  incident: (id) => request(`/api/incidents/${id}`),
  acknowledge: (id, by = "dashboard") =>
    request(`/api/incidents/${id}/acknowledge`, { method: "POST", body: JSON.stringify({ by }) }),
  resolve: (id, by = "dashboard") =>
    request(`/api/incidents/${id}/resolve`, { method: "POST", body: JSON.stringify({ by }) }),
  config: () => request("/api/config"),
};
