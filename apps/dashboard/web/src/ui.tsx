import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from './api';

// ------------------------------------------------------------------ minimal router (History API)
const listeners = new Set<() => void>();
export function navigate(to: string) {
  history.pushState(null, '', to);
  listeners.forEach((l) => l());
  window.scrollTo(0, 0);
}
window.addEventListener('popstate', () => listeners.forEach((l) => l()));

export function usePath() {
  const [p, setP] = useState(location.pathname + location.search);
  useEffect(() => {
    const l = () => setP(location.pathname + location.search);
    listeners.add(l);
    return () => void listeners.delete(l);
  }, []);
  return p;
}

export function Link({ to, children, className, title }: { to: string; children: ReactNode; className?: string; title?: string }) {
  return (
    <a
      href={to}
      className={className}
      title={title}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.button !== 0) return;
        e.preventDefault();
        navigate(to);
      }}
    >
      {children}
    </a>
  );
}

// ------------------------------------------------------------------ live updates (SSE)
const activity = new Set<() => void>();
let source: EventSource | null = null;
function ensureSource() {
  if (source) return;
  source = new EventSource('/api/events');
  source.onmessage = () => activity.forEach((l) => l());
  source.addEventListener('error', () => undefined);
}

/** Loads JSON from the API and reloads when the server reports relevant activity. */
export function useLoad<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const reload = useCallback(() => {
    if (!path) return;
    api<T>(path)
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => setError(String(e.message)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => {
    reload();
    ensureSource();
    const l = () => {
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(reload, 400);
    };
    activity.add(l);
    return () => void activity.delete(l);
  }, [reload]);
  return { data, error, reload, setData };
}

// ------------------------------------------------------------------ toasts
type ToastMsg = { id: number; text: string; kind: 'ok' | 'error' };
const toastListeners = new Set<(t: ToastMsg[]) => void>();
let toasts: ToastMsg[] = [];
export function toast(text: string, kind: 'ok' | 'error' = 'ok') {
  const t = { id: Date.now() + Math.random(), text, kind };
  toasts = [...toasts, t];
  toastListeners.forEach((l) => l(toasts));
  setTimeout(() => {
    toasts = toasts.filter((x) => x.id !== t.id);
    toastListeners.forEach((l) => l(toasts));
  }, 4500);
}
export function Toasts() {
  const [list, setList] = useState<ToastMsg[]>([]);
  useEffect(() => {
    toastListeners.add(setList);
    return () => void toastListeners.delete(setList);
  }, []);
  return (
    <div className="toasts" role="status" aria-live="polite">
      {list.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>
          {t.text}
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ building blocks
const TONES: Record<string, string> = {
  passed: 'green', Verified: 'green', GO: 'green', caught: 'green', pass: 'green',
  failed: 'red', error: 'red', Reopened: 'red', S1: 'red', 'NO-GO': 'red', missed: 'red', fail: 'red',
  flaky: 'amber', 'In Progress': 'amber', S2: 'orange', partial: 'orange', uncovered: 'orange', 'GO WITH KNOWN RISKS': 'amber',
  running: 'blue', New: 'blue', Open: 'indigo', queued: 'gray', Fixed: 'teal', S3: 'yellow',
  skipped: 'gray', 'not-run': 'gray', Closed: 'gray', Rejected: 'gray', Duplicate: 'gray', cancelled: 'gray', S4: 'gray', untested: 'gray',
  blocked: 'purple', draft: 'purple', ai: 'purple',
  'product-bug': 'red', 'test-issue': 'amber', environment: 'gray',
  online: 'green', connected: 'green', offline: 'red', rules: 'gray', off: 'gray',
};
export function Badge({ value, title }: { value: string | null | undefined; title?: string }) {
  if (!value) return null;
  return (
    <span className={`badge ${TONES[value] ?? 'gray'}`} title={title}>
      {value}
    </span>
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className ?? ''}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: string }) {
  return (
    <div className={`stat ${tone ?? ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function Btn({
  onClick,
  children,
  kind = 'primary',
  disabled,
  title,
  small,
}: {
  onClick: () => unknown | Promise<unknown>;
  children: ReactNode;
  kind?: 'primary' | 'secondary' | 'danger' | 'ghost';
  disabled?: boolean;
  title?: string;
  small?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      title={title}
      className={`btn ${kind} ${small ? 'small' : ''}`}
      disabled={disabled || busy}
      onClick={async () => {
        setBusy(true);
        try {
          await onClick();
        } catch (e) {
          toast((e as Error).message, 'error');
        } finally {
          setBusy(false);
        }
      }}
    >
      {busy && <span className="spinner" aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <header className="card-head">
          <h2>{title}</h2>
          <button type="button" className="btn ghost small" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </header>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Loading({ error }: { error?: string | null }) {
  return error ? <div className="alert error">{error}</div> : <div className="loading">Loading…</div>;
}

export const fmtDate = (iso?: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—');
export const fmtDur = (ms?: number | null) => (!ms ? '—' : ms < 1000 ? `${ms} ms` : ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`);
export const fileUrl = (p: string) => `/files/${p.split('/').map(encodeURIComponent).join('/')}`;

// ------------------------------------------------------------------ charts (plain SVG)
export function TrendChart({ points }: { points: { id: number; passRate: number; failed: number; flaky: number }[] }) {
  if (!points.length) return <Empty>No finished runs yet.</Empty>;
  const w = 640;
  const h = 180;
  const pad = 28;
  const step = (w - pad * 2) / Math.max(points.length - 1, 1);
  const y = (v: number) => h - pad - (v / 100) * (h - pad * 2);
  const maxFail = Math.max(1, ...points.map((p) => p.failed + p.flaky));
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${pad + i * step},${y(p.passRate)}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart" role="img" aria-label="Pass rate per run">
      {[0, 50, 100].map((g) => (
        <g key={g}>
          <line x1={pad} x2={w - pad} y1={y(g)} y2={y(g)} className="grid" />
          <text x={4} y={y(g) + 4} className="axis">
            {g}%
          </text>
        </g>
      ))}
      {points.map((p, i) => {
        const bh = ((p.failed + p.flaky) / maxFail) * (h - pad * 2) * 0.5;
        return (
          <g key={p.id}>
            <rect x={pad + i * step - 6} y={h - pad - bh} width={12} height={bh} className="bar-fail">
              <title>{`Run #${p.id}: ${p.failed} failed, ${p.flaky} flaky`}</title>
            </rect>
            <text x={pad + i * step} y={h - 8} className="axis" textAnchor="middle">
              #{p.id}
            </text>
          </g>
        );
      })}
      <path d={line} className="line" />
      <text x={w - pad} y={12} className="axis" textAnchor="end">
        line: pass rate · bars: failed + flaky
      </text>
      {points.map((p, i) => (
        <circle key={p.id} cx={pad + i * step} cy={y(p.passRate)} r={4} className="dot">
          <title>{`Run #${p.id}: ${p.passRate}% pass rate`}</title>
        </circle>
      ))}
    </svg>
  );
}

export function Donut({ parts, label }: { parts: { label: string; value: number; tone: string }[]; label: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0) || 1;
  let acc = 0;
  const r = 52;
  const c = 2 * Math.PI * r;
  return (
    <div className="donut-wrap">
      <svg viewBox="0 0 140 140" className="donut" role="img" aria-label={label}>
        <circle cx="70" cy="70" r={r} className="donut-bg" />
        {parts.map((p) => {
          const len = (p.value / total) * c;
          const el = <circle key={p.label} cx="70" cy="70" r={r} className={`seg ${p.tone}`} strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-acc} />;
          acc += len;
          return el;
        })}
        <text x="70" y="66" textAnchor="middle" className="donut-num">
          {total}
        </text>
        <text x="70" y="84" textAnchor="middle" className="donut-cap">
          {label}
        </text>
      </svg>
      <ul className="legend">
        {parts.map((p) => (
          <li key={p.label}>
            <span className={`swatch ${p.tone}`} />
            {p.label} <strong>{p.value}</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Progress({ done, total }: { done: number; total: number }) {
  const pct = total ? Math.round((done / total) * 100) : 0;
  return (
    <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div style={{ width: `${pct}%` }} />
      <span>
        {done}/{total || '?'} tests · {pct}%
      </span>
    </div>
  );
}
