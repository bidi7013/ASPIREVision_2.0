import type { EventRow } from '../types';
import { useCountUp } from '../lib/useAsync';

const W = 308;
const H = 150;
const L = 20;
const R = 6;
const T = 6;
const B = 22;

export const SERIES_COLOURS = ['#E88214', '#2C035B', '#8A3F8C', '#2E7DBE'];
/** The same colours for use on dark glass, where deep purple would disappear. */
export const GLASS_COLOURS = ['#E88214', '#CDBDF5', '#E8A9EA', '#86C4F0'];

export interface Series {
  key: string; // line_id/direction
  line: string;
  direction: string;
}

export function seriesOf(lines: { id: string; positive_label: string; negative_label: string }[]): Series[] {
  return lines.flatMap((ln) =>
    [ln.positive_label, ln.negative_label].map((direction) => ({ key: `${ln.id}/${direction}`, line: ln.id, direction })),
  );
}

export const eventKey = (e: EventRow) => `${e.line_id}/${e.direction}`;

/**
 * Crossings over time, one step line per direction. The dashed marker shows where the
 * video is, and clicking anywhere jumps the video to that moment.
 */
export function CrossingChart({
  series,
  events,
  duration,
  time,
  onSeek,
}: {
  series: Series[];
  events: EventRow[];
  duration: number;
  time: number | null;
  onSeek?: (t: number) => void;
}) {
  const span = Math.max(duration, 1);
  const byKey = series.map((s) => events.filter((e) => eventKey(e) === s.key).map((e) => Number(e.t_sec)));
  const top = Math.max(2, ...byKey.map((list) => list.length));
  const x = (t: number) => L + ((W - L - R) * t) / span;
  const y = (n: number) => H - B - ((H - B - T) * n) / top;
  const path = (list: number[]) => {
    let d = `M${x(0)} ${y(0)}`;
    list.forEach((t, i) => {
      d += `H${x(t).toFixed(1)}V${y(i + 1).toFixed(1)}`;
    });
    return `${d}H${x(span)}`;
  };
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((k) => Math.round(span * k));

  return (
    <svg
      className="chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={onSeek ? 'Crossings over time by direction. Click to jump the video.' : 'Crossings over time by direction.'}
      style={{ cursor: onSeek ? 'pointer' : 'default' }}
      onPointerDown={
        onSeek &&
        ((e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const px = ((e.clientX - r.left) * W) / r.width;
          onSeek(Math.max(0, Math.min(span, ((px - L) / (W - L - R)) * span)));
        })
      }
    >
      {[0, Math.round(top / 2), top].map((n) => (
        <g key={n}>
          <line x1={L} x2={W - R} y1={y(n)} y2={y(n)} stroke="#ECEAF0" />
          <text x={L - 5} y={y(n) + 4} textAnchor="end" fontSize="10.5" fill="#6D6578">
            {n}
          </text>
        </g>
      ))}
      {ticks.map((s) => (
        <text key={s} x={Math.min(x(s), W - R - 10)} y={H - 6} textAnchor="middle" fontSize="10.5" fill="#6D6578">
          {s}s
        </text>
      ))}
      {byKey.map((list, i) => (
        <path
          key={series[i].key}
          className="draw"
          style={{ ['--d' as string]: `${0.35 + i * 0.12}s` }}
          d={path(list)}
          fill="none"
          stroke={SERIES_COLOURS[i % SERIES_COLOURS.length]}
          strokeWidth="2.2"
          pathLength={1}
        />
      ))}
      {time != null && (
        <>
          <line x1={x(time)} x2={x(time)} y1={T} y2={H - B} stroke="#2C035B" strokeWidth="1.5" strokeDasharray="3 3" />
          {byKey.map((list, i) => (
            <circle
              key={series[i].key}
              cx={x(time)}
              cy={y(list.filter((t) => t <= time).length)}
              r="3.6"
              fill={SERIES_COLOURS[i % SERIES_COLOURS.length]}
              stroke="#fff"
              strokeWidth="1.4"
            />
          ))}
        </>
      )}
    </svg>
  );
}

export function Sparkline({ values, peak }: { values: number[]; peak: number }) {
  const w = 206;
  const h = 46;
  const top = Math.max(peak, 1);
  const sx = (i: number) => (i * w) / Math.max(values.length - 1, 1);
  const sy = (n: number) => h - 2 - (n * (h - 6)) / top;
  const line = values.map((n, i) => `${sx(i).toFixed(1)} ${sy(n).toFixed(1)}`).join('L');
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" height={h} aria-hidden="true">
      <path d={`M0 ${h}L${line}L${w} ${h}Z`} fill="rgba(232,130,20,.28)" />
      <path d={`M${line}`} fill="none" stroke="#E88214" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Half-circle gauge that sweeps up on load. `part` of `whole` sets the fill; the text is the caller's. */
export function Gauge({ part, whole, label, sub }: { part: number; whole: number; label: (v: number) => string; sub: string }) {
  const v = useCountUp(part, 1200, 500);
  const pct = whole ? (v / whole) * 100 : 0;
  return (
    <svg className="gauge" viewBox="0 0 200 112" aria-hidden="true">
      <path d="M16 104a84 84 0 0 1 168 0" fill="none" stroke="rgba(255,255,255,.16)" strokeWidth="14" strokeLinecap="round" />
      <path d="M16 104a84 84 0 0 1 168 0" fill="none" stroke="#E88214" strokeWidth="14" strokeLinecap="round" pathLength={100} strokeDasharray={`${pct} 100`} />
      <text x="100" y="88" textAnchor="middle" fill="#fff" fontSize="30" fontWeight="700">
        {label(v)}
      </text>
      <text x="100" y="105" textAnchor="middle" fill="rgba(255,255,255,.72)" fontSize="12">
        {sub}
      </text>
    </svg>
  );
}
