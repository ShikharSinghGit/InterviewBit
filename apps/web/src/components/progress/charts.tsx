"use client";

/**
 * Single-series charts (one validated hue; light/dark via CSS tokens). Mark specs: 2px lines,
 * 8px markers with a 2px surface ring, bars <= 24px with 4px rounded data-ends, hairline solid
 * grid, hover tooltip, and a table view for every chart (identity never relies on colour).
 */
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const AXIS = { fontSize: 11, fill: "var(--muted-foreground)" };
const SERIES = "var(--chart-series)";

export type Point = { date: string; value: number | null; count?: number };

export const shortDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

function TooltipBox({ active, payload, label, unit, countLabel }: {
  active?: boolean; payload?: { payload: Point }[]; label?: string; unit: string; countLabel?: string;
}) {
  if (!active || !payload?.length || !label) return null;
  const p = payload[0].payload;
  return (
    <div className="rounded-md border bg-popover px-2.5 py-1.5 text-xs shadow-sm">
      <p className="font-medium">{shortDate(label)}</p>
      <p>{p.value == null ? "No data" : `${Math.round(p.value)}${unit}`}{countLabel && p.count ? ` · ${p.count} ${countLabel}` : ""}</p>
    </div>
  );
}

function TableView({ points, valueLabel, unit }: { points: Point[]; valueLabel: string; unit: string }) {
  const rows = points.filter((p) => p.value != null);
  return (
    <details className="mt-1 text-xs">
      <summary className="cursor-pointer text-muted-foreground">Show as table</summary>
      <table className="mt-1 w-full text-left">
        <thead><tr className="text-muted-foreground"><th className="font-medium">Date</th><th className="font-medium">{valueLabel}</th></tr></thead>
        <tbody>
          {rows.length === 0 ? <tr><td colSpan={2}>No data in this range</td></tr> : rows.map((p) => (
            <tr key={p.date} className="border-t"><td className="py-0.5">{shortDate(p.date)}</td><td>{Math.round(p.value!)}{unit}</td></tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

export function LineTrend({ points, label, unit = "", max = 100, countLabel }: {
  points: Point[]; label: string; unit?: string; max?: number; countLabel?: string;
}) {
  const hasData = points.some((p) => p.value != null);
  return (
    <figure aria-label={label}>
      <div className="h-48">
        {hasData ? (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
              <CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeWidth={1} />
              <XAxis dataKey="date" tickFormatter={shortDate} tick={AXIS} tickLine={false}
                axisLine={{ stroke: "var(--chart-grid)" }} minTickGap={24} />
              <YAxis domain={[0, max]} tick={AXIS} tickLine={false} axisLine={false} width={44} />
              <Tooltip content={<TooltipBox unit={unit} countLabel={countLabel} />}
                cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }} />
              <Line type="monotone" dataKey="value" stroke={SERIES} strokeWidth={2} connectNulls
                strokeLinecap="round" strokeLinejoin="round" isAnimationActive={false}
                dot={{ r: 4, fill: SERIES, stroke: "var(--chart-surface)", strokeWidth: 2 }}
                activeDot={{ r: 5, fill: SERIES, stroke: "var(--chart-surface)", strokeWidth: 2 }} />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <p className="flex h-full items-center justify-center text-sm text-muted-foreground">No data yet</p>
        )}
      </div>
      <TableView points={points} valueLabel={label} unit={unit} />
    </figure>
  );
}

export function ActivityBars({ points, label }: { points: Point[]; label: string }) {
  return (
    <figure aria-label={label}>
      <div className="h-40">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: -18 }} barCategoryGap={2}>
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeWidth={1} />
            <XAxis dataKey="date" tickFormatter={shortDate} tick={AXIS} tickLine={false}
              axisLine={{ stroke: "var(--chart-grid)" }} minTickGap={24} />
            <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} width={44} />
            <Tooltip content={<TooltipBox unit=" actions" />} cursor={{ fill: "var(--muted)" }} />
            <Bar dataKey="value" fill={SERIES} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <TableView points={points} valueLabel="Actions" unit="" />
    </figure>
  );
}

/** Horizontal progress bars per technology: value label at the tip, in text ink. */
export function SkillBars({ rows }: { rows: { name: string; progress: number; mastery: number | null }[] }) {
  return (
    <ul className="grid gap-3" aria-label="Progress by technology">
      {rows.map((r) => (
        <li key={r.name} className="grid gap-1">
          <div className="flex items-baseline justify-between gap-2 text-sm">
            <span className="font-medium">{r.name}</span>
            <span className="text-xs text-muted-foreground tabular-nums">
              {Math.round(r.progress)}% progress{r.mastery != null ? ` · ${Math.round(r.mastery)}% mastery` : ""}
            </span>
          </div>
          <div className="h-2.5 rounded-full bg-muted" role="img" aria-label={`${r.name}: ${Math.round(r.progress)}% progress`}>
            <div className="h-2.5 rounded-full" style={{ width: `${Math.max(0, Math.min(100, r.progress))}%`, background: SERIES }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
