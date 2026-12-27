import { useEffect, useRef, useState } from "react";
import { exact, short } from "./format";
import { MONTHS, type CompareRow } from "./types";

const HEIGHT = 280;
const EDGE = { top: 12, right: 4, bottom: 28, left: 60 };
const GAP = 2;

interface Props {
  row: Pick<CompareRow, "name" | "format" | "monthly">;
  names: [string, string];
  /** Twelve months, when they don't run from January to December. */
  months?: string[];
}

/** Two bars for each month, with the numbers on hover. */
export function MonthChart({ row, names, months = MONTHS }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [hovered, setHovered] = useState<number>();

  // Drawn at its real size, so text stays the same size on a phone.
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width));
    observer.observe(frame.current!);
    return () => observer.disconnect();
  }, []);

  const numbers = row.monthly.flat().filter((value) => value !== null);
  const ticks = niceTicks(Math.min(0, ...numbers), Math.max(0, ...numbers), row.format === "percent" ? 0.1 : 100);
  const low = ticks[0]!;
  const high = ticks.at(-1)!;
  const y = (value: number) => EDGE.top + ((high - value) / (high - low)) * (HEIGHT - EDGE.top - EDGE.bottom);
  const band = Math.max(0, width - EDGE.left - EDGE.right) / 12;
  const bar = Math.min(24, Math.max(3, band * 0.34));

  return (
    <div className="chart">
      <ul className="legend">
        {names.map((name, side) => (
          <li key={side}>
            <span className={`swatch side-${side}`} />
            {name}
          </li>
        ))}
      </ul>
      <div ref={frame} className="chart-frame" onPointerLeave={() => setHovered(undefined)}>
        <svg width={width} height={HEIGHT} role="img" aria-label={`${row.name} by month, ${names[0]} and ${names[1]}`}>
          {ticks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "axis" : "gridline"} x1={EDGE.left} x2={width - EDGE.right} y1={y(tick)} y2={y(tick)} />
              <text x={EDGE.left - 10} y={y(tick)} dy="0.32em" textAnchor="end">
                {short(tick, row.format)}
              </text>
            </g>
          ))}
          {months.map((month, index) => {
            const x = EDGE.left + band * index;
            return (
              <g key={index} onPointerEnter={() => setHovered(index)} onPointerDown={() => setHovered(index)}>
                <rect className={hovered === index ? "band band-on" : "band"} x={x} y={EDGE.top} width={band} height={HEIGHT - EDGE.top - EDGE.bottom} />
                {row.monthly.map((values, side) => {
                  const value = values[index];
                  if (!value) return null;
                  const start = x + band / 2 + (side === 0 ? -bar - GAP / 2 : GAP / 2);
                  return <path key={side} className={`side-${side}`} d={column(start, bar, y(0), y(value))} />;
                })}
                <text x={x + band / 2} y={HEIGHT - 8} textAnchor="middle">
                  {band < 32 ? month[0] : month}
                </text>
              </g>
            );
          })}
        </svg>
        {hovered !== undefined && (
          <div
            className="tooltip"
            style={{ left: Math.max(90, Math.min(width - 90, EDGE.left + band * (hovered + 0.5))) }}
          >
            <strong>{months[hovered]}</strong>
            {names.map((name, side) => (
              <span key={side}>
                <span className={`swatch side-${side}`} />
                {name}
                <b>{exact(row.monthly[side as 0 | 1][hovered] ?? null, row.format)}</b>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/** A bar from the zero line, rounded at the end away from it. */
function column(x: number, width: number, zero: number, end: number): string {
  const radius = Math.min(4, width / 2, Math.abs(end - zero));
  const back = end < zero ? radius : -radius;
  return `M${x},${zero}V${end + back}q0,${-back} ${radius},${-back}h${width - 2 * radius}q${radius},0 ${radius},${back}V${zero}z`;
}

/** Round numbers from at or below `low` to at or above `high`. */
function niceTicks(low: number, high: number, smallest: number): number[] {
  const range = Math.max(high - low, smallest);
  const rough = range / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((size) => size * power).find((size) => size >= rough)!;
  const first = Math.floor(low / step);
  const last = Math.max(Math.ceil(high / step), first + 1);
  return Array.from({ length: last - first + 1 }, (_, index) => (first + index) * step);
}
