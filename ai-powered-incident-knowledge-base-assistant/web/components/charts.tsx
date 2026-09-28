"use client";

/* Single-series SVG charts: thin rounded bars anchored to the baseline, recessive grid,
   hover tooltip, direct value labels, no legend (the card title names the series). */
import { useState } from "react";

interface Datum { label: string; value: number }

function Tooltip({ x, y, text }: { x: number | string; y: number; text: string }) {
  return (
    <div className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-md border border-border bg-surface px-2 py-1 text-xs whitespace-nowrap text-ink shadow"
      style={{ left: x, top: y - 6 }}>
      {text}
    </div>
  );
}

export function HBarChart({ data, format = (v) => String(v), unit = "" }: { data: Datum[]; format?: (v: number) => string; unit?: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(...data.map((d) => d.value), 0) || 1;
  const row = 28;
  return (
    <div className="relative">
      {data.map((d, i) => (
        <div key={d.label} className="grid grid-cols-[minmax(90px,38%)_1fr] items-center gap-3" style={{ height: row }}
          onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
          <div className="truncate text-right text-xs text-ink-2" title={d.label}>{d.label}</div>
          <div className="relative flex h-full items-center">
            <div className="absolute inset-y-0 left-0 w-px bg-[var(--grid)]" />
            <div className="h-3 rounded-r-[4px] transition-opacity"
              style={{ width: `calc(${(d.value / max) * 100}% - 48px)`, minWidth: 2, background: "var(--series-1)", opacity: hover === null || hover === i ? 1 : 0.55 }} />
            <span className="ml-2 text-xs tabular-nums text-ink-2">{format(d.value)}</span>
            {hover === i && <Tooltip x={`${Math.max(8, (d.value / max) * 60)}%`} y={4} text={`${d.label}: ${format(d.value)}${unit}`} />}
          </div>
        </div>
      ))}
    </div>
  );
}

export function VBarChart({ data, format = (v) => String(v), height = 220, yMax }: { data: Datum[]; format?: (v: number) => string; height?: number; yMax?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = yMax ?? (Math.max(...data.map((d) => d.value), 0) || 1);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  return (
    <div className="relative" style={{ height: height + 24 }}>
      <div className="absolute inset-x-8 top-0" style={{ height }}>
        {ticks.map((t) => (
          <div key={t} className="absolute inset-x-0 border-t border-[var(--grid)]" style={{ bottom: `${(t / max) * 100}%` }}>
            <span className="absolute -left-8 -translate-y-1/2 text-[10px] tabular-nums text-muted">{format(t)}</span>
          </div>
        ))}
        <div className="absolute inset-0 flex items-end justify-around gap-2 px-2">
          {data.map((d, i) => (
            <div key={d.label} className="relative flex h-full flex-1 flex-col items-center justify-end"
              onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <span className="mb-1 text-[11px] tabular-nums text-ink-2">{format(d.value)}</span>
              <div className="w-full max-w-[36px] rounded-t-[4px] transition-opacity"
                style={{ height: `${(d.value / max) * 100}%`, background: "var(--series-1)", opacity: hover === null || hover === i ? 1 : 0.55 }} />
              {hover === i && <Tooltip x="50%" y={0} text={`${d.label}: ${format(d.value)}`} />}
            </div>
          ))}
        </div>
      </div>
      <div className="absolute inset-x-8 bottom-0 flex justify-around px-2">
        {data.map((d) => <span key={d.label} className="flex-1 text-center text-xs text-ink-2">{d.label}</span>)}
      </div>
    </div>
  );
}

export function LineChart({ data, height = 200 }: { data: Datum[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 800;
  const max = Math.max(...data.map((d) => d.value), 1);
  const pad = 8;
  const x = (i: number) => pad + (i * (W - 2 * pad)) / Math.max(1, data.length - 1);
  const y = (v: number) => height - pad - (v / max) * (height - 2 * pad);
  const path = data.map((d, i) => `${i ? "L" : "M"}${x(i)},${y(d.value)}`).join(" ");
  const step = Math.ceil(data.length / 8);
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${height}`} className="h-auto w-full" preserveAspectRatio="none" style={{ height }}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const i = Math.round(((e.clientX - r.left) / r.width) * (data.length - 1));
          setHover(Math.max(0, Math.min(data.length - 1, i)));
        }}>
        {[0.25, 0.5, 0.75, 1].map((t) => <line key={t} x1={0} x2={W} y1={y(max * t)} y2={y(max * t)} stroke="var(--grid)" strokeWidth={1} vectorEffect="non-scaling-stroke" />)}
        <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        {hover !== null && (
          <>
            <line x1={x(hover)} x2={x(hover)} y1={0} y2={height} stroke="var(--muted)" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
            <circle cx={x(hover)} cy={y(data[hover].value)} r={4} fill="var(--series-1)" stroke="var(--surface)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          </>
        )}
      </svg>
      {hover !== null && (
        <Tooltip x={`${Math.min(90, Math.max(10, (x(hover) / W) * 100))}%`} y={Math.max(24, y(data[hover].value))} text={`${data[hover].label}: ${data[hover].value} incidents`} />
      )}
      <div className="mt-1 flex justify-between text-[10px] text-muted">
        {data.filter((_, i) => i % step === 0).map((d) => <span key={d.label}>{d.label}</span>)}
      </div>
    </div>
  );
}
