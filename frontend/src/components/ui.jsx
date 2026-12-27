import { CHECK_STATUS, HEALTH, INCIDENT_STATUS } from "../lib/format.js";

export function HealthBadge({ health, size = "md" }) {
  const h = HEALTH[health] ?? HEALTH.unknown;
  const pad = size === "sm" ? "px-2 py-0.5 text-xs" : "px-2.5 py-1 text-sm";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full font-medium ring-1 ring-inset ${pad} ${h.bg} ${h.text} ${h.ring}`}
      data-testid="health-badge"
      data-health={health}
    >
      <span className={`h-2 w-2 rounded-full ${h.dot}`} />
      {h.label}
    </span>
  );
}

export function StatusPill({ status }) {
  const s = CHECK_STATUS[status] ?? CHECK_STATUS.unknown;
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${s.cls}`}>
      {s.label}
    </span>
  );
}

export function IncidentStatusPill({ status }) {
  const s = INCIDENT_STATUS[status] ?? { label: status, cls: "bg-slate-50 text-slate-600 ring-slate-200" };
  return (
    <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${s.cls}`}>
      {s.label}
    </span>
  );
}

export function SeverityTag({ severity }) {
  const critical = severity === "critical";
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${
        critical ? "bg-slate-900 text-white" : "bg-amber-100 text-amber-800"
      }`}
    >
      {severity}
    </span>
  );
}

export function Card({ children, className = "" }) {
  return <div className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>{children}</div>;
}

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Button({ children, variant = "secondary", size = "md", className = "", ...props }) {
  const styles = {
    primary: "bg-slate-900 text-white hover:bg-slate-700 disabled:bg-slate-300",
    secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
    danger: "bg-rose-600 text-white hover:bg-rose-500 disabled:bg-rose-200",
    success: "bg-emerald-600 text-white hover:bg-emerald-500 disabled:bg-emerald-200",
  };
  return (
    <button
      type="button"
      className={`inline-flex items-center gap-1.5 rounded-lg font-medium transition disabled:cursor-not-allowed ${
        size === "sm" ? "px-2 py-1 text-xs" : "px-3 py-1.5 text-sm"
      } ${styles[variant]} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}

export function ErrorBanner({ error }) {
  if (!error) return null;
  return (
    <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
      Could not reach the Pipeline Doctor API ({error.message}). Is the backend running?
    </div>
  );
}

export function Empty({ children }) {
  return <div className="px-4 py-10 text-center text-sm text-slate-500">{children}</div>;
}

export function Loading() {
  return <div className="px-4 py-10 text-center text-sm text-slate-400">Loading...</div>;
}
