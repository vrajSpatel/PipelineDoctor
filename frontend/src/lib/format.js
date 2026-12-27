export function timeAgo(value, now = Date.now()) {
  if (!value) return "never";
  const seconds = Math.round((now - new Date(value).getTime()) / 1000);
  if (seconds < 0) return `in ${formatDuration(-seconds)}`;
  if (seconds < 5) return "just now";
  return `${formatDuration(seconds)} ago`;
}

export function formatDuration(totalSeconds) {
  const s = Math.max(0, Math.round(totalSeconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60 ? `${s % 60}s` : ""}`.trim();
  const h = Math.floor(m / 60);
  if (h < 48) return `${h}h ${m % 60 ? `${m % 60}m` : ""}`.trim();
  return `${Math.floor(h / 24)}d`;
}

export function formatDateTime(value) {
  if (!value) return "-";
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatNumber(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  if (Math.abs(value) >= 1000) return value.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (Number.isInteger(value)) return String(value);
  if (Math.abs(value) < 1) return value.toFixed(3);
  return value.toFixed(2);
}

/** "null_rate.customer_id" -> "Null rate: customer_id" */
export function metricLabel(metric) {
  const labels = {
    row_count: "Rows in latest load",
    age_minutes: "Data age (minutes)",
    column_count: "Column count",
    schema_changes: "Schema changes",
    duplicate_keys: "Duplicated keys",
    violating_rows: "Rows breaking the rule",
  };
  if (labels[metric]) return labels[metric];
  const [prefix, ...rest] = metric.split(".");
  if (prefix === "null_rate") return `Null rate: ${rest.join(".")}`;
  const suffix = rest.join(".");
  const suffixLabels = { mean: "mean", min: "min", max: "max", unseen_values: "unseen values" };
  return suffix ? `${prefix} ${suffixLabels[suffix] ?? suffix}` : metric;
}

export const HEALTH = {
  green: { label: "Healthy", dot: "bg-emerald-500", ring: "ring-emerald-200", text: "text-emerald-700", bg: "bg-emerald-50", bar: "bg-emerald-500" },
  yellow: { label: "Warning", dot: "bg-amber-400", ring: "ring-amber-200", text: "text-amber-700", bg: "bg-amber-50", bar: "bg-amber-400" },
  red: { label: "Failing", dot: "bg-rose-500", ring: "ring-rose-200", text: "text-rose-700", bg: "bg-rose-50", bar: "bg-rose-500" },
  unknown: { label: "Not run yet", dot: "bg-slate-300", ring: "ring-slate-200", text: "text-slate-500", bg: "bg-slate-50", bar: "bg-slate-300" },
};

export const CHECK_STATUS = {
  pass: { label: "pass", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200", dot: "bg-emerald-500" },
  fail: { label: "fail", cls: "bg-rose-50 text-rose-700 ring-rose-200", dot: "bg-rose-500" },
  error: { label: "error", cls: "bg-rose-100 text-rose-800 ring-rose-300", dot: "bg-rose-600" },
  skipped: { label: "skipped", cls: "bg-slate-50 text-slate-500 ring-slate-200", dot: "bg-slate-300" },
  unknown: { label: "not run", cls: "bg-slate-50 text-slate-500 ring-slate-200", dot: "bg-slate-300" },
};

export const INCIDENT_STATUS = {
  open: { label: "Open", cls: "bg-rose-50 text-rose-700 ring-rose-200" },
  acknowledged: { label: "Acknowledged", cls: "bg-amber-50 text-amber-700 ring-amber-200" },
  resolved: { label: "Resolved", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
};

/** A failing warning-level check is yellow, everything else that fails is red. */
export function checkTone(check) {
  if (check.status === "fail" && check.severity === "warning") return "yellow";
  if (check.status === "fail" || check.status === "error") return "red";
  if (check.status === "pass") return "green";
  return "unknown";
}
