import type { Meta } from './api';
import { Badge, Link, Toasts, useLoad, usePath } from './ui';
import { Overview } from './pages/Overview';
import { Requirements } from './pages/Requirements';
import { TestCases, TestCaseDetail } from './pages/TestCases';
import { Runs, RunDetail } from './pages/Runs';
import { Defects, DefectDetail } from './pages/Defects';
import { Reports } from './pages/Reports';
import { AiLab } from './pages/AiLab';
import { Faults } from './pages/Faults';
import { Settings } from './pages/Settings';

const NAV = [
  { to: '/', label: 'Overview', icon: '◎' },
  { to: '/requirements', label: 'Requirements', icon: '☰' },
  { to: '/test-cases', label: 'Test cases', icon: '✓' },
  { to: '/runs', label: 'Test runs', icon: '▶' },
  { to: '/defects', label: 'Defects', icon: '✱' },
  { to: '/reports', label: 'Reports', icon: '▤' },
  { to: '/ai', label: 'AI lab', icon: '✦' },
  { to: '/faults', label: 'Fault injection', icon: '⚡' },
  { to: '/settings', label: 'Integrations', icon: '⚙' },
];

function route(path: string, meta: Meta | null) {
  const p = path.split('?')[0];
  let m: RegExpMatchArray | null;
  if (p === '/') return <Overview />;
  if (p === '/requirements') return <Requirements meta={meta} />;
  if (p === '/test-cases') return <TestCases />;
  if ((m = p.match(/^\/test-cases\/(TC-\d+)$/))) return <TestCaseDetail id={m[1]} meta={meta} />;
  if (p === '/runs') return <Runs meta={meta} />;
  if ((m = p.match(/^\/runs\/(\d+)$/))) return <RunDetail id={Number(m[1])} />;
  if (p === '/defects') return <Defects meta={meta} />;
  if ((m = p.match(/^\/defects\/(\d+)$/))) return <DefectDetail id={Number(m[1])} meta={meta} />;
  if (p === '/reports') return <Reports />;
  if (p === '/ai') return <AiLab meta={meta} />;
  if (p === '/faults') return <Faults />;
  if (p === '/settings') return <Settings meta={meta} />;
  return <div className="empty">Page not found.</div>;
}

export function App() {
  const path = usePath();
  const { data: meta } = useLoad<Meta>('/api/meta');
  const active = (to: string) => (to === '/' ? path === '/' : path.startsWith(to));
  return (
    <div className="shell">
      <aside className="side">
        <Link to="/" className="logo">
          <span className="logo-mark">✓</span> Verity
        </Link>
        <nav aria-label="Main">
          {NAV.map((n) => (
            <Link key={n.to} to={n.to} className={active(n.to) ? 'active' : ''}>
              <span className="ico" aria-hidden="true">
                {n.icon}
              </span>
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="side-foot">
          {meta && (
            <dl className="status-list">
              <dt>App under test</dt>
              <dd>
                <Badge value={meta.shop.reachable ? 'online' : 'offline'} title={meta.shop.url} />
              </dd>
              <dt>AI</dt>
              <dd>
                <Badge value={meta.ai.enabled ? 'ai' : 'rules'} title={meta.ai.enabled ? meta.ai.model : 'Rule-based fallback (no API key)'} />
              </dd>
              <dt>Linear</dt>
              <dd>
                <Badge value={meta.linear.configured ? 'connected' : 'off'} />
              </dd>
            </dl>
          )}
          <a href={meta?.shop.url ?? '#'} target="_blank" rel="noreferrer">
            Open ShopLite ↗
          </a>
        </div>
      </aside>
      <main className="main">{route(path, meta)}</main>
      <Toasts />
    </div>
  );
}
