import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatDateTime, formatNumber, metricLabel } from "../lib/format.js";

function toChartData(points) {
  return points.map((p) => ({
    t: new Date(p.at).getTime(),
    value: p.value,
    // Recharts draws a range area when the value is [low, high]. One-sided limits
    // (only a max, say 20000) are shown in the tooltip but not drawn, or they would
    // stretch the y axis and flatten the line.
    band: p.lower !== null && p.upper !== null ? [p.lower, p.upper] : null,
    lower: p.lower,
    upper: p.upper,
    failed: p.status !== "pass",
  }));
}

function FailDot({ cx, cy, payload }) {
  if (cx == null || cy == null) return null;
  if (!payload.failed) return <circle cx={cx} cy={cy} r={0} />;
  return <circle cx={cx} cy={cy} r={3.5} fill="#e11d48" stroke="white" strokeWidth={1} />;
}

function ChartTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 text-slate-500">{formatDateTime(d.t)}</div>
      <div className="font-semibold text-slate-900 tabular">
        {formatNumber(d.value)} {d.failed && <span className="ml-1 text-rose-600">failed</span>}
      </div>
      {(d.lower !== null || d.upper !== null) && (
        <div className="text-slate-500 tabular">
          {d.lower !== null && d.upper !== null
            ? `expected ${formatNumber(d.lower)} to ${formatNumber(d.upper)}`
            : d.upper !== null
              ? `limit: at most ${formatNumber(d.upper)}`
              : `limit: at least ${formatNumber(d.lower)}`}
        </div>
      )}
    </div>
  );
}

const timeTick = (t) =>
  new Date(t).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

/**
 * One metric over time: the line is the measured value, the shaded band is the
 * range the check expected, red dots are failing runs and red lines mark when an
 * incident was opened.
 */
export default function MetricChart({ series, incidents = [] }) {
  const data = toChartData(series.points);
  if (data.length === 0) return null;
  const tMin = data[0].t;
  const tMax = data[data.length - 1].t;
  const markers = incidents
    .filter((i) => i.check_name === series.check_name)
    .map((i) => ({ id: i.id, t: new Date(i.opened_at).getTime() }))
    .filter((m) => m.t >= tMin && m.t <= tMax);
  const last = data[data.length - 1];

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <div>
          <div className="text-sm font-medium text-slate-900">{metricLabel(series.metric)}</div>
          <div className="text-xs text-slate-500">check: {series.check_name}</div>
        </div>
        <div className={`text-lg font-semibold tabular ${last.failed ? "text-rose-600" : "text-slate-900"}`}>
          {formatNumber(last.value)}
        </div>
      </div>
      <div className="h-40">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 6, right: 6, bottom: 0, left: -12 }}>
            <CartesianGrid stroke="#f1f5f9" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={[tMin, tMax]}
              tickFormatter={timeTick}
              tick={{ fontSize: 11, fill: "#94a3b8" }}
              axisLine={false}
              tickLine={false}
              minTickGap={40}
            />
            <YAxis
              tick={{ fontSize: 11, fill: "#94a3b8" }}
              axisLine={false}
              tickLine={false}
              width={52}
              tickFormatter={formatNumber}
              domain={["auto", "auto"]}
            />
            <Tooltip content={<ChartTooltip />} />
            <Area
              dataKey="band"
              stroke="none"
              fill="#10b981"
              fillOpacity={0.12}
              isAnimationActive={false}
              connectNulls
            />
            <Line
              dataKey="value"
              stroke="#334155"
              strokeWidth={1.6}
              dot={<FailDot />}
              activeDot={{ r: 3 }}
              isAnimationActive={false}
            />
            {markers.map((m) => (
              <ReferenceLine
                key={m.id}
                x={m.t}
                stroke="#e11d48"
                strokeDasharray="4 3"
                label={{ value: `#${m.id}`, position: "insideTopRight", fill: "#e11d48", fontSize: 10 }}
              />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
