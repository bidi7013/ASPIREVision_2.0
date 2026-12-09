import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { api } from '../api';
import { useAsync } from '../lib/useAsync';
import { fmtBytes, fmtDuration } from '../lib/format';
import type { VideoEntry } from '../types';

const BLANK = {
  location_code: '',
  split: 'dev',
  permission_ref: '',
  date: '',
  start_time: '',
  camera: '',
  lighting: '',
  weather: '',
  occlusion_level: '',
  crowd_level: '',
  notes: '',
};

/** Parses "90", "90.5", "1:30" or "1:30.5" as seconds; blank gives null. */
function parseTime(text: string): number | null | undefined {
  const t = text.trim();
  if (!t) return null;
  const m = /^(?:(\d+):)?(\d+(?:\.\d+)?)$/.exec(t);
  if (!m) return undefined;
  return (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]);
}

const clock = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;

/** Trim controls for a picked file: a local preview (nothing is sent until Upload) and start and end times. */
function TrimPicker({ file, trim, setTrim }: { file: File; trim: { on: boolean; start: string; end: string }; setTrim: (t: { on: boolean; start: string; end: string }) => void }) {
  const url = useMemo(() => URL.createObjectURL(file), [file]);
  const player = useRef<HTMLVideoElement>(null);
  const [length, setLength] = useState<number>();
  const [unplayable, setUnplayable] = useState(false);
  useEffect(() => () => URL.revokeObjectURL(url), [url]);

  const start = parseTime(trim.start);
  const end = parseTime(trim.end);
  const here = (key: 'start' | 'end') => {
    const t = player.current?.currentTime;
    if (t !== undefined) setTrim({ ...trim, on: true, [key]: clock(t) });
  };
  const kept = start !== undefined && end !== undefined ? (end ?? length ?? NaN) - (start ?? 0) : NaN;

  return (
    <div className="f">
      <label className="row" style={{ justifyContent: 'flex-start', gap: 8, alignItems: 'center' }}>
        <input type="checkbox" checked={trim.on} onChange={(e) => setTrim({ ...trim, on: e.target.checked })} />
        <span>Trim the video before saving</span>
      </label>
      {trim.on && (
        <>
          {unplayable ? (
            <div className="sub">This browser can't preview this file (common for HEVC CCTV clips). Type the times instead; the trim still works.</div>
          ) : (
            <video
              ref={player}
              src={url}
              controls
              muted
              preload="metadata"
              style={{ width: '100%', maxHeight: 220, borderRadius: 10, background: '#000' }}
              onLoadedMetadata={(e) => setLength(e.currentTarget.duration)}
              onError={() => setUnplayable(true)}
            />
          )}
          <div className="grid2">
            <label className="f">
              <span className="sub">Start (m:ss or seconds; blank = beginning)</span>
              <input placeholder="0:00" value={trim.start} onChange={(e) => setTrim({ ...trim, start: e.target.value })} />
              {!unplayable && (
                <button type="button" className="btn g" onClick={() => here('start')}>
                  Start here
                </button>
              )}
            </label>
            <label className="f">
              <span className="sub">End (blank = end of video)</span>
              <input placeholder={length ? clock(length) : 'end'} value={trim.end} onChange={(e) => setTrim({ ...trim, end: e.target.value })} />
              {!unplayable && (
                <button type="button" className="btn g" onClick={() => here('end')}>
                  End here
                </button>
              )}
            </label>
          </div>
          <div className="sub">
            {start === undefined || end === undefined
              ? 'Write times as 1:30 or 90.'
              : Number.isFinite(kept)
                ? `Keeps ${clock(Math.max(0, kept))} of ${length ? clock(length) : 'the video'}. Only the trimmed clip is saved; the full file is not kept.`
                : 'Only the trimmed clip is saved; the full file is not kept.'}
          </div>
        </>
      )}
    </div>
  );
}

