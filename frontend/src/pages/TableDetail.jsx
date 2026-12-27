import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api.js";
import MetricChart from "../components/MetricChart.jsx";
import {
  Button,
  Card,
  Empty,
  ErrorBanner,
  HealthBadge,
  IncidentStatusPill,
  Loading,
  PageHeader,
  SeverityTag,
  StatusPill,
} from "../components/ui.jsx";
import { usePolling } from "../hooks/usePolling.js";
import { timeAgo } from "../lib/format.js";

const RANGES = [
  { hours: 1, label: "1h" },
  { hours: 6, label: "6h" },
  { hours: 24, label: "24h" },
  { hours: 24 * 7, label: "7d" },
];

// Metrics that are always flat lines and add little to the charts page.
const HIDDEN_METRICS = new Set(["column_count"]);

// Most useful charts first: volume, freshness, null rates, then the rest.
const PRIORITY = [/^row_count$/, /^age_minutes$/, /^null_rate\./, /\.mean$/, /^duplicate_keys$/, /unseen_values$/];
function priority(metric) {
  const i = PRIORITY.findIndex((re) => re.test(metric));
  return i === -1 ? PRIORITY.length : i;
}

export default function TableDetail() {
  const { key } = useParams();
  const [hours, setHours] = useState(6);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState(null);

  const table = usePolling(() => api.table(key), [key], 5000);
  const metrics = usePolling(() => api.metrics(key, hours), [key, hours], 10000);
  const incidents = usePolling(() => api.incidents({ table: key, limit: 50 }), [key], 5000);

  async function act(fn) {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      await Promise.all([table.refresh(), metrics.refresh(), incidents.refresh()]);
    } catch (err) {
      setActionError(err);
    } finally {
      setBusy(false);
    }
  }

  if (table.loading && !table.data) return <Loading />;
  if (!table.data) return <ErrorBanner error={table.error} />;
  const t = table.data;
  const series = (metrics.data ?? [])
    .filter((s) => !HIDDEN_METRICS.has(s.metric))
    .sort((a, b) => priority(a.metric) - priority(b.metric) || a.metric.localeCompare(b.metric));
  const active = (incidents.data ?? []).filter((i) => i.status !== "resolved");

  return (
    <div>
      <div className="mb-2 text-sm text-slate-500">
        <Link to="/" className="hover:underline">
          Health
        </Link>{" "}
        / <span className="font-mono">{t.key}</span>
      </div>
      <PageHeader
        title={<span className="font-mono">{t.key}</span>}
        subtitle={
          <>
            {t.description}
            {t.owner && <> &middot; owner <span className="font-medium">{t.owner}</span></>}
            {" "}&middot; runs every {t.schedule_seconds}s &middot; last run {timeAgo(t.last_run_at)}
          </>
        }
        actions={
          <>
            <HealthBadge health={t.health} />
            <Button variant="primary" disabled={busy} onClick={() => act(() => api.runNow(key))}>
              {busy ? "Running..." : "Run checks now"}
            </Button>
          </>
        }
      />
      <ErrorBanner error={table.error || actionError} />

      {active.length > 0 && (
        <Card className="mb-6 border-rose-200 bg-rose-50/40 p-4">
          <div className="mb-2 text-sm font-semibold text-rose-800">Active incidents</div>
          <ul className="space-y-1.5">
            {active.map((i) => (
              <li key={i.id} className="flex items-center gap-3 text-sm">
                <IncidentStatusPill status={i.status} />
                <Link to={`/incidents/${i.id}`} className="truncate font-medium text-slate-800 hover:underline">
                  #{i.id} {i.title}
                </Link>
                <span className="ml-auto shrink-0 text-xs text-slate-500">opened {timeAgo(i.opened_at)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card className="mb-8 overflow-hidden">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-4 py-2.5 font-medium">Check</th>
              <th className="px-4 py-2.5 font-medium">Status</th>
              <th className="px-4 py-2.5 font-medium">Observed</th>
              <th className="px-4 py-2.5 font-medium">Expected</th>
              <th className="px-4 py-2.5 font-medium">Last run</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {t.checks.map((c) => (
              <tr key={c.name} className="align-top">
                <td className="px-4 py-3">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-slate-900">{c.name}</span>
                    <SeverityTag severity={c.severity} />
                  </div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    {c.type}
                    {c.description && <> &middot; {c.description}</>}
                  </div>
                </td>
                <td className="px-4 py-3">
                  <StatusPill status={c.status} />
                  {c.type === "schema_drift" && c.status === "fail" && (
                    <Button
                      size="sm"
                      className="mt-2"
                      disabled={busy}
                      onClick={() => act(() => api.acceptSchema(key, c.name))}
                      title="The change was intended: make the live schema the new baseline"
                    >
                      Accept new schema
                    </Button>
                  )}
                </td>
                <td className="max-w-xs px-4 py-3 text-xs text-slate-700">{c.observed ?? c.message ?? "-"}</td>
                <td className="max-w-xs px-4 py-3 text-xs text-slate-500">{c.expected ?? "-"}</td>
                <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                  {timeAgo(c.last_run_at)}
                  {c.duration_ms != null && <div className="text-slate-400">{Math.round(c.duration_ms)} ms</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-900">Metric history</h2>
        <div className="flex rounded-lg bg-slate-100 p-0.5">
          {RANGES.map((r) => (
            <button
              key={r.hours}
              type="button"
              onClick={() => setHours(r.hours)}
              className={`rounded-md px-3 py-1 text-xs font-medium ${
                hours === r.hours ? "bg-white text-slate-900 shadow-sm" : "text-slate-500"
              }`}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>
      <p className="mb-4 text-xs text-slate-500">
        Line: measured value. Green band: the range the check expected. Red dots: failing runs. Dashed red
        lines: incident opened.
      </p>
      {metrics.loading && !metrics.data ? (
        <Loading />
      ) : series.length === 0 ? (
        <Card>
          <Empty>No metrics in this time range yet.</Empty>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
          {series.map((s) => (
            <MetricChart key={`${s.check_name}/${s.metric}`} series={s} incidents={incidents.data ?? []} />
          ))}
        </div>
      )}
    </div>
  );
}
