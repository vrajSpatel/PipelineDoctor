import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Card, Empty, ErrorBanner, IncidentStatusPill, Loading, PageHeader, SeverityTag } from "../components/ui.jsx";
import { usePolling } from "../hooks/usePolling.js";
import { formatDuration, timeAgo } from "../lib/format.js";

const FILTERS = [
  { value: "active", label: "Active" },
  { value: "open", label: "Open" },
  { value: "acknowledged", label: "Acknowledged" },
  { value: "resolved", label: "Resolved" },
  { value: "", label: "All" },
];

function duration(incident) {
  const end = incident.resolved_at ? new Date(incident.resolved_at) : new Date();
  return formatDuration((end - new Date(incident.opened_at)) / 1000);
}

export default function Incidents() {
  const [status, setStatus] = useState("active");
  const { data, error, loading } = usePolling(() => api.incidents({ status, limit: 200 }), [status], 5000);

  return (
    <div>
      <PageHeader
        title="Incidents"
        subtitle="An incident opens when a check fails. Repeat failures attach to it, and it resolves when the check passes again."
      />
      <div className="mb-4 flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1" role="tablist">
        {FILTERS.map((f) => (
          <button
            key={f.label}
            type="button"
            role="tab"
            aria-selected={status === f.value}
            onClick={() => setStatus(f.value)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              status === f.value ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>
      <ErrorBanner error={error} />
      <Card className="overflow-hidden">
        {loading && !data ? (
          <Loading />
        ) : !data || data.length === 0 ? (
          <Empty>{status === "active" ? "No active incidents. Everything is healthy." : "No incidents."}</Empty>
        ) : (
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-2.5 font-medium">#</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Incident</th>
                <th className="px-4 py-2.5 font-medium">Table / check</th>
                <th className="px-4 py-2.5 font-medium">Failures</th>
                <th className="px-4 py-2.5 font-medium">Opened</th>
                <th className="px-4 py-2.5 font-medium">Duration</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.map((i) => (
                <tr key={i.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 font-mono text-xs text-slate-500">{i.id}</td>
                  <td className="px-4 py-3">
                    <IncidentStatusPill status={i.status} />
                  </td>
                  <td className="max-w-md px-4 py-3">
                    <Link to={`/incidents/${i.id}`} className="font-medium text-slate-900 hover:underline">
                      {i.message || i.title}
                    </Link>
                    <div className="mt-1">
                      <SeverityTag severity={i.severity} />
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs">
                    <Link to={`/tables/${encodeURIComponent(i.table_key)}`} className="font-mono hover:underline">
                      {i.table_key}
                    </Link>
                    <div className="text-slate-500">
                      {i.check_name} ({i.check_type})
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs tabular text-slate-700">{i.failure_count}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{timeAgo(i.opened_at)}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{duration(i)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