/** The recording-log form, for a new upload or for a video already in data/raw. */
function RecordingForm({ video, onSaved, onCancel }: { video: VideoEntry | null; onSaved: (v: VideoEntry) => void; onCancel?: () => void }) {
  const [form, setForm] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const file = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<File>();
  const [trim, setTrim] = useState({ on: false, start: '', end: '' });

  const set = (key: keyof typeof BLANK) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      if (video) {
        onSaved(await api.registerVideo(video.name, form));
      } else {
        const picked = file.current?.files?.[0];
        if (!picked) throw new Error('Choose a video file first');
        const data = new FormData();
        data.append('file', picked);
        Object.entries(form).forEach(([k, v]) => data.append(k, v));
        if (trim.on) {
          const start = parseTime(trim.start);
          const end = parseTime(trim.end);
          if (start === undefined || end === undefined) throw new Error('Write the trim times as 1:30 or 90');
          if (start === null && end === null) throw new Error('Enter a start or an end time to trim, or untick Trim');
          if (start !== null && end !== null && end - start < 1) throw new Error('The trimmed clip must be at least 1 second long');
          data.append('trim_start_s', String(start ?? 0));
          if (end !== null) data.append('trim_end_s', String(end));
        }
        onSaved(await api.uploadVideo(data));
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="glass dark p-form" onSubmit={(e) => void submit(e)}>
      <div>
        <h3>{video ? `Add ${video.name} to the recording log` : 'Upload a video'}</h3>
        <div className="sub">Files stay in data/raw on this laptop. A recording stays in one set and can't move later.</div>
      </div>
      {!video && (
        <label className="f">
          <span className="sub">Video file (up to 2 GB)</span>
          <input ref={file} type="file" required accept=".mp4,.avi,.mov,.mkv,.webm,video/*" onChange={(e) => setPicked(e.target.files?.[0])} />
        </label>
      )}
      {!video && picked && <TrimPicker file={picked} trim={trim} setTrim={setTrim} />}
      <div className="grid2">
        <label className="f">
          <span className="sub">Location code (required)</span>
          <input required maxLength={41} pattern="[A-Za-z0-9][A-Za-z0-9_\-]*" title="Letters, numbers, - and _ only" placeholder="USM-GATE" value={form.location_code} onChange={set('location_code')} />
        </label>
        <div className="f">
          <span className="sub">Set (required)</span>
          <div className="seg">
            {['dev', 'test'].map((s) => (
              <button type="button" key={s} className={form.split === s ? 'on' : ''} onClick={() => setForm({ ...form, split: s })}>
                {s === 'dev' ? 'Dev' : 'Test'}
              </button>
            ))}
          </div>
        </div>
      </div>
      <label className="f">
        <span className="sub">Permission reference (required)</span>
        <input required maxLength={300} placeholder="USM approval reference, or the dataset's licence" value={form.permission_ref} onChange={set('permission_ref')} />
      </label>
      <div className="grid3">
        <label className="f">
          <span className="sub">Date</span>
          <input type="date" value={form.date} onChange={set('date')} />
        </label>
        <label className="f">
          <span className="sub">Start time</span>
          <input type="time" value={form.start_time} onChange={set('start_time')} />
        </label>
        <label className="f">
          <span className="sub">Camera</span>
          <input maxLength={100} value={form.camera} onChange={set('camera')} />
        </label>
        <label className="f">
          <span className="sub">Lighting</span>
          <input maxLength={100} value={form.lighting} onChange={set('lighting')} />
        </label>
        <label className="f">
          <span className="sub">Weather</span>
          <input maxLength={100} value={form.weather} onChange={set('weather')} />
        </label>
        <label className="f">
          <span className="sub">Crowd level</span>
          <input maxLength={100} value={form.crowd_level} onChange={set('crowd_level')} />
        </label>
        <label className="f">
          <span className="sub">Occlusion</span>
          <input maxLength={100} value={form.occlusion_level} onChange={set('occlusion_level')} />
        </label>
      </div>
      <label className="f">
        <span className="sub">Notes</span>
        <input maxLength={500} value={form.notes} onChange={set('notes')} />
      </label>
      {error && <div className="notice error">{error}</div>}
      <div className="grid2">
        <button className="btn o" disabled={busy}>
          {busy ? (video ? 'Saving' : trim.on ? 'Uploading and trimming' : 'Uploading') : video ? 'Add to the log' : 'Upload video'}
        </button>
        {onCancel && (
          <button type="button" className="btn g" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

export function VideosPage() {
  const [params, setParams] = useSearchParams();
  const videos = useAsync(() => api.videos(), 'videos');
  const [uploading, setUploading] = useState(false);
  const list = useMemo(() => videos.data ?? [], [videos.data]);
  const name = params.get('v');
  const selected = list.find((v) => v.name === name) ?? list[0] ?? null;

  useEffect(() => {
    document.title = 'Videos | ASPIRE-Vision';
  }, []);

  const saved = (v: VideoEntry) => {
    setUploading(false);
    videos.reload();
    setParams({ v: v.name }, { replace: true });
  };

  const log = selected?.log;
  const facts: [string, string | undefined][] = log
    ? [
        ['Location', log.location_code],
        ['Set', log.split],
        ['Camera', log.camera],
        ['Date', log.date],
        ['Start time', log.start_time],
        ['Lighting', log.lighting],
        ['Weather', log.weather],
        ['Crowd level', log.crowd_level],
        ['Occlusion', log.occlusion_level],
      ]
    : [];

  return (
    <div className="main">
      <div className="rail" />
      <aside className="side">
        <section className="card">
          <h2>Recordings</h2>
          <div className="sub">One recording, one set. It can't move between dev and test later.</div>
          <button className="btn p w" style={{ marginTop: 12 }} onClick={() => setUploading(true)}>
            Upload video
          </button>
        </section>
        {videos.error && (
          <section className="card">
            <div className="notice error" style={{ marginTop: 0 }}>
              {videos.error.message}
            </div>
          </section>
        )}
        {list.map((v) => (
          <button
            key={v.name}
            className={`card ${!uploading && v.name === selected?.name ? 'picked' : ''}`}
            onClick={() => {
              setUploading(false);
              setParams({ v: v.name }, { replace: true });
            }}
          >
            <div className="row">
              <h2 style={{ overflowWrap: 'anywhere' }}>{v.name}</h2>
              {v.log ? <span className={`tag ${v.log.split === 'test' ? 'test' : ''}`}>{v.log.split}</span> : <span className="tag test">Not logged</span>}
            </div>
            <div className="sub">
              {v.error ?? `${fmtDuration(v.duration_s)}, ${v.width} by ${v.height}, ${fmtBytes(v.size_bytes)}`}
            </div>
          </button>
        ))}
      </aside>
      <main className="hero">
        {selected && !selected.error && <img className="still" alt={`First frame of ${selected.name}`} src={api.frameUrl(selected.name)} />}
        {selected && (
          <div className="topbar">
            <span className="pill">{uploading ? 'New recording' : selected.name}</span>
          </div>
        )}
        {uploading || !list.length ? (
          videos.loading && !list.length ? null : <RecordingForm key="upload" video={null} onSaved={saved} onCancel={list.length ? () => setUploading(false) : undefined} />
        ) : selected && !selected.log ? (
          <RecordingForm key={selected.name} video={selected} onSaved={saved} />
        ) : (
          selected &&
          log && (
            <section className="glass p-form">
              <h3>Recording log</h3>
              <dl className="kv" style={{ gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', marginTop: 0 }}>
                {facts.map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v || 'Not recorded'}</dd>
                  </div>
                ))}
              </dl>
              <div className="sub">Permission: {log.permission_ref}</div>
              {log.notes && <div className="sub">Notes: {log.notes}</div>}
              <div className="row" style={{ alignItems: 'center' }}>
                <span className="sub">{selected.configs.length ? `Settings: ${selected.configs.join(', ')}` : 'No settings file yet'}</span>
                <Link className="btn o" to={`/new?video=${encodeURIComponent(selected.name)}`}>
                  Use in a new run
                </Link>
              </div>
            </section>
          )
        )}
      </main>
    </div>
  );
}
