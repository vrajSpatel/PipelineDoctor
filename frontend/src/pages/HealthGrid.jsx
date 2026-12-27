import { Link } from "react-router";
import { api } from "../api.js";
import { Card, ErrorBanner, HealthBadge, Loading, PageHeader } from "../components/ui.jsx";
import { usePolling } from "../hooks/usePolling.js";
import { CHECK_STATUS, HEALTH, checkTone, timeAgo } from "../lib/format.js";

function SummaryTile({ label, value, tone }) {
  const color = tone ? HEALTH[tone].text : "text-slate-900";
  return (
    <Card className="px-5 py-4">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-3xl font-semibold tabular ${color}`}>{value}</div>
    </Card>
  );
}

export function TableCard({ table }) {
  const h = HEALTH[table.health] ?? HEALTH.unknown;
  const failing = table.checks.filter((c) => c.status === "fail" || c.status === "error");
  return (
    <Link
      to={`/tables/${encodeURIComponent(table.key)}`}
      className="group block overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm transition hover:shadow-md"
      data-testid={`table-card-${table.key}`}
    >
      <div className={`h-1.5 ${h.bar}`} />
      <div className="p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="truncate font-mono text-sm font-semibold text-slate-900 group-hover:underline">
              {table.key}
            </div>
            <div className="mt-0.5 truncate text-xs text-slate-500">{table.description ?? table.table}</div>
          </div>
          <HealthBadge health={table.health} size="sm" />
        </div>

        <div className="mt-4 flex flex-wrap gap-1.5" aria-label="checks">
          {table.checks.map((c) => (
            <span
              key={c.name}
              title={`${c.name}: ${c.status}${c.message ? ` - ${c.message}` : ""}`}
              className={`h-2.5 w-6 rounded-full ${
                checkTone(c) === "yellow" ? "bg-amber-400" : (CHECK_STATUS[c.status]?.dot ?? "bg-slate-300")
              }`}
            />
          ))}
        </div>

        {failing.length > 0 ? (
          <ul className="mt-3 space-y-1">
            {failing.slice(0, 3).map((c) => (
              <li key={c.name} className="truncate text-xs">
                <span className={`font-medium ${checkTone(c) === "yellow" ? "text-amber-700" : "text-rose-700"}`}>
                  {c.name}
                </span>
                <span className="text-slate-500"> {c.message}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-xs text-slate-500">
            {table.health === "unknown" ? "Waiting for the first run" : `All ${table.checks.length} checks passing`}
          </p>
        )}

        <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
          <span>Last run {timeAgo(table.last_run_at)}</span>
          {table.open_incidents > 0 ? (
            <span className="font-medium text-rose-600">
              {table.open_incidents} open incident{table.open_incidents > 1 ? "s" : ""}
            </span>
          ) : (
            <span>every {table.schedule_seconds}s</span>
          )}
        </div>
      </div>
    </Link>
  );
}

export default function HealthGrid() {
  const { data: tables, error, loading } = usePolling(() => api.tables(), [], 5000);

  const counts = { green: 0, yellow: 0, red: 0, unknown: 0 };
  (tables ?? []).forEach((t) => {
    counts[t.health] = (counts[t.health] ?? 0) + 1;
  });
  const openIncidents = (tables ?? []).reduce((n, t) => n + t.open_incidents, 0);

  return (
    <div>
      <PageHeader
        title="Table health"
        subtitle="Green: every check passes. Yellow: a warning-level check fails. Red: a critical check fails or cannot run."
      />
      <ErrorBanner error={error} />
      <div className="mb-8 grid grid-cols-2 gap-4 md:grid-cols-4">
        <SummaryTile label="Healthy" value={counts.green} tone="green" />
        <SummaryTile label="Warning" value={counts.yellow} tone="yellow" />
        <SummaryTile label="Failing" value={counts.red} tone="red" />
        <SummaryTile label="Active incidents" value={openIncidents} />
      </div>
      {loading && !tables ? (
        <Loading />
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
          {(tables ?? []).map((t) => (
            <TableCard key={t.key} table={t} />
          ))}
        </div>
      )}
    </div>
  );
}
