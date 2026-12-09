import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router';
import { api } from '../api';
import { useToast } from './toasts';
import type { Health, Job } from '../types';

interface JobsState {
  jobs: Job[];
  health: Health | null;
  online: boolean | null; // null while the first check is in flight
  /** increments whenever a job finishes, so run lists can refetch */
  runsVersion: number;
  refresh: () => void;
}

const JobsContext = createContext<JobsState | null>(null);
const isActive = (j: Job) => j.status === 'queued' || j.status === 'running';

export function JobsProvider({ children }: { children: ReactNode }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [online, setOnline] = useState<boolean | null>(null);
  const [runsVersion, setRunsVersion] = useState(0);
  const [tick, setTick] = useState(0);
  const seen = useRef<Set<string> | null>(null); // jobs already finished; null until the first poll
  const toast = useToast();
  const navigate = useNavigate();

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const poll = async () => {
      let active = false;
      try {
        const [h, list] = await Promise.all([api.health(), api.jobs()]);
        if (!alive) return;
        setHealth(h);
        setOnline(true);
        setJobs(list);
        active = list.some(isActive);
        const done = list.filter((j) => !isActive(j));
        if (seen.current === null) {
          seen.current = new Set(done.map((j) => j.id)); // no alerts for jobs from before this page opened
        } else {
          for (const j of done) {
            if (seen.current.has(j.id)) continue;
            seen.current.add(j.id);
            setRunsVersion((v) => v + 1);
            if (j.status === 'succeeded' && j.run_id) {
              const runId = j.run_id;
              toast({ title: 'Run finished', message: `${j.label}. Click to open the results.`, onClick: () => navigate(`/runs/${runId}`) });
            } else if (j.status === 'failed') {
              toast({ title: 'Run failed', message: j.error ?? 'See the server window for details.', tone: 'error', ms: 15000 });
            } else if (j.status === 'cancelled') {
              toast({ title: 'Run cancelled', message: 'Its unfinished results were removed.' });
            }
          }
        }
      } catch {
        if (!alive) return;
        setOnline(false);
      }
      timer = window.setTimeout(poll, active ? 700 : 5000);
    };
    poll();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [tick, toast, navigate]);

  return <JobsContext.Provider value={{ jobs, health, online, runsVersion, refresh }}>{children}</JobsContext.Provider>;
}

export function useJobs(): JobsState {
  const ctx = useContext(JobsContext);
  if (!ctx) throw new Error('useJobs must be used inside JobsProvider');
  return ctx;
}
