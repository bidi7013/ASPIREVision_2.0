import { useEffect, useMemo } from 'react';
import { Link, useNavigate } from 'react-router';
import { api } from '../api';
import { useAsync } from '../lib/useAsync';
import { useJobs } from '../lib/jobs';
import { fmtDate, fmtDevice, fmtSigned, runHash } from '../lib/format';

function ActiveJobs() {
  const { jobs, refresh } = useJobs();
  const active = jobs.filter((j) => j.status === 'running' || j.status === 'queued');
  return (
    <>
      {active.map((j) => (
        <section className="card" key={j.id}>
          <div className="row">
            <h2>{j.status === 'running' ? 'Processing' : 'Waiting to start'}</h2>
            <b style={{ color: 'var(--ink)' }}>{Math.round((j.progress ?? 0) * 100)}%</b>
          </div>
          <div className="sub">
            {j.label}
            {j.frames_total ? `, frame ${j.frames_done} of ${j.frames_total}` : ''}
          </div>
          <div className="bar">
            <i style={{ width: `${(j.progress ?? 0) * 100}%` }} />
          </div>
          <button className="btn l w" style={{ marginTop: 10 }} onClick={() => api.cancelJob(j.id).then(refresh)}>
            Cancel run
          </button>
        </section>
      ))}
    </>
  );
}

export function RunsPage() {
  const { runsVersion } = useJobs();
  const runs = useAsync(() => api.runs(), `runs-${runsVersion}`);
  const navigate = useNavigate();
  const rows = runs.data ?? [];
  const latest = rows[0];

  const videos = useMemo(() => new Set(rows.map((r) => r.video)).size, [rows]);
  const evaluated = rows.filter((r) => r.evaluation).length;

  useEffect(() => {
    document.title = 'Runs | ASPIRE-Vision';
  }, []);

  return (
    <div className="main">
      <div className="rail" />
      <aside className="side">
        <section className="card">
          <h2>Runs</h2>
          <div className="sub">Each run keeps its settings, results and video.</div>
          <dl className="kv">
            <div>
              <dt>Runs saved</dt>
              <dd>{rows.length}</dd>
            </div>
            <div>
              <dt>Recordings used</dt>
              <dd>{videos}</dd>
            </div>
            <div>
              <dt>Checked against a hand count</dt>
              <dd>{evaluated}</dd>
            </div>
          </dl>
          <Link className="btn p w" style={{ marginTop: 12 }} to="/new">
            Start a new run
          </Link>
        </section>
        <ActiveJobs />
      </aside>
      <main className="hero">
        {latest && <img className="still" alt="" src={api.frameUrl(latest.video)} />}
        <div className="topbar">
          <span className="pill">All runs</span>
        </div>
        {runs.error ? (
          <div className="empty">
            <div>
              <h3>Runs could not be loaded</h3>
              {runs.error.message}
            </div>
          </div>
        ) : !rows.length && !runs.loading ? (
          <div className="empty">
            <div>
              <h3>No runs yet</h3>
              <p>Choose a recording, place the counting line, and start your first run.</p>
              <Link className="btn o" to="/new">
                Start a new run
              </Link>
            </div>
          </div>
        ) : (
          <section className="glass p-full">
            <div className="row">
              <h3>Results</h3>
              <span className="sub">Click a run to open it</span>
            </div>
            <div className="tw">
              <table>
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Started</th>
                    <th>Recording</th>
                    <th>People</th>
                    <th>Device</th>
                    <th>Speed</th>
                    <th>Accuracy</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr
                      key={r.run_id}
                      className="click"
                      tabIndex={0}
                      onClick={() => navigate(`/runs/${r.run_id}`)}
                      onKeyDown={(e) => e.key === 'Enter' && navigate(`/runs/${r.run_id}`)}
                    >
                      <td>{runHash(r.run_id)}</td>
                      <td>{fmtDate(r.created_utc)}</td>
                      <td>{r.video}</td>
                      <td>{r.people_count ?? 'Not calculated'}</td>
                      <td>{fmtDevice(r.device)}</td>
                      <td>{r.fps ? `${r.fps.toFixed(1)} fps` : 'n/a'}</td>
                      <td>{r.evaluation ? `Error ${fmtSigned(r.evaluation.count_error)}${r.evaluation.abs_pct_error != null ? ` (${r.evaluation.abs_pct_error}%)` : ''}` : 'Not evaluated'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
