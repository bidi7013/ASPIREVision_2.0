import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, useParams } from 'react-router';
import { api } from '../api';
import { useAsync, useCountUp } from '../lib/useAsync';
import { useToast } from '../lib/toasts';
import { fmtDate, fmtDevice, fmtDuration, fmtName, fmtSigned, runHash } from '../lib/format';
import { GLASS_COLOURS, Gauge, SERIES_COLOURS, Sparkline, StepChart, seriesOf } from '../components/charts';
import type { EventRow, PersonRow, RunDetail } from '../types';

type Tab = 'overview' | 'evaluation' | 'details';

const REASONS: Record<string, string> = { counted: 'Counted', too_short: 'Too short', on_vehicle: 'Rider' };

function Rail({ runId, tab }: { runId: string; tab: Tab }) {
  const items: { key: Tab; label: string; icon: React.ReactNode }[] = [
    {
      key: 'overview',
      label: 'Overview',
      icon: (
        <svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor">
          <rect x="1" y="1" width="7" height="7" rx="2" />
          <rect x="10" y="1" width="7" height="7" rx="2" />
          <rect x="1" y="10" width="7" height="7" rx="2" />
          <rect x="10" y="10" width="7" height="7" rx="2" />
        </svg>
      ),
    },
    {
      key: 'evaluation',
      label: 'Evaluation',
      icon: (
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 9.5 7 13.5 15 4.5" />
        </svg>
      ),
    },
    {
      key: 'details',
      label: 'Details',
      icon: (
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
          <path d="M3 5h12M3 9h12M3 13h8" />
        </svg>
      ),
    },
  ];
  return (
    <nav className="rail" aria-label="Run sections">
      {items.map((it) => (
        <NavLink
          key={it.key}
          to={it.key === 'overview' ? `/runs/${runId}` : `/runs/${runId}/${it.key}`}
          className={tab === it.key ? 'active' : ''}
          title={it.label}
          aria-label={it.label}
          end
        >
          {it.icon}
        </NavLink>
      ))}
    </nav>
  );
}

