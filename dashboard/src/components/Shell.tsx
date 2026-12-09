import type { ReactNode } from 'react';
import { Link, NavLink, useLocation } from 'react-router';
import { useJobs } from '../lib/jobs';

function RunningNote() {
  const { jobs, online, health } = useJobs();
  const running = jobs.find((j) => j.status === 'running');
  if (online === false) {
    return (
      <div className="status">
        <span className="dot off" /> Server not reachable. Start it with: python scripts/serve.py
      </div>
    );
  }
  return (
    <div className="status">
      <span className="dot" />
      {running
        ? `Processing ${running.label}: ${Math.round((running.progress ?? 0) * 100)}%`
        : health?.gpu
          ? `Running on this laptop only, GPU ready`
          : 'Running on this laptop only'}
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return (
    <div className="app">
      <header className="top">
        <Link className="brand" to="/">
          <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
            <rect width="26" height="26" rx="8" fill="#2C035B" />
            <path d="M13 5v16" stroke="#E88214" strokeWidth="2.6" strokeLinecap="round" />
            <circle cx="7.5" cy="13" r="2.6" fill="#fff" />
            <path d="M11 13h7m-2.6-2.8L18.2 13l-2.8 2.8" stroke="#fff" strokeWidth="1.7" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          ASPIRE-Vision
        </Link>
        <nav className="tabs" aria-label="Main">
          <NavLink to="/" className={pathname === '/' || pathname.startsWith('/runs') ? 'active' : ''} end>
            Runs
          </NavLink>
          <NavLink to="/new">New run</NavLink>
          <NavLink to="/videos">Videos</NavLink>
        </nav>
        <RunningNote />
      </header>
      {children}
    </div>
  );
}
