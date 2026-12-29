import { api } from '../api';
import { Badge, Btn, Card, Link, Loading, navigate, toast, useLoad } from '../ui';

interface FaultRow {
  id: string;
  area: string;
  title: string;
  description: string;
  breaks: string;
  detectedBy: string[];
  enabled: boolean;
  verdict: 'caught' | 'missed' | 'untested';
  runId: number | null;
  caughtBy: string[];
}

export function Faults() {
  const { data, error, setData } = useLoad<{ faults: FaultRow[]; score: number | null }>('/api/faults');
  if (!data) return <Loading error={error} />;
  const toggle = async (f: FaultRow) => setData(await api(`/api/faults/${f.id}`, { method: 'PUT', body: { enabled: !f.enabled } }));
  const enabled = data.faults.filter((f) => f.enabled);
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Fault injection</h1>
          <p className="muted">
            Switchable, deliberate bugs in the sample shop. They prove the suite works: with a fault on, its tests must fail and a defect must be logged; after the fix ships, the re-test must pass and verify
            the defect. Similar to mutation testing, at the feature level.
          </p>
        </div>
        <div className="actions">
          <Btn
            onClick={async () => {
              const r = await api<{ id: number }>('/api/runs', { body: { suite: 'regression', label: 'Regression (fault check)' } });
              navigate(`/runs/${r.id}`);
            }}
          >
            ▶ Run regression
          </Btn>
        </div>
      </header>
      <div className="stats">
        <div className={`stat ${data.score == null ? '' : data.score === 100 ? 'good' : 'warn'}`}>
          <div className="stat-label">Fault detection score</div>
          <div className="stat-value">{data.score == null ? '—' : `${data.score}%`}</div>
          <div className="stat-hint">faults caught the last time they were active</div>
        </div>
        <div className="stat">
          <div className="stat-label">Faults active now</div>
          <div className="stat-value">{enabled.length}</div>
          <div className="stat-hint">of {data.faults.length}</div>
        </div>
      </div>
      <Card title="Demo flow">
        <ol className="flow">
          <li>Switch faults on (four are on by default) and run the regression suite.</li>
          <li>Failures become defects with evidence, severity and triage on the Defects board (and in Linear when connected).</li>
          <li>
            Press <strong>Ship fix</strong>: the fault is switched off and its defects move to <Badge value="Fixed" />.
          </li>
          <li>
            Run again: passing re-tests move them to <Badge value="Verified" />; close them, then generate the closure report.
          </li>
        </ol>
      </Card>
      <Card>
        <table className="table">
          <thead>
            <tr>
              <th>Active</th>
              <th>Fault</th>
              <th>Breaks</th>
              <th>Should be caught by</th>
              <th>Last verdict</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.faults.map((f) => (
              <tr key={f.id}>
                <td>
                  <label className="switch">
                    <input type="checkbox" checked={f.enabled} onChange={() => toggle(f).catch((e) => toast(e.message, 'error'))} aria-label={`Toggle ${f.title}`} />
                    <span />
                  </label>
                </td>
                <td>
                  <strong>{f.title}</strong> <span className="muted small">{f.area}</span>
                  <div className="muted small">{f.description}</div>
                </td>
                <td>{f.breaks}</td>
                <td>
                  {f.detectedBy.map((t) => (
                    <Link key={t} to={`/test-cases/${t}`} className={`chip ${f.caughtBy.includes(t) ? 'hit' : ''}`}>
                      {t}
                    </Link>
                  ))}
                </td>
                <td>
                  <Badge value={f.verdict} /> {f.runId && <Link to={`/runs/${f.runId}`}>#{f.runId}</Link>}
                </td>
                <td>
                  {f.enabled && (
                    <Btn
                      small
                      kind="secondary"
                      onClick={async () => {
                        const r = await api<{ fixed: string[]; matrix: { faults: FaultRow[]; score: number | null } }>(`/api/faults/${f.id}/ship-fix`, { method: 'POST' });
                        setData(r.matrix);
                        toast(r.fixed.length ? `Fix shipped · ${r.fixed.join(', ')} → Fixed` : 'Fix shipped (no open defects linked yet)');
                      }}
                    >
                      Ship fix
                    </Btn>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
