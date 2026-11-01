import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, useParams } from 'react-router';
import { api } from '../api';
import { useAsync, useCountUp } from '../lib/useAsync';
import { useToast } from '../lib/toasts';
import { fmtDate, fmtDevice, fmtDuration, fmtName, fmtRate, fmtSigned, runHash } from '../lib/format';
import { CrossingChart, GLASS_COLOURS, Gauge, SERIES_COLOURS, Sparkline, eventKey, seriesOf } from '../components/charts';
import type { EventRow, RunDetail } from '../types';

type Tab = 'overview' | 'evaluation' | 'details';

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
  const facts: [string, string][] = rec
    ? [
        ['Lighting', rec.lighting],
        ['Weather', rec.weather],
        ['Crowd level', rec.crowd_level],
        ['Occlusion', rec.occlusion_level],
        ['Length', fmtDuration(m.frames_reported / m.fps)],
        ['Frame size', `${m.width} by ${m.height}`],
      ]
    : [
        ['Length', fmtDuration(m.frames_reported / m.fps)],
        ['Frame size', `${m.width} by ${m.height}`],
      ];
  return (
    <section className="card enter" style={{ ['--d' as string]: '.05s' }}>
      <div className="row">
        <h2 style={{ overflowWrap: 'anywhere' }}>{d.row.video}</h2>
        {rec && <span className={`tag ${rec.split === 'test' ? 'test' : ''}`}>{rec.split} set</span>}
      </div>
      <div className="sub">{rec?.notes || rec?.location_code || 'Not in the recording log'}</div>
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

function CrossingsCard({ d, events, time, onSeek }: { d: RunDetail; events: EventRow[]; time: number | null; onSeek?: (t: number) => void }) {
  const series = seriesOf(d.manifest.config.lines);
  const duration = d.manifest.video.frames_processed / d.manifest.video.fps;
  const many = d.manifest.config.lines.length > 1;
  return (
    <section className="card enter" style={{ ['--d' as string]: '.15s' }}>
      <div className="row">
        <h2>{many ? 'Crossings' : `Crossings on line ${d.manifest.config.lines[0].id}`}</h2>
        {time != null && <span className="sub">{time.toFixed(1)} s</span>}
      </div>
      <div className="flow">
        {series.map((s, i) => {
          // before the video starts (or without one), show the run's totals
          const list = events.filter((e) => eventKey(e) === s.key);
          const n = time == null ? list.length : list.filter((e) => Number(e.t_sec) <= time).length;
          return (
            <div key={s.key}>
              <div className="n" style={{ color: SERIES_COLOURS[i % SERIES_COLOURS.length] }}>
                {n}
              </div>
              <div className="l">
                <i className="sw" style={{ background: SERIES_COLOURS[i % SERIES_COLOURS.length] }} />
                {many ? `${s.line} ` : ''}
                {fmtName(s.direction)}
              </div>
            </div>
          );
        })}
      </div>
      <CrossingChart series={series} events={events} duration={duration} time={time} onSeek={onSeek} />
      {time != null && (
        <div className="sub" style={{ marginTop: 4 }}>
          Run total: {d.summary.total_crossing_events} crossings
        </div>
      )}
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

function EventsPanel({ d, events, now, onSeek }: { d: RunDetail; events: EventRow[]; now: number; onSeek?: (t: number) => void }) {
  const series = seriesOf(d.manifest.config.lines);
  const many = d.manifest.config.lines.length > 1;
  const wrap = useRef<HTMLDivElement>(null);
  const rows = useRef<(HTMLTableRowElement | null)[]>([]);

  useEffect(() => {
    const row = rows.current[now];
    if (row && wrap.current) wrap.current.scrollTo({ top: Math.max(0, row.offsetTop - wrap.current.clientHeight / 2), behavior: 'smooth' });
  }, [now]);

  return (
    <section className="glass enter p-events" style={{ ['--d' as string]: '.55s' }}>
      <div className="row">
        <h3>Crossing events</h3>
        {onSeek && <span className="sub">Click a row to jump to it</span>}
      </div>
      <div className="tw" ref={wrap}>
        <table>
          <thead>
            <tr>
              <th>Event</th>
              <th>Time</th>
              <th>Frame</th>
              {many && <th>Line</th>}
              <th>Direction</th>
              <th>Track</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e, i) => {
              const colour = GLASS_COLOURS[series.findIndex((s) => s.key === eventKey(e)) % GLASS_COLOURS.length];
              return (
                <tr
                  key={e.event_id}
                  ref={(el) => {
                    rows.current[i] = el;
                  }}
                  className={`${onSeek ? 'click' : ''} ${i === now ? 'now' : ''}`}
                  tabIndex={onSeek ? 0 : undefined}
                  onClick={onSeek && (() => onSeek(Number(e.t_sec) - 1))}
                  onKeyDown={onSeek && ((ev) => ev.key === 'Enter' && onSeek(Number(e.t_sec) - 1))}
                >
                  <td>{e.event_id}</td>
                  <td>{Number(e.t_sec).toFixed(1)} s</td>
                  <td>{e.frame}</td>
                  {many && <td>{e.line_id}</td>}
                  <td>
                    <span className="d">
                      <i className="sw" style={{ background: colour }} />
                      {fmtName(e.direction)}
                    </span>
                  </td>
                  <td>#{e.track_id}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!events.length && <div className="sub" style={{ padding: 8 }}>This run recorded no crossings.</div>}
      </div>
    </section>
  );
}

function ChecksPanel({ d, onEvaluate }: { d: RunDetail; onEvaluate: string }) {
  const passed = d.checks.filter((c) => c.ok).length;
  const ev = d.evaluation?.overall;
  return (
    <section className="glass enter p-checks" style={{ ['--d' as string]: '.7s' }}>
      <h3>Consistency checks</h3>
      <div className="sub">Dashboard, event log and export agree</div>
      <Gauge part={passed} whole={d.checks.length} label={(v) => `${Math.round(v)} of ${d.checks.length}`} sub="passed" />
      {ev ? (
        <>
          <div className="line" style={{ marginTop: 6 }}>
            <span>Precision</span>
            <b>{fmtRate(ev.precision)}</b>
          </div>
          <div className="line">
            <span>Recall</span>
            <b>{fmtRate(ev.recall)}</b>
          </div>
          <div className="line">
            <span>Count error</span>
            <b>{fmtSigned(ev.count_error)}</b>
          </div>
        </>
      ) : (
        <>
          <div className="line" style={{ marginTop: 6 }}>
            <span>Accuracy</span>
            <b>Not evaluated</b>
          </div>
          <div className="sub" style={{ margin: '0 0 8px' }}>
            Precision and recall appear once you upload labels.
          </div>
          <NavLink className="btn g w" to={onEvaluate}>
            Upload labels
          </NavLink>
        </>
      )}
    </section>
  );
}

function StatsPanel({ d, occupancy }: { d: RunDetail; occupancy: Record<string, number[]> | undefined }) {
  const t = d.manifest.timing;
  return (
    <section className="glass enter p-stats" style={{ ['--d' as string]: '.85s' }}>
      {Object.entries(d.summary.occupancy).map(([zone, z]) => (
        <div key={zone}>
          <h3>Zone {zone} occupancy</h3>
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
      <div className="line">
        <span>Track IDs (not a person count)</span>
        <b>{d.summary.unique_track_ids}</b>
      </div>
    </section>
  );
}

function EvaluationPanels({ d, onDone, onSeek }: { d: RunDetail; onDone: () => void; onSeek?: (t: number) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [tol, setTol] = useState('1');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const ev = d.evaluation;
  const errors = d.matches.filter((m) => m.status !== 'TP');
  const fps = d.manifest.video.fps;

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setError(undefined);
    try {
      await api.evaluate(d.row.run_id, file, Number(tol));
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
          <h3>Compare with your labels</h3>
          <div className="sub">
            Upload the crossing labels you made with scripts/annotate.py. Labels must be made without looking at this
            run's results.
          </div>
        </div>
        <div className="grid2">
          <label className="f">
            <span className="sub">Label file (CSV)</span>
            <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="f">
            <span className="sub">Match within (seconds)</span>
            <input type="number" min="0.1" max="10" step="0.1" value={tol} onChange={(e) => setTol(e.target.value)} />
          </label>
        </div>
        <button className="btn o" disabled={!file || busy} onClick={submit}>
          {busy ? 'Scoring' : ev ? 'Score again with these labels' : 'Score this run'}
        </button>
        {error && <div className="notice error">{error}</div>}
        {ev && (
          <>
            <div className="sub">
              Labels: {ev.annotations}, matched within {ev.tolerance_frames} frames
            </div>
            <div className="tw" style={{ flex: 'none', overflow: 'visible' }}>
              <table>
                <thead>
                  <tr>
                    <th>Direction</th>
                    <th>Labels</th>
                    <th>Counted</th>
                    <th>Error</th>
                    <th>TP</th>
                    <th>FP</th>
                    <th>FN</th>
                  </tr>
                </thead>
                <tbody>
                  {ev.per_direction.map((r) => (
                    <tr key={`${r.line_id}/${r.direction}`}>
                      <td>
                        {r.line_id} {fmtName(r.direction)}
                      </td>
                      <td>{r.annotated}</td>
                      <td>{r.predicted}</td>
                      <td>{fmtSigned(r.count_error)}</td>
                      <td>{r.tp}</td>
                      <td>{r.fp}</td>
                      <td>{r.fn}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h3>Errors to inspect ({errors.length})</h3>
            <div className="sub">FP means an extra count; FN means a missed crossing.</div>
            <div className="tw" style={{ minHeight: 90 }}>
              <table>
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Direction</th>
                    <th>Label frame</th>
                    <th>Counted frame</th>
                    <th>Track</th>
                  </tr>
                </thead>
                <tbody>
                  {errors.map((m, i) => {
                    const frame = Number(m.pred_frame || m.gt_frame);
                    return (
                      <tr key={i} className={onSeek ? 'click' : ''} onClick={onSeek && (() => onSeek(frame / fps - 1))}>
                        <td>{m.status}</td>
                        <td>{fmtName(m.direction)}</td>
                        <td>{m.gt_frame || 'None'}</td>
                        <td>{m.pred_frame || 'None'}</td>
                        <td>{m.track_id ? `#${m.track_id}` : 'None'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
      <section className="glass p-checks">
        <h3>Accuracy</h3>
        {ev ? (
          <>
            <Gauge part={ev.overall.tp} whole={Math.max(ev.overall.annotated, 1)} label={(v) => `${Math.round(v)} of ${ev.overall.annotated}`} sub="labelled crossings found" />
            <div className="line" style={{ marginTop: 6 }}>
              <span>Precision</span>
              <b>{fmtRate(ev.overall.precision)}</b>
            </div>
            <div className="line">
              <span>Recall</span>
              <b>{fmtRate(ev.overall.recall)}</b>
            </div>
            <div className="line">
              <span>Count error</span>
              <b>{fmtSigned(ev.overall.count_error)}</b>
            </div>
          </>
        ) : (
          <div className="sub" style={{ marginTop: 6 }}>
            Not evaluated yet. No accuracy figure exists until labels are uploaded.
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
  const occupancy = useAsync(() => api.occupancy(runId), `occ-${runId}`);
  const toast = useToast();

  const video = useRef<HTMLVideoElement>(null);
  const [time, setTime] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const [hidePanels, setHidePanels] = useState(false);
  const alerted = useRef('');
  const alertTimer = useRef<number | undefined>(undefined);

  const d = detail.data;
  const rows = useMemo(() => events.data ?? [], [events.data]);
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

  // a pending alert belongs to this section of this run; don't let it fire after leaving
  useEffect(() => () => window.clearTimeout(alertTimer.current), [tab]);

  // alerts worth a look, shown once per run
  useEffect(() => {
    if (!d || !events.data || tab !== 'overview' || alerted.current === runId) return;
    alerted.current = runId;
    const failed = d.checks.filter((c) => !c.ok);
    if (failed.length) {
      toast({ title: `${failed.length} consistency check failed`, message: failed[0].check, tone: 'error', ms: 15000 });
    }
    const byTrack = new Map<string, EventRow[]>();
    for (const e of events.data) {
      const key = `${e.line_id}/${e.track_id}`;
      byTrack.set(key, [...(byTrack.get(key) ?? []), e]);
    }
    const back = [...byTrack.values()].filter((list) => new Set(list.map((e) => e.direction)).size > 1);
    if (back.length) {
      const first = back[0][0];
      alertTimer.current = window.setTimeout(() => {
        toast({
          title: `${back.length} ${back.length === 1 ? 'track' : 'tracks'} crossed back`,
          message: `Worth checking: a turn-back or a tracking error? ${hasVideo ? 'Click to see' : 'First:'} track ${first.track_id} at frame ${first.frame}.`,
          ms: 10000,
          onClick: hasVideo ? () => seek(Number(first.t_sec) - 1) : undefined,
        });
      }, 1600);
    }
  }, [d, events.data, runId, tab, toast, seek, hasVideo]);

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

  let now = -1;
  if (time != null) rows.forEach((e, i) => {
    if (Number(e.t_sec) <= time) now = i;
  });
  const oldVideo = d.files.includes('annotated.mp4');

  return (
    <div className="main">
      <Rail runId={runId} tab={tab} />
      <aside className="side">
        <RecordingCard d={d} />
        <CrossingsCard d={d} events={rows} time={hasVideo ? time : null} onSeek={onSeek} />
        <ProgressCard d={d} />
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
            {oldVideo ? 'This run saved annotated.mp4, which browsers can\'t play. Download it under Details.' : 'This run was made without a video.'}
          </div>
        )}
        {tab === 'overview' && (
          <>
            <EventsPanel d={d} events={rows} now={now} onSeek={onSeek} />
            <ChecksPanel d={d} onEvaluate={`/runs/${runId}/evaluation`} />
            <StatsPanel d={d} occupancy={occupancy.data} />
          </>
        )}
        {tab === 'evaluation' && <EvaluationPanels d={d} onDone={detail.reload} onSeek={onSeek} />}
        {tab === 'details' && <DetailsPanel d={d} />}
      </main>
    </div>
  );
}