function RecordingCard({ d }: { d: RunDetail }) {
  const rec = d.recording;
  const m = d.manifest.video;
  const length = fmtDuration(m.frames_processed / m.fps);
  const facts: [string, string][] = rec
    ? [
        ['Lighting', rec.lighting],
        ['Crowd level', rec.crowd_level],
        ['Length', length],
        ['Frame size', `${m.width} by ${m.height}`],
      ]
    : [
        ['Length', length],
        ['Frame size', `${m.width} by ${m.height}`],
      ];
  return (
    <section className="card enter" style={{ ['--d' as string]: '.05s' }}>
      <div className="row">
        <h2 style={{ overflowWrap: 'anywhere' }}>{d.row.video}</h2>
        {rec && <span className={`tag ${rec.split === 'test' ? 'test' : ''}`}>{rec.split} set</span>}
      </div>
      <div className="sub">{rec?.location_code ?? 'Not in the recording log'}</div>
      <dl className="kv">
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v || 'Not recorded'}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function PeopleCard({ d, people, time, onSeek }: { d: RunDetail; people: PersonRow[]; time: number | null; onSeek?: (t: number) => void }) {
  const total = d.summary.people_count;
  const shown = useCountUp(total ?? 0, 1200, 300);
  const firsts = useMemo(() => people.filter((p) => p.counted === '1').map((p) => Number(p.first_t_sec)), [people]);
  const duration = d.manifest.video.frames_processed / d.manifest.video.fps;
  if (total == null) {
    return (
      <section className="card enter" style={{ ['--d' as string]: '.15s' }}>
        <h2>People in this video</h2>
        <div className="notice">This run was made before the people count existed. Run the recording again to get it.</div>
      </section>
    );
  }
  return (
    <section className="card enter" style={{ ['--d' as string]: '.15s' }}>
      <div className="row">
        <h2>People in this video</h2>
        {time != null && <span className="sub">{time.toFixed(1)} s</span>}
      </div>
      <div className="big" style={{ marginTop: 8 }}>
        {Math.round(shown)}
      </div>
      <div className="sub">
        person appearances
        {time != null && `, ${firsts.filter((t) => t <= time).length} so far in the video`}
      </div>
      <StepChart series={[{ key: 'people', colour: SERIES_COLOURS[0], times: firsts }]} duration={duration} time={time} onSeek={onSeek} label="People counted over time" />
    </section>
  );
}

function CrossingsCard({ d, events, time }: { d: RunDetail; events: EventRow[]; time: number | null }) {
  const lines = d.manifest.config.lines ?? [];
  if (!lines.length) return null;
  const series = seriesOf(lines);
  return (
    <section className="card">
      <h2>Line crossings</h2>
      <div className="sub">Optional extra: crossings are not the people count</div>
      <div className="flow">
        {series.map((s, i) => {
          const list = events.filter((e) => `${e.line_id}/${e.direction}` === s.key);
          const n = time == null ? list.length : list.filter((e) => Number(e.t_sec) <= time).length;
          return (
            <div key={s.key}>
              <div className="n" style={{ color: SERIES_COLOURS[i % SERIES_COLOURS.length], fontSize: 22 }}>
                {n}
              </div>
              <div className="l">
                {lines.length > 1 ? `${s.line} ` : ''}
                {fmtName(s.direction)}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function ProgressCard({ d }: { d: RunDetail }) {
  const pct = useCountUp(100, 1300, 500);
  const v = d.manifest.video;
  return (
    <section className="card enter" style={{ ['--d' as string]: '.25s' }}>
      <div className="row">
        <h2>Run progress</h2>
        <b style={{ color: 'var(--ink)' }}>{Math.round(pct)}%</b>
      </div>
      <div className="sub">
        Processed {v.frames_processed} frames in {d.manifest.timing.wall_sec.toFixed(1)} s
      </div>
      <div className="bar">
        <i style={{ width: `${pct}%`, transition: 'none' }} />
      </div>
    </section>
  );
}

function PeoplePanel({ people, time, onSeek }: { people: PersonRow[]; time: number | null; onSeek?: (t: number) => void }) {
  const [show, setShow] = useState<'counted' | 'left' | 'all'>('counted');
  const wrap = useRef<HTMLDivElement>(null);
  const rows = useRef<(HTMLTableRowElement | null)[]>([]);

  // number the counted people in the order they appeared
  const numbered = useMemo(() => {
    let n = 0;
    return people.map((p) => ({ ...p, n: p.counted === '1' ? ++n : null }));
  }, [people]);
  const list = numbered.filter((p) => (show === 'all' ? true : show === 'counted' ? p.counted === '1' : p.counted !== '1'));

  let now = -1;
  if (time != null) {
    list.forEach((p, i) => {
      if (Number(p.first_t_sec) <= time) now = i;
    });
  }
  useEffect(() => {
    const row = rows.current[now];
    if (row && wrap.current) wrap.current.scrollTo({ top: Math.max(0, row.offsetTop - wrap.current.clientHeight / 2), behavior: 'smooth' });
  }, [now]);

  const left = people.length - numbered.filter((p) => p.n != null).length;
  return (
    <section className="glass enter p-events" style={{ ['--d' as string]: '.55s' }}>
      <div className="row" style={{ alignItems: 'center' }}>
        <h3>{onSeek ? 'People: click a row to see them' : 'People'}</h3>
        <div className="seg" style={{ flex: 'none' }}>
          {(
            [
              ['counted', `Counted (${people.length - left})`],
              ['left', `Left out (${left})`],
              ['all', 'All'],
            ] as const
          ).map(([k, label]) => (
            <button key={k} className={show === k ? 'on' : ''} style={{ padding: '3px 10px', fontSize: 12 }} onClick={() => setShow(k)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="tw" ref={wrap}>
        <table>
          <thead>
            <tr>
              <th>Person</th>
              <th>First seen</th>
              <th>Seen for</th>
              <th>Track</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {list.map((p, i) => (
              <tr
                key={p.track_id}
                ref={(el) => {
                  rows.current[i] = el;
                }}
                className={`${onSeek ? 'click' : ''} ${i === now ? 'now' : ''}`}
                tabIndex={onSeek ? 0 : undefined}
                onClick={onSeek && (() => onSeek(Number(p.first_t_sec) - 0.5))}
                onKeyDown={onSeek && ((ev) => ev.key === 'Enter' && onSeek(Number(p.first_t_sec) - 0.5))}
              >
                <td>{p.n ?? 'Not counted'}</td>
                <td>{Number(p.first_t_sec).toFixed(1)} s</td>
                <td>{Number(p.seconds).toFixed(1)} s</td>
                <td>#{p.track_id}</td>
                <td>
                  <span className="d">
                    <i className="sw" style={{ background: p.counted === '1' ? GLASS_COLOURS[0] : GLASS_COLOURS[1] }} />
                    {REASONS[p.reason] ?? p.reason}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.length && (
          <div className="sub" style={{ padding: 8 }}>
            {show === 'left' ? 'Every track was counted.' : 'No people were counted in this run.'}
          </div>
        )}
      </div>
    </section>
  );
}

function ChecksPanel({ d, onEvaluate }: { d: RunDetail; onEvaluate: string }) {
  const passed = d.checks.filter((c) => c.ok).length;
  const ev = d.people_evaluation;
  return (
    <section className="glass enter p-checks" style={{ ['--d' as string]: '.7s' }}>
      <h3>Consistency checks</h3>
      <div className="sub">Screen, exports and tracks agree</div>
      <Gauge part={passed} whole={d.checks.length} label={(v) => `${Math.round(v)} of ${d.checks.length}`} sub="passed" />
      {ev ? (
        <>
          <div className="line" style={{ marginTop: 6 }}>
            <span>Hand count{ev.scored_until_sec ? ` (first ${ev.scored_until_sec} s)` : ''}</span>
            <b>{ev.hand_count}</b>
          </div>
          <div className="line">
            <span>Count error</span>
            <b>
              {fmtSigned(ev.count_error)}
              {ev.abs_pct_error != null && ` (${ev.abs_pct_error}%)`}
            </b>
          </div>
        </>
      ) : (
        <>
          <div className="line" style={{ marginTop: 6 }}>
            <span>Accuracy</span>
            <b>Not evaluated</b>
          </div>
          <div className="sub" style={{ margin: '0 0 8px' }}>
            The count's error is unknown until you upload a hand count.
          </div>
          <NavLink className="btn g w" to={onEvaluate}>
            Upload hand count
          </NavLink>
        </>
      )}
    </section>
  );
}

function StatsPanel({ d, occupancy }: { d: RunDetail; occupancy: Record<string, number[]> | undefined }) {
  const t = d.manifest.timing;
  const nc = d.summary.not_counted;
  return (
    <section className="glass enter p-stats" style={{ ['--d' as string]: '.85s' }}>
      <h3>Left out of the count</h3>
      {nc && (
        <>
          <div className="line" style={{ marginTop: 6 }}>
            <span>Too short to trust</span>
            <b>{nc.too_short}</b>
          </div>
          <div className="line">
            <span>Riders</span>
            <b>{nc.on_vehicle}</b>
          </div>
        </>
      )}
      <div className="line">
        <span>All track IDs (not a person count)</span>
        <b>{d.summary.unique_track_ids}</b>
      </div>
      {Object.entries(d.summary.occupancy).map(([zone, z]) => (
        <div key={zone} style={{ marginTop: 8 }}>
          <h3>Zone {zone}</h3>
          {occupancy?.[zone] && <Sparkline values={occupancy[zone]} peak={z.max} />}
          <div className="line">
            <span>Mean / peak in zone</span>
            <b>
              {z.mean.toFixed(1)} / {z.max}
            </b>
          </div>
        </div>
      ))}
      <div className="line">
        <span>Speed</span>
        <b>
          {t.throughput_fps?.toFixed(1)} fps on {fmtDevice(d.manifest.detector_device)}
        </b>
      </div>
    </section>
  );
}

function EvaluationPanels({ d, onDone, onSeek }: { d: RunDetail; onDone: () => void; onSeek?: (t: number) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [tol, setTol] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const ev = d.people_evaluation;
  const crossing = d.evaluation;
  const differences = d.people_matches.filter((m) => m.status !== 'matched');
  const fps = d.manifest.video.fps;

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setError(undefined);
    try {
      await api.evaluate(d.row.run_id, file, tol ? Number(tol) : undefined);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <section className="glass p-left">
        <div>
          <h3>Compare with your hand count</h3>
          <div className="sub">
            Upload the file you made with scripts/annotate.py. Count people by hand without looking at this run's
            results, so your count stays independent.
          </div>
        </div>
        <div className="grid2">
          <label className="f">
            <span className="sub">Hand count file (CSV)</span>
            <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="f">
            <span className="sub">Match times within (seconds, optional)</span>
            <input type="number" min="0.1" max="30" step="0.5" placeholder="3" value={tol} onChange={(e) => setTol(e.target.value)} />
          </label>
        </div>
        <button className="btn o" disabled={!file || busy} onClick={() => void submit()}>
          {busy ? 'Scoring' : ev ? 'Score again with this file' : 'Score this run'}
        </button>
        {error && <div className="notice error">{error}</div>}
        {ev && (
          <>
            <div className="sub">Hand count file: {ev.labels}</div>
            <h3>Where the counts may differ ({differences.length})</h3>
            <div className="sub">
              A guide for finding errors. It compares first-appearance times, not who each person is, so it can't prove
              who was missed.
            </div>
            <div className="tw" style={{ minHeight: 90 }}>
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Your frame</th>
                    <th>System frame</th>
                    <th>Track</th>
                  </tr>
                </thead>
                <tbody>
                  {differences.map((m, i) => {
                    const frame = Number(m.system_frame || m.label_frame);
                    return (
                      <tr key={i} className={onSeek ? 'click' : ''} onClick={onSeek && (() => onSeek(frame / fps - 1))}>
                        <td>{m.status === 'missed' ? 'System may have missed' : 'System may have added'}</td>
                        <td>{m.label_frame || 'None'}</td>
                        <td>{m.system_frame || 'None'}</td>
                        <td>{m.track_id ? `#${m.track_id}` : 'None'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
        {crossing && (
          <div>
            <h3>Line crossings (optional extra)</h3>
            <div className="sub">
              {crossing.annotations}: count error {fmtSigned(crossing.overall.count_error)}, precision {crossing.overall.precision ?? 'n/a'}, recall{' '}
              {crossing.overall.recall ?? 'n/a'}
            </div>
          </div>
        )}
      </section>
      <section className="glass p-checks">
        <h3>People count accuracy</h3>
        {ev ? (
          <>
            <Gauge
              part={Math.min(ev.system_count, ev.hand_count)}
              whole={Math.max(ev.system_count, ev.hand_count, 1)}
              label={(v) => `${Math.round(v)}`}
              sub={`of ${Math.max(ev.system_count, ev.hand_count)} agree`}
            />
            {ev.scored_until_sec ? (
              <div className="sub" style={{ marginTop: 6 }}>
                Scored on the first {ev.scored_until_sec} s only, the part the hand count covers
              </div>
            ) : null}
            <div className="line" style={{ marginTop: 6 }}>
              <span>Hand count</span>
              <b>{ev.hand_count}</b>
            </div>
            <div className="line">
              <span>System count</span>
              <b>{ev.system_count}</b>
            </div>
            <div className="line">
              <span>Count error</span>
              <b>
                {fmtSigned(ev.count_error)}
                {ev.abs_pct_error != null && ` (${ev.abs_pct_error}%)`}
              </b>
            </div>
          </>
        ) : (
          <div className="sub" style={{ marginTop: 6 }}>
            Not evaluated yet. No accuracy figure exists until you upload a hand count.
          </div>
        )}
      </section>
    </>
  );
}

function DetailsPanel({ d }: { d: RunDetail }) {
  const m = d.manifest;
  const cmd = [
    `python scripts/run.py --config ${m.config_file.replace(/\\/g, '/')}`,
    m.detector_backend === 'onnx' ? `--model ${m.config.detector.model.replace(/\\/g, '/')}` : '',
    m.config.detector.device ? `--device ${m.config.detector.device}` : '',
    d.row.has_video || d.files.includes('annotated.mp4') ? '' : '--no-video',
  ]
    .filter(Boolean)
    .join(' ');
  const facts: [string, string][] = [
    ['Run ID', m.run_id],
    ['Started', fmtDate(m.created_utc)],
    ['Config hash', m.config_hash],
    ['Detector', `${m.detector_backend}, ${m.config.detector.model.replace(/\\/g, '/')}`],
    ['Device', fmtDevice(m.detector_device)],
    ['Tracker', m.tracker],
    ['Detection', `${m.timing.detector_ms_per_frame} ms per frame`],
    ['Tracking', `${m.timing.tracker_ms_per_frame} ms per frame`],
  ];
  if (m.people_settings) {
    facts.push(['Minimum time seen', `${m.people_settings.min_seconds} s`]);
    facts.push(['Riders', m.people_settings.exclude_riders ? 'Left out' : 'Counted']);
  }
  return (
    <section className="glass p-left" style={{ width: 'min(calc(100% - 28px), 720px)' }}>
      <div>
        <h3>Repeat this run from the command line</h3>
        <code style={{ marginTop: 6 }}>{cmd}</code>
        <div className="sub" style={{ marginTop: 4 }}>
          If the config file has changed since, the settings used here are in manifest.json.
        </div>
      </div>
      <dl className="kv" style={{ marginTop: 0 }}>
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h3>Consistency checks</h3>
        {d.checks.map((c) => (
          <div className="line" key={c.check}>
            <span>{c.check}</span>
            <b className={c.ok ? 'ok' : 'fail'}>{c.ok ? 'PASS' : `FAIL (${c.values})`}</b>
          </div>
        ))}
      </div>
      <div>
        <h3>Files</h3>
        <div className="chips">
          {d.files.map((f) =>
            f === 'dashboard.html' ? (
              <a key={f} className="btn g" href={api.fileUrl(m.run_id, f)} target="_blank" rel="noreferrer">
                {f}
              </a>
            ) : (
              <a key={f} className="btn g" href={api.fileUrl(m.run_id, f, true)}>
                {f}
              </a>
            ),
          )}
        </div>
      </div>
      <details>
        <summary>All settings and versions</summary>
        <pre>{JSON.stringify({ config: m.config, versions: m.versions, model_sha256: m.model_sha256 }, null, 2)}</pre>
      </details>
    </section>
  );
}

export function RunPage() {
  const { runId = '' } = useParams();
  return <RunView key={runId} runId={runId} />; // a fresh view per run, so nothing from the last one lingers
}

function RunView({ runId }: { runId: string }) {
  const { tab: rawTab } = useParams();
  const tab: Tab = rawTab === 'evaluation' || rawTab === 'details' ? rawTab : 'overview';
  const detail = useAsync(() => api.run(runId), `run-${runId}`);
  const events = useAsync(() => api.events(runId), `events-${runId}`);
  const people = useAsync(() => api.people(runId), `people-${runId}`);
  const occupancy = useAsync(() => api.occupancy(runId), `occ-${runId}`);
  const toast = useToast();

  const video = useRef<HTMLVideoElement>(null);
  const [time, setTime] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const [hidePanels, setHidePanels] = useState(false);
  const alerted = useRef(false);

  const d = detail.data;
  const rows = useMemo(() => people.data ?? [], [people.data]);
  const hasVideo = !!d?.row.has_video && !videoFailed;

  useEffect(() => {
    document.title = `Run ${runHash(runId)} | ASPIRE-Vision`;
  }, [runId]);

  // keep the clock, chart marker and table following the video while it plays
  useEffect(() => {
    if (!hasVideo) return;
    let raf = 0;
    const loop = () => {
      const v = video.current;
      if (v && !v.paused) setTime(v.currentTime);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [hasVideo]);

  const seek = useCallback((t: number) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = Math.max(0, t);
    setTime(v.currentTime);
    v.play().catch(() => {});
  }, []);
  const onSeek = hasVideo ? seek : undefined;

  // a failed check is the one thing worth interrupting for
  useEffect(() => {
    if (!d || alerted.current) return;
    alerted.current = true;
    const failed = d.checks.filter((c) => !c.ok);
    if (failed.length) {
      toast({ title: `${failed.length} consistency check failed`, message: failed[0].check, tone: 'error', ms: 15000 });
    }
  }, [d, toast]);

  if (detail.error) {
    return (
      <div className="main">
        <div className="rail" />
        <aside className="side">
          <section className="card">
            <h2>Run not found</h2>
            <div className="notice error">{detail.error.message}</div>
            <NavLink className="btn p w" style={{ marginTop: 10 }} to="/">
              Back to all runs
            </NavLink>
          </section>
        </aside>
        <main className="hero" />
      </div>
    );
  }
  if (!d) {
    return (
      <div className="main">
        <div className="rail" />
        <aside className="side" />
        <main className="hero" />
      </div>
    );
  }

  const oldVideo = d.files.includes('annotated.mp4');
  const reload = () => detail.reload();

  return (
    <div className="main">
      <Rail runId={runId} tab={tab} />
      <aside className="side">
        <PeopleCard d={d} people={rows} time={hasVideo ? time : null} onSeek={onSeek} />
        <RecordingCard d={d} />
        <ProgressCard d={d} />
        <CrossingsCard d={d} events={events.data ?? []} time={hasVideo ? time : null} />
      </aside>
      <main className={`hero enter ${hidePanels ? 'hide-panels' : ''}`} style={{ ['--d' as string]: '.1s' }}>
        {hasVideo ? (
          <video
            ref={video}
            src={api.fileUrl(runId, 'annotated.webm')}
            muted
            loop
            playsInline
            autoPlay
            onPlay={() => setPaused(false)}
            onPause={() => setPaused(true)}
            onSeeked={(e) => setTime(e.currentTarget.currentTime)}
            onError={() => setVideoFailed(true)}
          />
        ) : d.video_available ? (
          <img className="still" alt={`First frame of ${d.row.video}`} src={api.frameUrl(d.row.video)} />
        ) : null}
        <div className="topbar">
          <span className="pill wide">
            Run {runHash(runId)}, {fmtDate(d.manifest.created_utc)}
          </span>
          <span className="spacer" />
          {hasVideo && (
            <button
              className="round"
              aria-label={paused ? 'Play video' : 'Pause video'}
              title="Play or pause"
              onClick={() => {
                const v = video.current;
                if (v) void (v.paused ? v.play() : v.pause());
              }}
            >
              <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor">
                {paused ? (
                  <path d="M3 1.5v11l9-5.5z" />
                ) : (
                  <>
                    <rect x="2" y="1" width="3.6" height="12" rx="1" />
                    <rect x="8.4" y="1" width="3.6" height="12" rx="1" />
                  </>
                )}
              </svg>
            </button>
          )}
          <button
            className="round"
            aria-pressed={hidePanels}
            aria-label={hidePanels ? 'Show panels' : 'Hide panels'}
            title="Show or hide panels, to see the whole video"
            onClick={() => setHidePanels((h) => !h)}
          >
            <svg width="17" height="17" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6">
              <path d="M1 9s3-5.5 8-5.5S17 9 17 9s-3 5.5-8 5.5S1 9 1 9Z" />
              <circle cx="9" cy="9" r="2.3" />
              {hidePanels && <path d="M3 15 15 3" />}
            </svg>
          </button>
        </div>
        {!hasVideo && tab === 'overview' && (
          <div className="hint" style={{ left: 'auto', right: 266, bottom: 'auto', top: 64, maxWidth: 280 }}>
            {oldVideo ? "This run saved annotated.mp4, which browsers can't play. Download it under Details." : 'This run was made without a video.'}
          </div>
        )}
        {tab === 'overview' && (
          <>
            {d.summary.people_count != null && <PeoplePanel people={rows} time={hasVideo ? time : null} onSeek={onSeek} />}
            <ChecksPanel d={d} onEvaluate={`/runs/${runId}/evaluation`} />
            <StatsPanel d={d} occupancy={occupancy.data} />
          </>
        )}
        {tab === 'evaluation' && <EvaluationPanels d={d} onDone={reload} onSeek={onSeek} />}
        {tab === 'details' && <DetailsPanel d={d} />}
      </main>
    </div>
  );
}
