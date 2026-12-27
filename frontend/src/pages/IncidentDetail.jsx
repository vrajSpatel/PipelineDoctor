import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api.js";
import SampleRows from "../components/SampleRows.jsx";
import {
  Button,
  Card,
  ErrorBanner,
  IncidentStatusPill,
  Loading,
  PageHeader,
  SeverityTag,
} from "../components/ui.jsx";
import { usePolling } from "../hooks/usePolling.js";
import { formatDateTime, timeAgo } from "../lib/format.js";

const EVENT_STYLE = {
  opened: "bg-rose-500",
  acknowledged: "bg-amber-400",
  resolved: "bg-emerald-500",
  alert_sent: "bg-sky-500",
  alert_failed: "bg-rose-300",
  alert_suppressed: "bg-slate-300",
};

function SchemaDiff({ diff }) {
  const rows = [
    ...diff.removed.map((c) => ["removed", c]),
    ...diff.added.map((c) => ["added", c]),
    ...diff.renamed.map((r) => ["renamed", `${r.from} -> ${r.to}`]),
    ...diff.type_changed.map((t) => ["type changed", `${t.column}: ${t.from} -> ${t.to}`]),
  ];
  return (
    <ul className="space-y-1 font-mono text-xs">
      {rows.map(([kind, text]) => (
        <li key={`${kind}${text}`}>
          <span className="inline-block w-28 text-slate-500">{kind}</span>
          <span className="text-slate-900">{text}</span>
        </li>
      ))}
    </ul>
  );
}

export function IncidentActions({ incident, onAction, busy }) {
  const canAck = incident.status === "open";
  const canResolve = incident.status !== "resolved";
  return (
    <div className="flex gap-2">
      <Button disabled={!canAck || busy} onClick={() => onAction("acknowledge")}>
        Acknowledge
      </Button>
      <Button variant="success" disabled={!canResolve || busy} onClick={() => onAction("resolve")}>
        Resolve
      </Button>
    </div>
  );
}

export default function IncidentDetail() {
  const { id } = useParams();
  const { data: inc, error, loading, refresh } = usePolling(() => api.incident(id), [id], 5000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState(null);

  async function onAction(kind) {
    setBusy(true);
    setActionError(null);
    try {
      await (kind === "acknowledge" ? api.acknowledge(id) : api.resolve(id));
      await refresh();
    } catch (err) {
      setActionError(err);
    } finally {
      setBusy(false);
    }
  }

  if (loading && !inc) return <Loading />;
  if (!inc) return <ErrorBanner error={error} />;
  const diff = inc.details?.diff;

  return (
    <div>
      <div className="mb-2 text-sm text-slate-500">
        <Link to="/incidents" className="hover:underline">
          Incidents
        </Link>{" "}
        / #{inc.id}
      </div>
      <PageHeader
        title={`#${inc.id} ${inc.check_type} on ${inc.table_key}`}
        subtitle={inc.message}
        actions={<IncidentActions incident={inc} onAction={onAction} busy={busy} />}
      />
      <ErrorBanner error={actionError} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Card className="p-4">
              <div className="text-xs font-medium uppercase tracking-wide text-rose-600">Observed</div>
              <div className="mt-1 text-sm text-slate-900">{inc.observed ?? "-"}</div>
            </Card>
            <Card className="p-4">
              <div className="text-xs font-medium uppercase tracking-wide text-emerald-700">Expected</div>
              <div className="mt-1 text-sm text-slate-900">{inc.expected ?? "-"}</div>
            </Card>
          </div>

          {diff && (
            <Card className="p-4">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">Schema changes</h2>
              <SchemaDiff diff={diff} />
            </Card>
          )}

          <Card className="p-4">
            <h2 className="mb-1 text-sm font-semibold text-slate-900">Sample of bad rows</h2>
            <p className="mb-3 text-xs text-slate-500">
              Capped at a few rows. Columns marked sensitive in the config are masked before they are stored.
            </p>
            <SampleRows rows={inc.sample_rows} />
          </Card>
        </div>

        <div className="space-y-6">
          <Card className="p-4">
            <dl className="space-y-3 text-sm">
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Status</dt>
                <dd>
                  <IncidentStatusPill status={inc.status} />
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Severity</dt>
                <dd>
                  <SeverityTag severity={inc.severity} />
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Table</dt>
                <dd>
                  <Link to={`/tables/${encodeURIComponent(inc.table_key)}`} className="font-mono hover:underline">
                    {inc.table_key}
                  </Link>
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Check</dt>
                <dd className="font-mono">{inc.check_name}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Failed runs</dt>
                <dd className="tabular">{inc.failure_count}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Opened</dt>
                <dd title={formatDateTime(inc.opened_at)}>{timeAgo(inc.opened_at)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500">Last failure</dt>
                <dd title={formatDateTime(inc.last_failed_at)}>{timeAgo(inc.last_failed_at)}</dd>
              </div>
              {inc.acknowledged_at && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Acknowledged</dt>
                  <dd>
                    {timeAgo(inc.acknowledged_at)} by {inc.acknowledged_by}
                  </dd>
                </div>
              )}
              {inc.resolved_at && (
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Resolved</dt>
                  <dd>
                    {timeAgo(inc.resolved_at)} by {inc.resolved_by}
                  </dd>
                </div>
              )}
            </dl>
          </Card>

          <Card className="p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Timeline</h2>
            <ol className="relative space-y-4 border-l border-slate-200 pl-4">
              {inc.events.map((e) => (
                <li key={e.id} className="relative">
                  <span
                    className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-2 ring-white ${
                      EVENT_STYLE[e.kind] ?? "bg-slate-400"
                    }`}
                  />
                  <div className="text-xs font-medium text-slate-900">{e.kind.replace("_", " ")}</div>
                  <div className="text-xs text-slate-500">{e.message}</div>
                  <div className="text-[11px] text-slate-400">{formatDateTime(e.created_at)}</div>
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
    </div>
  );
}
