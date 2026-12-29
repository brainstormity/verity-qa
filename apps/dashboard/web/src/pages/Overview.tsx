import { api, type Run } from '../api';
import { Badge, Btn, Card, Donut, Empty, fmtDate, fmtDur, Link, Loading, navigate, Progress, Stat, toast, TrendChart, useLoad } from '../ui';

interface OverviewData {
  lastRun: Run | null;
  activeRun: { id: number; progress: { done: number; total: number } } | null;
  trend: { id: number; passRate: number; failed: number; flaky: number; total: number; label: string; at: string }[];
  tests: { total: number; automated: number; manual: number; drafts: number };
  execution: Record<string, number>;
  coverage: { stories: number; storiesPassing: number; acceptance: number; acceptanceCovered: number; acceptancePassing: number };
  defects: { total: number; open: number; byStatus: Record<string, number>; openBySeverity: Record<string, number>; mttrHours: number | null; reopened: number };
  flaky: { identity: string; title: string; testCaseId: string | null; flakyCount: number; flips: number; runs: number; score: number }[];
}

export function Overview() {
  const { data, error } = useLoad<OverviewData>('/api/overview');
  const { data: faults } = useLoad<{ score: number | null }>('/api/faults');
  if (!data) return <Loading error={error} />;
  const last = data.trend[data.trend.length - 1];
  const start = async (suite: string) => {
    const r = await api<{ id: number }>('/api/runs', { body: { suite } });
    toast(`Run #${r.id} started`);
    navigate(`/runs/${r.id}`);
  };
  const pct = (a: number, b: number) => (b ? Math.round((a / b) * 100) : 0);
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Quality overview</h1>
          <p className="muted">ShopLite · requirements → tests → runs → defects, in one place.</p>
        </div>
        <div className="actions">
          <Btn kind="secondary" onClick={() => start('smoke')}>
            Run smoke
          </Btn>
          <Btn onClick={() => start('regression')}>Run full regression</Btn>
        </div>
      </header>

      {data.activeRun && (
        <Card title={<Link to={`/runs/${data.activeRun.id}`}>Run #{data.activeRun.id} in progress →</Link>}>
          <Progress {...data.activeRun.progress} />
        </Card>
      )}

      <div className="stats">
        <Stat label="Pass rate (last run)" value={last ? `${last.passRate}%` : '—'} hint={last ? `${last.label} · run #${last.id}` : 'No runs yet'} tone={last ? (last.passRate >= 95 ? 'good' : last.passRate >= 80 ? 'warn' : 'bad') : ''} />
        <Stat label="Open defects" value={data.defects.open} hint={`S1 ${data.defects.openBySeverity.S1} · S2 ${data.defects.openBySeverity.S2} · S3 ${data.defects.openBySeverity.S3} · S4 ${data.defects.openBySeverity.S4}`} tone={data.defects.openBySeverity.S1 ? 'bad' : data.defects.open ? 'warn' : 'good'} />
        <Stat label="Requirement coverage" value={`${pct(data.coverage.acceptanceCovered, data.coverage.acceptance)}%`} hint={`${data.coverage.acceptanceCovered}/${data.coverage.acceptance} criteria have tests · ${data.coverage.acceptancePassing} verified by passing runs`} />
        <Stat label="Automation rate" value={`${pct(data.tests.automated, data.tests.total)}%`} hint={`${data.tests.automated} automated · ${data.tests.manual} manual${data.tests.drafts ? ` · ${data.tests.drafts} drafts` : ''}`} />
        <Stat label="Fault detection score" value={faults?.score == null ? '—' : `${faults.score}%`} hint={<Link to="/faults">Injected faults caught by the suite</Link>} />
        <Stat label="Mean time to fix" value={data.defects.mttrHours == null ? '—' : `${data.defects.mttrHours} h`} hint={`${data.defects.reopened} reopen(s)`} />
      </div>

      <div className="grid2">
        <Card title="Pass rate and failures per run">
          <TrendChart points={data.trend} />
        </Card>
        <Card title="Test case status (latest result)">
          <Donut
            label="test cases"
            parts={[
              { label: 'Passed', value: data.execution.passed, tone: 'green' },
              { label: 'Failed', value: data.execution.failed, tone: 'red' },
              { label: 'Flaky', value: data.execution.flaky, tone: 'amber' },
              { label: 'Blocked', value: data.execution.blocked, tone: 'purple' },
              { label: 'Not run', value: data.execution['not-run'] + data.execution.skipped, tone: 'gray' },
            ]}
          />
        </Card>
      </div>

      <div className="grid2">
        <Card title="Defects by status" actions={<Link to="/defects">All defects →</Link>}>
          {data.defects.total ? (
            <div className="hbars">
              {Object.entries(data.defects.byStatus).map(([s, n]) => (
                <div key={s} className="hbar">
                  <span className="hbar-label">
                    <Badge value={s} />
                  </span>
                  <span className="hbar-track">
                    <span style={{ width: `${(n / data.defects.total) * 100}%` }} />
                  </span>
                  <strong>{n}</strong>
                </div>
              ))}
            </div>
          ) : (
            <Empty>No defects logged yet.</Empty>
          )}
        </Card>
        <Card title="Flaky tests" actions={<span className="muted small">last 15 runs</span>}>
          {data.flaky.length ? (
            <table className="table compact">
              <thead>
                <tr>
                  <th>Test</th>
                  <th>Flaky</th>
                  <th>Flips</th>
                  <th>Score</th>
                </tr>
              </thead>
              <tbody>
                {data.flaky.map((f) => (
                  <tr key={f.identity}>
                    <td>
                      {f.testCaseId && <Link to={`/test-cases/${f.testCaseId}`}>{f.testCaseId}</Link>} {f.title}
                    </td>
                    <td>{f.flakyCount}</td>
                    <td>{f.flips}</td>
                    <td>
                      <Badge value="flaky" /> {f.score}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>No flaky tests detected.</Empty>
          )}
        </Card>
      </div>

      {data.lastRun && (
        <Card title="Latest run" actions={<Link to={`/runs/${data.lastRun.id}`}>Details →</Link>}>
          <p>
            <strong>#{data.lastRun.id}</strong> {data.lastRun.label} · <Badge value={data.lastRun.status} /> · {fmtDate(data.lastRun.started_at)} · {fmtDur(data.lastRun.duration_ms)} · {data.lastRun.passed} passed, {data.lastRun.failed} failed, {data.lastRun.flaky} flaky
          </p>
        </Card>
      )}
    </>
  );
}
