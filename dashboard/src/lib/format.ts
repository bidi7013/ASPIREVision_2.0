export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds == null) return 'Unknown';
  const whole = Math.round(seconds); // rounded first, so 119.9 s reads 2 min and not "1 min 60 s"
  if (whole < 60) return `${seconds.toFixed(1)} s`;
  const m = Math.floor(whole / 60);
  return whole % 60 ? `${m} min ${whole % 60} s` : `${m} min`;
}

export function fmtDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function fmtSigned(n: number): string {
  return n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : '0';
}

export function fmtRate(v: number | null | undefined): string {
  return v == null ? 'n/a' : `${(v * 100).toFixed(0)}%`;
}

export function fmtBytes(n: number): string {
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

export function fmtDevice(device: string | null | undefined): string {
  if (!device) return 'Not recorded';
  return device.startsWith('cuda') ? 'GPU' : device === 'cpu' ? 'CPU' : device;
}

/** "left_to_right" reads as "Left to right"; the raw name stays in the CSV. */
export function fmtName(name: string): string {
  const text = name.replace(/[_-]+/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function runHash(runId: string): string {
  return runId.split('_').pop() ?? runId;
}
