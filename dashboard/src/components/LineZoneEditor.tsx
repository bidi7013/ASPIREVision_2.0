import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import type { Line, Point, Zone } from '../types';
import { fmtName } from '../lib/format';

type Drag =
  | { kind: 'p1' | 'p2'; id: string }
  | { kind: 'body'; id: string; origin: Point; line: Line }
  | { kind: 'vertex'; id: string; index: number };

/**
 * Draws lines and zones over the whole frame, in frame pixels. Drag a line's handles or
 * body, or a zone's corners. While `drawing` is set, each click adds a zone corner.
 * The positive side matches aspire/counting.py: screen-right of p1 to p2.
 */
export function LineZoneEditor({
  imageUrl,
  width,
  height,
  lines,
  zones,
  selectedLine,
  selectedZone,
  drawing,
  onSelectLine,
  onSelectZone,
  onLines,
  onZones,
  onAddCorner,
}: {
  imageUrl: string;
  width: number;
  height: number;
  lines: Line[];
  zones: Zone[];
  selectedLine: string | null;
  selectedZone: string | null;
  drawing: Point[] | null;
  onSelectLine: (id: string) => void;
  onSelectZone: (id: string) => void;
  onLines: (lines: Line[]) => void;
  onZones: (zones: Zone[]) => void;
  onAddCorner: (p: Point) => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const s = Math.max(width, height) / 768;

  const clamp = (p: Point): Point => [Math.round(Math.min(width, Math.max(0, p[0]))), Math.round(Math.min(height, Math.max(0, p[1])))];
  const toFrame = (e: PointerEvent): Point => {
    const el = svg.current!;
    const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(el.getScreenCTM()!.inverse());
    return [q.x, q.y];
  };
  const setLine = (line: Line) => onLines(lines.map((l) => (l.id === line.id ? line : l)));

  const begin = (e: PointerEvent, next: Drag) => {
    if (drawing) return;
    e.stopPropagation();
    (e.target as Element).setPointerCapture(e.pointerId);
    setDrag(next);
  };

  const move = (e: PointerEvent) => {
    if (!drag) return;
    const p = toFrame(e);
    if (drag.kind === 'vertex') {
      onZones(zones.map((z) => (z.id === drag.id ? { ...z, polygon: z.polygon.map((v, i) => (i === drag.index ? clamp(p) : v)) } : z)));
      return;
    }
    if (drag.kind === 'body') {
      const dx = p[0] - drag.origin[0];
      const dy = p[1] - drag.origin[1];
      const l = drag.line;
      setLine({ ...l, p1: clamp([l.p1[0] + dx, l.p1[1] + dy]), p2: clamp([l.p2[0] + dx, l.p2[1] + dy]) });
      return;
    }
    const line = lines.find((l) => l.id === drag.id);
    if (line) setLine({ ...line, [drag.kind]: clamp(p) });
  };

  const nudge = (e: KeyboardEvent, line: Line, part: 'p1' | 'p2') => {
    const step = e.shiftKey ? 10 : 1;
    const delta: Record<string, Point> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const d = delta[e.key];
    if (!d) return;
    e.preventDefault();
    setLine({ ...line, [part]: clamp([line[part][0] + d[0], line[part][1] + d[1]]) });
  };

  const label = (x: number, y: number, text: string, anchor: 'start' | 'end' | 'middle' = 'start') => (
    <text x={x} y={y} textAnchor={anchor} fontSize={15 * s} fontWeight={700} fill="#fff" stroke="#17092B" strokeWidth={3 * s} paintOrder="stroke" pointerEvents="none">
      {text}
    </text>
  );

  const arrow = (line: Line, side: 1 | -1, colour: string, name: string) => {
    const mx = (line.p1[0] + line.p2[0]) / 2;
    const my = (line.p1[1] + line.p2[1]) / 2;
    const dx = line.p2[0] - line.p1[0];
    const dy = line.p2[1] - line.p1[1];
    const len = Math.hypot(dx, dy) || 1;
    const nx = (-dy / len) * side;
    const ny = (dx / len) * side;
    const reach = 60 * s;
    const ex = mx + nx * reach;
    const ey = my + ny * reach;
    const head = 12 * s;
    const wing = 8 * s;
    return (
      <g pointerEvents="none">
        <line x1={mx + nx * 6 * s} y1={my + ny * 6 * s} x2={ex - nx * head} y2={ey - ny * head} stroke={colour} strokeWidth={3.5 * s} />
        <path d={`M${ex} ${ey}L${ex - nx * head + ny * wing} ${ey - ny * head - nx * wing}L${ex - nx * head - ny * wing} ${ey - ny * head + nx * wing}Z`} fill={colour} />
        {label(ex + nx * 9 * s, ey + ny * 9 * s + 5 * s, fmtName(name), nx >= 0 ? 'start' : 'end')}
      </g>
    );
  };

  return (
    <div className="stage">
      <img src={imageUrl} alt="First frame of the selected video" draggable={false} />
      <svg
        ref={svg}
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="xMidYMid meet"
        style={{ cursor: drawing ? 'crosshair' : 'default' }}
        onPointerDown={(e) => drawing && onAddCorner(clamp(toFrame(e)))}
        onPointerMove={move}
        onPointerUp={() => setDrag(null)}
        onPointerCancel={() => setDrag(null)}
      >
        {zones.map((z) => {
          const on = z.id === selectedZone;
          return (
            <g key={z.id} onPointerDown={() => !drawing && onSelectZone(z.id)}>
              <polygon points={z.polygon.map((p) => p.join(',')).join(' ')} fill={on ? 'rgba(44,3,91,.34)' : 'rgba(44,3,91,.2)'} stroke="#fff" strokeWidth={(on ? 2.5 : 1.5) * s} />
              {label(z.polygon[0][0] + 8 * s, z.polygon[0][1] + 22 * s, `Zone ${z.id}`)}
              {on &&
                z.polygon.map((p, i) => (
                  <circle
                    key={i}
                    className="h"
                    cx={p[0]}
                    cy={p[1]}
                    r={6 * s}
                    fill="#fff"
                    stroke="#2C035B"
                    strokeWidth={2 * s}
                    onPointerDown={(e) => begin(e, { kind: 'vertex', id: z.id, index: i })}
                  />
                ))}
            </g>
          );
        })}
        {drawing && drawing.length > 0 && (
          <g pointerEvents="none">
            <polyline points={drawing.map((p) => p.join(',')).join(' ')} fill="rgba(232,130,20,.2)" stroke="#E88214" strokeWidth={2.5 * s} strokeDasharray={`${8 * s} ${6 * s}`} />
            {drawing.map((p, i) => (
              <circle key={i} cx={p[0]} cy={p[1]} r={5 * s} fill="#E88214" stroke="#fff" strokeWidth={1.5 * s} />
            ))}
          </g>
        )}
        {lines.map((line) => {
          const on = line.id === selectedLine;
          return (
            <g key={line.id}>
              <line
                x1={line.p1[0]}
                y1={line.p1[1]}
                x2={line.p2[0]}
                y2={line.p2[1]}
                stroke="transparent"
                strokeWidth={24 * s}
                style={{ cursor: drawing ? 'crosshair' : 'move' }}
                onPointerDown={(e) => {
                  if (drawing) return;
                  onSelectLine(line.id);
                  begin(e, { kind: 'body', id: line.id, origin: toFrame(e), line });
                }}
              />
              <line x1={line.p1[0]} y1={line.p1[1]} x2={line.p2[0]} y2={line.p2[1]} stroke={on ? '#E88214' : '#fff'} strokeWidth={5 * s} strokeLinecap="round" pointerEvents="none" />
              {on && arrow(line, 1, '#E88214', line.positive_label)}
              {on && arrow(line, -1, '#CDBDF5', line.negative_label)}
              {!on && label((line.p1[0] + line.p2[0]) / 2 + 8 * s, (line.p1[1] + line.p2[1]) / 2, line.id)}
              {(['p1', 'p2'] as const).map((part) => (
                <circle
                  key={part}
                  className="h"
                  cx={line[part][0]}
                  cy={line[part][1]}
                  r={(on ? 12 : 8) * s}
                  fill="#fff"
                  stroke={on ? '#E88214' : '#2C035B'}
                  strokeWidth={(on ? 5 : 3) * s}
                  tabIndex={0}
                  role="slider"
                  aria-label={`Line ${line.id} ${part === 'p1' ? 'start' : 'end'} point. Use the arrow keys to move it.`}
                  aria-valuetext={`x ${line[part][0]}, y ${line[part][1]}`}
                  onPointerDown={(e) => {
                    if (drawing) return;
                    onSelectLine(line.id);
                    begin(e, { kind: part, id: line.id });
                  }}
                  onKeyDown={(e) => nudge(e, line, part)}
                  onFocus={() => onSelectLine(line.id)}
                />
              ))}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
