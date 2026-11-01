import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { api } from '../api';
import { useAsync } from '../lib/useAsync';
import { useJobs } from '../lib/jobs';
import { fmtDuration, fmtName } from '../lib/format';
import { LineZoneEditor } from '../components/LineZoneEditor';
import type { ConfigView, Line, Point, Zone } from '../types';

const NEW = '__new__';

function nextId(prefix: string, used: string[]): string {
  let n = 1;
  while (used.includes(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

export function NewRunPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { health, jobs, refresh } = useJobs();
  const videos = useAsync(() => api.videos(), 'videos');
  const configs = useAsync(() => api.configs(), 'configs');

  const videoName = params.get('video');
  const video = useMemo(() => videos.data?.find((v) => v.name === videoName) ?? null, [videos.data, videoName]);

  const [configName, setConfigName] = useState<string>(''); // the file to save to
  const [choice, setChoice] = useState<string>(NEW); // the config dropdown's value
  const [cfg, setCfg] = useState<ConfigView | null>(null);
  const [selectedLine, setSelectedLine] = useState<string | null>(null);
  const [selectedZone, setSelectedZone] = useState<string | null>(null);
  const [drawing, setDrawing] = useState<Point[] | null>(null);
  const [device, setDevice] = useState('auto');
  const [saveVideo, setSaveVideo] = useState(true);
  const [error, setError] = useState<string>();
  const [starting, setStarting] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const opened = useRef<string | null>(null);

  const job = jobs.find((j) => j.id === jobId) ?? null;
  const active = !!job && (job.status === 'queued' || job.status === 'running');
  const usable = useMemo(() => (videos.data ?? []).filter((v) => v.log && !v.error), [videos.data]);
  const devBases = useMemo(() => (configs.data ?? []).filter((c) => c.split === 'dev'), [configs.data]);

  useEffect(() => {
    document.title = 'New run | ASPIRE-Vision';
  }, []);

  // pick a recording by default, so the page never opens empty when one is ready
  useEffect(() => {
    if (!videoName && usable.length) setParams({ video: usable[0].name }, { replace: true });
  }, [videoName, usable, setParams]);

  const adopt = (view: ConfigView, name: string, value: string) => {
    setCfg(view);
    setConfigName(name);
    setChoice(value);
    setSelectedLine(view.lines[0]?.id ?? null);
    setSelectedZone(view.zones[0]?.id ?? null);
    setDrawing(null);
    setError(undefined);
  };

  const openConfig = async (value: string) => {
    if (!video) return;
    try {
      if (value === NEW) {
        const draft = await api.draft(video.name);
        adopt(draft, draft.name, NEW);
      } else {
        adopt(await api.config(value), value, value);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // load this recording's first config, or a draft if it has none
  useEffect(() => {
    if (!video || !video.log || opened.current === video.name) return;
    opened.current = video.name;
    void openConfig(video.configs[0] ?? NEW);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [video]);

  // open the results when this page's run finishes
  useEffect(() => {
    if (job?.status === 'succeeded' && job.run_id) navigate(`/runs/${job.run_id}`);
  }, [job?.status, job?.run_id, navigate]);

  const locked = !!cfg?.locked;
  const isNew = choice === NEW;
  const line = cfg?.lines.find((l) => l.id === selectedLine) ?? null;
  const zone = cfg?.zones.find((z) => z.id === selectedZone) ?? null;

  const edit = (patch: Partial<ConfigView>) => cfg && setCfg({ ...cfg, ...patch });
  const editLine = (patch: Partial<Line>) => cfg && line && edit({ lines: cfg.lines.map((l) => (l.id === line.id ? { ...l, ...patch } : l)) });

  const addLine = () => {
    if (!cfg || !video?.width || !video.height) return;
    const id = nextId('L', cfg.lines.map((l) => l.id));
    const x = Math.round(video.width * (cfg.lines.length ? 0.4 : 0.5));
    // a new line copies the existing settings, so test recordings stay locked to them
    const fresh: Line = {
      positive_label: 'left_to_right',
      negative_label: 'right_to_left',
      ...cfg.line_defaults,
      ...cfg.lines[0],
      id,
      p1: [x, Math.round(video.height * 0.8)],
      p2: [x, Math.round(video.height * 0.2)],
    };
    edit({ lines: [...cfg.lines, fresh] });
    setSelectedLine(id);
  };
  const removeLine = () => {
    if (!cfg || !line) return;
    const rest = cfg.lines.filter((l) => l.id !== line.id);
    edit({ lines: rest });
    setSelectedLine(rest[0]?.id ?? null);
  };

  const startZone = () => setDrawing([]);
  const finishZone = () => {
    if (!cfg || !drawing) return;
    if (drawing.length >= 3) {
      const id = zone && selectedZone ? zone.id : nextId('Z', cfg.zones.map((z) => z.id));
      const fresh: Zone = { id, polygon: drawing };
      edit({ zones: zone ? cfg.zones.map((z) => (z.id === id ? fresh : z)) : [...cfg.zones, fresh] });
      setSelectedZone(id);
    }
    setDrawing(null);
  };
  const removeZone = () => {
    if (!cfg || !zone) return;
    const rest = cfg.zones.filter((z) => z.id !== zone.id);
    edit({ zones: rest });
    setSelectedZone(rest[0]?.id ?? null);
  };
  const flip = () => line && editLine({ p1: line.p2, p2: line.p1 });

  const chooseBase = async (base: string) => {
    if (!video || !cfg) return;
    try {
      const d = await api.draft(video.name, base);
      // keep the line and zone positions; take the settings from the chosen dev config
      setCfg({
        ...cfg,
        base,
        conf: d.conf,
        tracker: d.tracker,
        people: d.people,
        line_defaults: d.line_defaults,
        lines: cfg.lines.map((l) => ({ ...l, ...d.line_defaults })),
      });
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const start = async () => {
    if (!cfg || !video) return;
    setStarting(true);
    setError(undefined);
    try {
      // settings are saved first, so the same YAML repeats this run from the command line
      await api.saveConfig(configName, {
        video: video.name,
        base: isNew ? cfg.base : undefined,
        conf: cfg.conf,
        tracker: cfg.tracker,
        people: cfg.people,
        lines: cfg.lines,
        zones: cfg.zones,
      });
      const started = await api.startRun(configName, device, saveVideo);
      setJobId(started.id);
      setChoice(configName);
      configs.reload();
      videos.reload();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStarting(false);
    }
  };

  const num = (value: string, fallback: number) => {
    const n = Number(value);
    return value === '' || Number.isNaN(n) ? fallback : n;
  };

  const blocked = videos.data && !usable.length;

  return (
    <div className="main">
      <div className="rail" />
      <aside className="side">
        <section className="card">
          <h2>Recording</h2>
          <div className="sub">Choose the video to process</div>
          {blocked ? (
            <div className="notice">
              No recording is ready yet. <Link to="/videos">Add one under Videos</Link> first.
            </div>
          ) : (
            <label className="f" style={{ marginTop: 10 }}>
              <span className="sr">Recording</span>
              <select
                value={videoName ?? ''}
                onChange={(e) => {
                  opened.current = null;
                  setCfg(null);
                  setParams({ video: e.target.value }, { replace: true });
                }}
              >
                {usable.map((v) => (
                  <option key={v.name} value={v.name}>
                    {v.name} ({v.log?.split} set)
                  </option>
                ))}
              </select>
            </label>
          )}
          {video && (
            <dl className="kv">
              <div>
                <dt>Length</dt>
                <dd>{fmtDuration(video.duration_s)}</dd>
              </div>
              <div>
                <dt>Frame size</dt>
                <dd>
                  {video.width} by {video.height}
                </dd>
              </div>
            </dl>
          )}
          {video && cfg && (
            <>
              <label className="f" style={{ marginTop: 12 }}>
                <span className="sub">Settings file</span>
                <select value={choice} onChange={(e) => void openConfig(e.target.value)}>
                  {video.configs.map((c) => (
                    <option key={c} value={c}>
                      configs/{c}.yaml
                    </option>
                  ))}
                  <option value={NEW}>New settings file</option>
                </select>
              </label>
              {isNew && (
                <label className="f" style={{ marginTop: 8 }}>
                  <span className="sub">New file name</span>
                  <input value={configName} maxLength={60} onChange={(e) => setConfigName(e.target.value.replace(/[^A-Za-z0-9_-]/g, '_'))} />
                </label>
              )}
              {isNew && locked && (
                <label className="f" style={{ marginTop: 8 }}>
                  <span className="sub">Copy settings from this dev config</span>
                  <select value={cfg.base ?? ''} onChange={(e) => void chooseBase(e.target.value)}>
                    <option value="" disabled>
                      Choose one
                    </option>
                    {devBases.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </>
          )}
        </section>

        {cfg && !line && (
          <section className="card">
            <h2>Counting line (optional)</h2>
            <div className="sub">Not needed for the people count.</div>
            <button className="btn l w" style={{ marginTop: 10 }} onClick={addLine}>
              Add a counting line
            </button>
          </section>
        )}

        {cfg && line && (
          <section className="card">
            <div className="row">
              <h2>Counting line {line.id} (optional)</h2>
            </div>
            <div className="sub">Drag the handles on the frame, or the line itself</div>
            {cfg.lines.length > 1 && (
              <div className="chips">
                {cfg.lines.map((l) => (
                  <button key={l.id} className={`chip ${l.id === line.id ? 'on' : ''}`} onClick={() => setSelectedLine(l.id)}>
                    {l.id}
                  </button>
                ))}
              </div>
            )}
            <dl className="kv">
              <div>
                <dt>Start point</dt>
                <dd>{line.p1.join(', ')}</dd>
              </div>
              <div>
                <dt>End point</dt>
                <dd>{line.p2.join(', ')}</dd>
              </div>
            </dl>
            <div className="grid2" style={{ marginTop: 12 }}>
              <label className="f">
                <span className="sub">Orange arrow name</span>
                <input value={line.positive_label} maxLength={40} onChange={(e) => editLine({ positive_label: e.target.value.replace(/[^A-Za-z0-9_-]/g, '_') })} />
              </label>
              <label className="f">
                <span className="sub">Lavender arrow name</span>
                <input value={line.negative_label} maxLength={40} onChange={(e) => editLine({ negative_label: e.target.value.replace(/[^A-Za-z0-9_-]/g, '_') })} />
              </label>
            </div>
            <div className="grid2" style={{ marginTop: 10 }}>
              <button className="btn l" onClick={flip}>
                Swap direction
              </button>
              <button className="btn l" onClick={removeLine}>
                Remove line
              </button>
            </div>
            {cfg.lines.length < 8 && (
              <button className="btn l w" style={{ marginTop: 8 }} onClick={addLine}>
                Add a line
              </button>
            )}
          </section>
        )}

        {cfg && (
          <section className="card">
            <h2>Occupancy zones (optional)</h2>
            <div className="sub">
              {drawing
                ? `Click each corner on the frame. ${drawing.length} so far; at least 3 needed.`
                : cfg.zones.length
                  ? 'Drag a corner to reshape the selected zone'
                  : 'Optional. A zone counts the people inside it in each frame.'}
            </div>
            {!drawing && cfg.zones.length > 0 && (
              <div className="chips">
                {cfg.zones.map((z) => (
                  <button key={z.id} className={`chip ${z.id === selectedZone ? 'on' : ''}`} onClick={() => setSelectedZone(z.id)}>
                    {z.id}
                  </button>
                ))}
              </div>
            )}
            <div className="grid2" style={{ marginTop: 10 }}>
              {drawing ? (
                <>
                  <button className="btn p" disabled={drawing.length < 3} onClick={finishZone}>
                    Finish zone
                  </button>
                  <button className="btn l" onClick={() => setDrawing(null)}>
                    Cancel
                  </button>
                </>
              ) : (
                <>
                  <button className="btn l" disabled={!zone} onClick={startZone}>
                    Redraw zone
                  </button>
                  <button
                    className="btn l"
                    onClick={() => {
                      setSelectedZone(null);
                      startZone();
                    }}
                  >
                    Add a zone
                  </button>
                </>
              )}
            </div>
            {zone && !drawing && (
              <button className="btn l w" style={{ marginTop: 8 }} onClick={removeZone}>
                Remove zone {zone.id}
              </button>
            )}
          </section>
        )}

        {job && (
          <section className="card">
            <div className="row">
              <h2>Run progress</h2>
              <b style={{ color: 'var(--ink)' }}>{job.status === 'queued' ? 'Waiting' : `${Math.round((job.progress ?? 0) * 100)}%`}</b>
            </div>
            <div className="bar">
              <i style={{ width: `${(job.progress ?? 0) * 100}%` }} />
            </div>
            <div className="sub" style={{ marginTop: 7 }}>
              {job.status === 'failed' ? job.error : job.status === 'cancelled' ? 'Cancelled. Its unfinished results were removed.' : job.frames_total ? `Frame ${job.frames_done} of ${job.frames_total}` : 'Loading the detector'}
            </div>
            {active && (
              <button className="btn l w" style={{ marginTop: 10 }} onClick={() => api.cancelJob(job.id).then(refresh)}>
                Cancel run
              </button>
            )}
          </section>
        )}
      </aside>

      <main className="hero">
        {video && cfg && video.width && video.height ? (
          <LineZoneEditor
            imageUrl={api.frameUrl(video.name)}
            width={video.width}
            height={video.height}
            lines={cfg.lines}
            zones={cfg.zones}
            selectedLine={selectedLine}
            selectedZone={selectedZone}
            drawing={drawing}
            onSelectLine={setSelectedLine}
            onSelectZone={setSelectedZone}
            onLines={(lines) => edit({ lines })}
            onZones={(zones) => edit({ zones })}
            onAddCorner={(p) => setDrawing((d) => [...(d ?? []), p])}
          />
        ) : (
          <div className="empty beside">
            <div>
              <h3>{blocked ? 'No recordings yet' : 'Loading'}</h3>
              {blocked && (
                <Link className="btn o" to="/videos">
                  Go to Videos
                </Link>
              )}
            </div>
          </div>
        )}
        {video && cfg && (
          <div className="topbar beside">
            <span className="pill">{video.name}</span>
          </div>
        )}
        {cfg && !drawing && cfg.lines.length > 0 && <div className="hint">Keep lines clear of poles and other fixed objects, and put them where people walk across.</div>}

        <section className="glass dark p-set">
          <h3>Settings</h3>
          {cfg ? (
            <>
              <div className="f">
                <span className="sub">Tracker</span>
                <div className="seg">
                  {(health?.trackers ?? ['bytetrack']).map((t) => (
                    <button key={t} className={cfg.tracker.name === t ? 'on' : ''} disabled={locked} onClick={() => edit({ tracker: { ...cfg.tracker, name: t } })}>
                      {t === 'bytetrack' ? 'ByteTrack' : fmtName(t)}
                    </button>
                  ))}
                </div>
              </div>
              <div className="f">
                <span className="sub">Device</span>
                <div className="seg">
                  <button className={device === 'auto' ? 'on' : ''} onClick={() => setDevice('auto')}>
                    Automatic
                  </button>
                  {health?.gpu && (
                    <button className={device === '0' ? 'on' : ''} onClick={() => setDevice('0')}>
                      GPU
                    </button>
                  )}
                  <button className={device === 'cpu' ? 'on' : ''} onClick={() => setDevice('cpu')}>
                    CPU
                  </button>
                </div>
              </div>
              <div className="grid2">
                <label className="f">
                  <span className="sub">Min. confidence</span>
                  <input type="number" step="0.05" min="0.01" max="0.95" disabled={locked} value={cfg.conf} onChange={(e) => edit({ conf: num(e.target.value, cfg.conf) })} />
                </label>
                <label className="f">
                  <span className="sub">Min. time seen (s)</span>
                  <input type="number" step="0.5" min="0" disabled={locked} value={cfg.people.min_seconds} onChange={(e) => edit({ people: { ...cfg.people, min_seconds: num(e.target.value, cfg.people.min_seconds) } })} />
                </label>
                {line && (
                  <>
                    <label className="f">
                      <span className="sub">Line band (px)</span>
                      <input type="number" min="0" max="200" disabled={locked} value={line.band_px} onChange={(e) => editLine({ band_px: num(e.target.value, line.band_px) })} />
                    </label>
                    <label className="f">
                      <span className="sub">Min. track frames</span>
                      <input type="number" min="1" disabled={locked} value={line.min_track_hits} onChange={(e) => editLine({ min_track_hits: num(e.target.value, line.min_track_hits) })} />
                    </label>
                    <label className="f">
                      <span className="sub">Cooldown (frames)</span>
                      <input type="number" min="0" disabled={locked} value={line.cooldown_frames} onChange={(e) => editLine({ cooldown_frames: num(e.target.value, line.cooldown_frames) })} />
                    </label>
                  </>
                )}
              </div>
              <label className="switch">
                <input type="checkbox" disabled={locked} checked={cfg.people.exclude_riders} onChange={(e) => edit({ people: { ...cfg.people, exclude_riders: e.target.checked } })} />
                Leave out motorcycle riders and cyclists
              </label>
              <details>
                <summary>More tracker settings</summary>
                <div className="grid2" style={{ marginTop: 8 }}>
                  <label className="f">
                    <span className="sub">Lost track buffer (frames)</span>
                    <input type="number" min="0" disabled={locked} value={cfg.tracker.lost_track_buffer} onChange={(e) => edit({ tracker: { ...cfg.tracker, lost_track_buffer: num(e.target.value, cfg.tracker.lost_track_buffer) } })} />
                  </label>
                  <label className="f">
                    <span className="sub">Matching threshold</span>
                    <input type="number" step="0.05" min="0.01" max="0.99" disabled={locked} value={cfg.tracker.minimum_matching_threshold} onChange={(e) => edit({ tracker: { ...cfg.tracker, minimum_matching_threshold: num(e.target.value, cfg.tracker.minimum_matching_threshold) } })} />
                  </label>
                  <label className="f">
                    <span className="sub">Activation threshold</span>
                    <input type="number" step="0.05" min="0.01" max="0.99" disabled={locked} value={cfg.tracker.track_activation_threshold} onChange={(e) => edit({ tracker: { ...cfg.tracker, track_activation_threshold: num(e.target.value, cfg.tracker.track_activation_threshold) } })} />
                  </label>
                  {line && (
                    <label className="f">
                      <span className="sub">Line end margin (px)</span>
                      <input type="number" min="0" disabled={locked} value={line.segment_margin_px} onChange={(e) => editLine({ segment_margin_px: num(e.target.value, line.segment_margin_px) })} />
                    </label>
                  )}
                </div>
              </details>
              <div className="sub">
                {locked
                  ? 'Test recording: these settings are locked. Tune them on a dev recording, then copy them here.'
                  : 'Dev recording, so you can tune these. Test recordings lock them.'}
              </div>
              <label className="switch">
                <input type="checkbox" checked={saveVideo} onChange={(e) => setSaveVideo(e.target.checked)} />
                Save a video of the result
              </label>
              <div className="sub">Saving the video slows the run. Turn it off when measuring speed.</div>
              <span className="spacer" />
              {health && !health.model_present && (
                <div className="notice error">The detector model is missing. Run: python scripts/get_demo_assets.py</div>
              )}
              {error && <div className="notice error">{error}</div>}
              <button className="btn o w" disabled={active || starting || !configName || !!drawing || (isNew && locked && !cfg.base)} onClick={() => void start()}>
                {active ? 'Running' : starting ? 'Starting' : 'Start run'}
              </button>
            </>
          ) : (
            <div className="sub">Choose a recording to see its settings.</div>
          )}
        </section>
      </main>
    </div>
  );
}
