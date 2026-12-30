import { useRef } from "react";
import { dayLabels, keyOf, label } from "./format";
import type { Answer, Kind, Wire } from "./types";

export interface Line {
  name: string;
  kind: Kind;
  /** The value of the field that it is colored by, or undefined when it is a number of its own. */
  head?: Wire;
  isOther: boolean;
  values: (number | null)[];
}

export interface Plot {
  /** Only the places along the chart. Nothing for a chart without a group. */
  places: Wire[];
  labels: string[];
  placeKind: Kind;
  placeName: string;
  lines: Line[];
  kind: Kind;
  /** Whether the numbers are of kinds that don't belong on one axis, such as money and percentages. */
  mixed: boolean;
}

export function plotOf(answer: Answer): Plot {
  const group = answer.groups[0];
  const places = answer.keys.map((key) => key[0] ?? null);
  const number = (value: Wire | undefined) => (typeof value === "number" ? value : null);
  const lines: Line[] = answer.series
    ? answer.heads.map((head, place) => {
        const isOther = answer.other && place === answer.heads.length - 1;
        return {
          name: isOther ? "Other" : label(head, answer.series!.kind),
          kind: answer.values[0]!.kind,
          head,
          isOther,
          values: answer.cells.map((row) => number(row[place]?.[0])),
        };
      })
    : answer.values.map((value, place) => ({
        name: value.name,
        kind: value.kind,
        isOther: false,
        values: answer.cells.map((row) => number(row[0]?.[place])),
      }));
  const kinds = new Set(answer.series ? [answer.values[0]?.kind] : answer.values.map((value) => (value.kind === "dollars" ? "money" : value.kind === "whole" ? "number" : value.kind)));
  return {
    places,
    labels: group ? (group.kind === "date" ? dayLabels(places) : places.map((place) => label(place, group.kind))) : [""],
    placeKind: group?.kind ?? "",
    placeName: group?.name ?? "",
    lines,
    kind: answer.values[0]?.kind ?? "number",
    mixed: kinds.size > 1,
  };
}

/** Whether every value can be drawn. */
export function isDrawable(answer: Answer): boolean {
  return answer.cells.every((row) => row.every((cells) => cells.every((value) => value === null || typeof value === "number")));
}

/**
 * A color for each line. It belongs to what the line is about, so a filter that takes some lines away doesn't
 * give the others new colors.
 */
export function useColors(lines: Line[]): string[] {
  const taken = useRef(new Map<string, number>());
  const names = lines.map((line) => (line.head === undefined ? line.name : keyOf(line.head)));
  const here = new Set(names);
  for (const [place, line] of lines.entries()) {
    const name = names[place]!;
    if (line.isOther || taken.current.has(name)) continue;
    const used = new Set([...taken.current].filter(([other]) => here.has(other)).map(([, slot]) => slot));
    const free = Array.from({ length: 8 }, (_, slot) => slot).find((slot) => !used.has(slot)) ?? 7;
    taken.current.set(name, free);
  }
  return lines.map((line, place) => (line.isOther ? "var(--s-other)" : `var(--s${taken.current.get(names[place]!) ?? 0})`));
}

/** Round numbers from one end to the other, with zero among them when it is close. */
export function ticksOf(low: number, high: number, wanted: number, whole = false): number[] {
  if (low === high) {
    if (low === 0) high = 1;
    else if (low > 0) low = 0;
    else high = 0;
  }
  const rough = (high - low) / Math.max(wanted, 1);
  const size = 10 ** Math.floor(Math.log10(rough));
  let step = [1, 2, 2.5, 5, 10].map((times) => times * size).find((one) => one >= rough * 0.999) ?? size * 10;
  if (whole) step = Math.max(1, Math.ceil(step));
  const first = Math.floor(low / step + 1e-9);
  const last = Math.ceil(high / step - 1e-9);
  return Array.from({ length: last - first + 1 }, (_, place) => Number(((first + place) * step).toPrecision(12)));
}

let pen: CanvasRenderingContext2D | null = null;

export function widthOf(text: string, size = 12): number {
  pen ??= document.createElement("canvas").getContext("2d");
  if (!pen) return text.length * size * 0.55;
  pen.font = `${size}px Archivo, system-ui, sans-serif`;
  return pen.measureText(text).width;
}

/** The text as far as it fits. */
export function fit(text: string, width: number, size = 12): string {
  if (widthOf(text, size) <= width) return text;
  let length = Math.min(text.length, Math.floor(width / (size * 0.4)));
  while (length > 1 && widthOf(`${text.slice(0, length)}…`, size) > width) length--;
  return `${text.slice(0, Math.max(length, 1)).trimEnd()}…`;
}

/** A bar whose far end is round, from the baseline to where the value is. */
export function barShape(x: number, y: number, width: number, height: number, end: "top" | "bottom" | "left" | "right" | "", radius = 4): string {
  const r = Math.min(radius, width / 2, height / 2);
  if (!end || r <= 0) return `M${x},${y}h${width}v${height}h${-width}z`;
  switch (end) {
    case "top":
      return `M${x},${y + height}v${r - height}q0,${-r} ${r},${-r}h${width - 2 * r}q${r},0 ${r},${r}v${height - r}z`;
    case "bottom":
      return `M${x},${y}v${height - r}q0,${r} ${r},${r}h${width - 2 * r}q${r},0 ${r},${-r}v${r - height}z`;
    case "right":
      return `M${x},${y}h${width - r}q${r},0 ${r},${r}v${height - 2 * r}q0,${r} ${-r},${r}h${r - width}z`;
    case "left":
      return `M${x + width},${y}h${r - width}q${-r},0 ${-r},${r}v${height - 2 * r}q0,${r} ${r},${r}h${width - r}z`;
  }
}
