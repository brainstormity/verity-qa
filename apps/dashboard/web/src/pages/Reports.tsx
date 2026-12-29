import { useState } from 'react';
import type { Run } from '../api';
import { Badge, Card, Empty, fmtDate, Loading, useLoad } from '../ui';

interface Closure {
  data: {
    title: string;
    recommendation: string;
    cycle: { from: string; to: string; runs: number };
    execution: { planned: number; executed: number; passed: number; failed: number; blocked: number; notRun: number; passRate: number };
    coverage: { acceptance: number; covered: number; verified: number; pct: number };
    defects: { found: number; open: number; openBySeverity: Record<string, number> };
    checks: { name: string; actual: string; met: boolean; critical: boolean }[];
  };
}

export function Reports() {
  const [runs, setRuns] = useState(10);
  const [ai, setAi] = useState(false);
  const [nonce, setNonce] = useState(0);
  const { data, error } = useLoad<Closure>(`/api/reports/closure?runs=${runs}&n=${nonce}`, [runs, nonce]);
  const { data: history } = useLoad<{ runs: Run[] }>('/api/runs');
  const qs = `runs=${runs}${ai ? '&ai=1' : ''}`;
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Reports</h1>
          <p className="muted">Execution reports per run, a test closure report per cycle, and the traceability matrix.</p>
        </div>
      </header>
      <Card
        title="Test closure report"
        actions={
          <>
            <label className="inline">
              Cycle = last
              <select value={runs} onChange={(e) => setRuns(Number(e.target.value))}>
                {[1, 3, 5, 10, 20, 40].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
              runs
            </label>
            <label className="inline check">
              <input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} /> AI executive summary
            </label>
            <button type="button" className="btn secondary small" onClick={() => setNonce(nonce + 1)}>
              Refresh
            </button>
            <a className="btn secondary small" href={`/api/reports/closure?${qs}&format=html`} target="_blank" rel="noreferrer">
              Open printable ↗
            </a>
            <a className="btn secondary small" href={`/api/reports/closure?${qs}&format=md`}>
              Download .md
            </a>
          </>
        }
      >
        {!data ? (
          <Loading error={error} />
        ) : (
          <>
            <div className={`verdict ${data.data.recommendation === 'GO' ? 'good' : data.data.recommendation === 'NO-GO' ? 'bad' : 'warn'}`}>
              <span>Recommendation</span>
              <strong>{data.data.recommendation}</strong>
              <span className="muted small">
                {fmtDate(data.data.cycle.from)} → {fmtDate(data.data.cycle.to)} · {data.data.cycle.runs} run{data.data.cycle.runs === 1 ? '' : 's'}
              </span>
            </div>
            <div className="stats">
              <div className="stat">
                <div className="stat-label">Executed</div>
                <div className="stat-value">
                  {data.data.execution.executed}/{data.data.execution.planned}
                </div>
              </div>
              <div className="stat">
                <div className="stat-label">Pass rate</div>
                <div className="stat-value">{data.data.execution.passRate}%</div>
              </div>
              <div className="stat">
                <div className="stat-label">Acceptance criteria verified</div>
                <div className="stat-value">
                  {data.data.coverage.verified}/{data.data.coverage.acceptance}
                </div>
                <div className="stat-hint">{data.data.coverage.covered} covered by at least one test</div>
              </div>
              <div className="stat">
                <div className="stat-label">Open defects</div>
                <div className="stat-value">{data.data.defects.open}</div>
                <div className="stat-hint">
                  S1 {data.data.defects.openBySeverity.S1} · S2 {data.data.defects.openBySeverity.S2} · S3 {data.data.defects.openBySeverity.S3} · S4 {data.data.defects.openBySeverity.S4}
                </div>
              </div>
            </div>
            <h3>Exit criteria</h3>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Criterion</th>
                  <th>Actual</th>
                  <th>Met</th>
                </tr>
              </thead>
              <tbody>
                {data.data.checks.map((c) => (
                  <tr key={c.name}>
                    <td>
                      {c.name}
                      {c.critical && <span className="muted small"> · release-blocking</span>}
                    </td>
                    <td>{c.actual}</td>
                    <td>
                      <Badge value={c.met ? 'passed' : 'failed'} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <iframe className="report-frame" title="Closure report" src={`/api/reports/closure?runs=${runs}&format=html&n=${nonce}`} />
          </>
        )}
      </Card>
      <div className="grid2">
        <Card title="Execution reports">
          {history?.runs.filter((r) => r.total > 0).length ? (
            <ul className="plain">
              {history.runs
                .filter((r) => r.total > 0)
                .slice(0, 15)
                .map((r) => (
                  <li key={r.id}>
                    <a href={`/api/reports/execution/${r.id}?format=html`} target="_blank" rel="noreferrer">
                      Run #{r.id} · {r.label}
                    </a>{' '}
                    <Badge value={r.status} /> <span className="muted small">{fmtDate(r.started_at)}</span>{' '}
                    <a className="muted small" href={`/api/reports/execution/${r.id}?format=md`}>
                      .md
                    </a>
                  </li>
                ))}
            </ul>
          ) : (
            <Empty>No runs yet.</Empty>
          )}
        </Card>
        <Card title="Traceability matrix">
          <p>Story → acceptance criterion → test cases → latest status, for audits and sign-off.</p>
          <a className="btn secondary" href="/api/reports/rtm.csv">
            Download RTM (CSV)
          </a>
          <p className="muted small">Also available as JUnit XML and the Playwright HTML report for every run (Test runs → run → links).</p>
        </Card>
      </div>
    </>
  );
}
