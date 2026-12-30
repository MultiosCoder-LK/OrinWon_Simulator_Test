import { useEffect, useState, type DragEvent, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { DRAGGED } from "./DataPane";
import { SHAPES, useSize } from "./model";
import type { Visual } from "./types";

export const COLUMNS = 24;
const ROW = 36;
const GAP = 12;
/** Narrower than this, visuals go below each other. */
const NARROW = 720;
const NARROW_EDITING = 440;

function meets(a: Visual, b: Visual): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

/** Puts a visual somewhere, and pushes down whatever is in its way. */
export function settle(visuals: Visual[], moved: Visual): Visual[] {
  const placed = [moved];
  const others = visuals.filter((one) => one.id !== moved.id).sort((a, b) => a.y - b.y || a.x - b.x);
  for (const one of others) {
    let here = one;
    for (let clash = placed.find((other) => meets(here, other)); clash; clash = placed.find((other) => meets(here, other))) {
      here = { ...here, y: clash.y + clash.h };
    }
    placed.push(here);
  }
  const after = new Map(placed.map((one) => [one.id, one]));
  return visuals.map((one) => after.get(one.id)!);
}

/** The first place from the top where something of this size fits. */
export function freePlace(visuals: Visual[], w: number, h: number): { x: number; y: number } {
  const bottom = Math.max(0, ...visuals.map((one) => one.y + one.h));
  for (let y = 0; y < bottom; y++) {
    for (let x = 0; x + w <= COLUMNS; x += 2) {
      const here = { x, y, w, h } as Visual;
      if (!visuals.some((one) => meets(here, one))) return { x, y };
    }
  }
  return { x: 0, y: bottom };
}

interface Props {
  visuals: Visual[];
  editing: boolean;
  chosen: string | null;
  /** A fixed width, for paper. */
  width?: number;
  onChoose: (id: string | null) => void;
  onPlace: (visual: Visual, step?: string) => void;
  onRemove: (id: string) => void;
  onDropField: (field: string, on: Visual | null, at: { x: number; y: number }) => void;
  children: (visual: Visual) => ReactNode;
}

interface Drag {
  visual: Visual;
  resizing: boolean;
  startX: number;
  startY: number;
}

export function Canvas({ visuals, editing, chosen, width: fixed, onChoose, onPlace, onRemove, onDropField, children }: Props) {
  const { frame, width: measured } = useSize<HTMLDivElement>();
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const width = fixed ?? measured;
  const column = (width + GAP) / COLUMNS;
  const row = ROW + GAP;
  const narrow = !fixed && width > 0 && width < (editing ? NARROW_EDITING : NARROW);
  const shown = drag ? settle(visuals, drag.visual) : visuals;
  const rows = Math.max(...shown.map((one) => one.y + one.h), 0) + (editing ? 4 : 0);

  useEffect(() => {
    if (!drag) return;
    const move = (event: globalThis.PointerEvent) => {
      const dx = Math.round((event.clientX - drag.startX) / column);
      const dy = Math.round((event.clientY - drag.startY) / row);
      const before = visuals.find((one) => one.id === drag.visual.id);
      if (!before) return;
      const next = drag.resizing
        ? { ...before, w: Math.min(Math.max(before.w + dx, 3), COLUMNS - before.x), h: Math.max(before.h + dy, 1) }
        : { ...before, x: Math.min(Math.max(before.x + dx, 0), COLUMNS - before.w), y: Math.max(before.y + dy, 0) };
      setDrag((now) => (now && (now.visual.x !== next.x || now.visual.y !== next.y || now.visual.w !== next.w || now.visual.h !== next.h) ? { ...now, visual: next } : now));
    };
    const end = () => {
      const before = visuals.find((one) => one.id === drag.visual.id);
      const { visual } = drag;
      if (before && (before.x !== visual.x || before.y !== visual.y || before.w !== visual.w || before.h !== visual.h)) onPlace(visual);
      setDrag(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  }, [drag, visuals, column, row, onPlace]);

  function start(event: PointerEvent, visual: Visual, resizing: boolean) {
    if (!editing || narrow || event.button !== 0) return;
    // Buttons and fields in the heading keep working.
    if (!resizing && (event.target as Element).closest("button, input, select, a, .menu-list")) return;
    event.preventDefault();
    onChoose(visual.id);
    setDrag({ visual, resizing, startX: event.clientX, startY: event.clientY });
  }

  function key(event: KeyboardEvent, visual: Visual) {
    if (!editing || event.target !== event.currentTarget) return;
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (event.key === "Enter" || event.key === " ") onChoose(visual.id);
    else if (event.key === "Delete" || event.key === "Backspace") onRemove(visual.id);
    else if (step) {
      const [dx, dy] = step as [number, number];
      onPlace(event.shiftKey
        ? { ...visual, w: Math.min(Math.max(visual.w + dx, 3), COLUMNS - visual.x), h: Math.max(visual.h + dy, 1) }
        : { ...visual, x: Math.min(Math.max(visual.x + dx, 0), COLUMNS - visual.w), y: Math.max(visual.y + dy, 0) }, "keys");
    } else return;
    event.preventDefault();
  }

  function drop(event: DragEvent, on: Visual | null) {
    setOver(null);
    const text = event.dataTransfer.getData(DRAGGED);
    if (!text || !frame.current) return;
    event.preventDefault();
    event.stopPropagation();
    const box = frame.current.getBoundingClientRect();
    const at = { x: Math.max(0, Math.floor((event.clientX - box.left) / column)), y: Math.max(0, Math.floor((event.clientY - box.top) / row)) };
    onDropField((JSON.parse(text) as { field: string }).field, on, at);
  }
  const allow = (event: DragEvent, id: string | null) => {
    if (!editing || !event.dataTransfer.types.includes(DRAGGED)) return;
    event.preventDefault();
    event.stopPropagation();
    if (over !== id) setOver(id);
  };

  const inOrder = [...shown].sort((a, b) => a.y - b.y || a.x - b.x);
  return (
    <div ref={frame} className={`canvas ${editing ? "canvas-editing" : ""} ${narrow ? "canvas-narrow" : ""} ${drag ? "canvas-moving" : ""}`}
      style={{ height: narrow ? undefined : rows * row - GAP, minHeight: editing ? 420 : undefined, width: fixed, backgroundSize: editing && !narrow ? `${column}px ${row}px` : undefined }}
      onPointerDown={(event) => event.target === event.currentTarget && onChoose(null)} onDragOver={(event) => allow(event, "")} onDragLeave={() => setOver(null)} onDrop={(event) => drop(event, null)}>
      {width > 0 && inOrder.map((visual) => {
        const place = narrow
          ? { height: visual.h * row - GAP, minHeight: visual.kind === "text" || visual.kind === "slicer" || visual.kind === "card" ? undefined : 280 }
          : { left: visual.x * column, top: visual.y * row, width: visual.w * column - GAP, height: visual.h * row - GAP };
        return (
          <article key={visual.id} style={place} tabIndex={editing ? 0 : undefined} aria-label={editing ? `${visual.title || SHAPES[visual.kind].name}. Arrow keys move it, and with Shift make it larger or smaller.` : visual.title || undefined}
            className={`visual visual-${visual.kind} ${editing && chosen === visual.id ? "visual-chosen" : ""} ${over === visual.id ? "visual-over" : ""} ${drag?.visual.id === visual.id ? "visual-moving" : ""}`}
            onKeyDown={(event) => key(event, visual)} onPointerDown={(event) => {
              if (!editing) return;
              onChoose(visual.id);
              if ((event.target as Element).closest(".visual-head, .visual-text, .card-visual")) start(event, visual, false);
            }}
            onDragOver={(event) => allow(event, visual.id)} onDrop={(event) => drop(event, visual)}>
            {children(visual)}
            {editing && !narrow && <span className="visual-size" aria-hidden="true" onPointerDown={(event) => { event.stopPropagation(); start(event, visual, true); }} />}
          </article>
        );
      })}
    </div>
  );
}
