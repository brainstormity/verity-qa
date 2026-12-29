import { useEffect, useState } from 'react';
import { api, type Meta } from '../api';
import { Badge, Btn, Card, Empty, fileUrl, fmtDate, Link, Loading, navigate, toast, useLoad } from '../ui';

interface Step {
  index: number;
  url: string;
  thought: string;
  action: { type: string; role?: string; name?: string; label?: string; value?: string };
  outcome: string;
  ok: boolean;
  screenshot: string;
}
interface Finding {
  title: string;
  severity: string;
  description: string;
  expected?: string;
  actual?: string;
  step: number;
  screenshot?: string;
  oracle: string;
  defectId?: number;
}
interface Session {
  id: number;
  charter: string;
  mode: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  max_steps: number;
  summary: string | null;
  error: string | null;
  steps: Step[];
  findings: Finding[];
}

const CHARTERS = [
  'Try to break checkout validation with unusual but realistic input: unicode names, very long addresses, card numbers with spaces or dashes.',
  'Explore the cart: change quantities to extreme values, apply and remove promo codes, and check that totals always add up.',
  'Explore search and filters with odd queries (symbols, very long text, HTML) and verify results and empty states make sense.',
  'Walk the whole purchase journey as a first-time customer and report anything confusing, inconsistent or broken.',
];

export function AiLab({ meta }: { meta: Meta | null }) {
  const { data: sessions } = useLoad<Session[]>('/api/explorer');
  const [charter, setCharter] = useState(CHARTERS[0]);
  const [steps, setSteps] = useState(10);
  const [signedIn, setSignedIn] = useState(true);
  const [current, setCurrent] = useState<number | null>(null);
  useEffect(() => {
    if (current === null && sessions?.length) setCurrent(sessions[0].id);
  }, [sessions, current]);
  return (
    <>
      <header className="page-head">
        <div>
          <h1>AI lab</h1>
          <p className="muted">
            Testing that goes beyond scripted checks. Mode: {meta?.ai.enabled ? <Badge value="ai" /> : <Badge value="not-run" />}{' '}
            {meta?.ai.enabled ? `${meta.ai.model} · ${meta.ai.usage.calls} calls · ${(meta.ai.usage.input + meta.ai.usage.output).toLocaleString()} tokens used` : 'No ANTHROPIC_API_KEY: features run in deterministic rule-based mode.'}
          </p>
        </div>
      </header>
      <div className="grid3">
        <Card title="✦ Exploratory agent">
          <p className="small">An agent drives a real browser toward a charter, reads the accessibility tree and screenshots, and reports bugs. Automatic oracles (server errors, exceptions, console errors) run in every mode.</p>
        </Card>
        <Card title="✦ Test design">
          <p className="small">
            Generate draft test cases from a story's acceptance criteria (boundaries, negatives, edge cases) on the <Link to="/requirements">Requirements</Link> page, review them, then generate a Playwright spec on the test case page.
          </p>
        </Card>
        <Card title="✦ Triage &amp; reporting">
          <p className="small">
            Classifies failures (product bug, test issue, environment, flaky) from the error, code, requirement and screenshot, spots duplicates, and writes the closure report's executive summary. The <code>expectAI()</code> assertion checks screenshots against plain-English claims.
          </p>
        </Card>
      </div>
      <Card title="Start an exploratory session">
        <label>
          Charter
          <textarea rows={3} value={charter} onChange={(e) => setCharter(e.target.value)} />
        </label>
        <div className="chips">
          {CHARTERS.map((c, i) => (
            <button key={i} type="button" className="chip as-btn" onClick={() => setCharter(c)}>
              {c.split(':')[0].slice(0, 48)}…
            </button>
          ))}
        </div>
        <div className="row run-opts">
          <label>
            Steps
            <select value={steps} onChange={(e) => setSteps(Number(e.target.value))}>
              {[5, 10, 15, 20, 25].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={signedIn} onChange={(e) => setSignedIn(e.target.checked)} /> Start signed in
          </label>
          <Btn
            onClick={async () => {
              const r = await api<{ id: number }>('/api/explorer', { body: { charter, maxSteps: steps, signedIn } });
              setCurrent(r.id);
              toast(`Session #${r.id} started (${meta?.ai.enabled ? 'AI' : 'heuristic monkey'} mode)`);
            }}
          >
            ▶ Explore
          </Btn>
        </div>
      </Card>
      <div className="grid-side">
        <Card title="Sessions">
          {sessions?.length ? (
            <ul className="plain sessions">
              {sessions.map((s) => (
                <li key={s.id}>
                  <button type="button" className={`link ${current === s.id ? 'strong' : ''}`} onClick={() => setCurrent(s.id)}>
                    #{s.id} {s.charter.slice(0, 50)}…
                  </button>
                  <div className="muted small">
                    <Badge value={s.status === 'done' ? 'passed' : s.status === 'running' ? 'running' : 'failed'} /> {s.mode} · {fmtDate(s.started_at)}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>No sessions yet.</Empty>
          )}
        </Card>
        {current !== null ? <SessionView id={current} /> : <Card><Empty>Start a session to see the agent work.</Empty></Card>}
      </div>
    </>
  );
}

function SessionView({ id }: { id: number }) {
  const { data, error, reload } = useLoad<Session>(`/api/explorer/${id}`, [id]);
  useEffect(() => {
    if (!data || data.status !== 'running') return;
    const es = new EventSource(`/api/explorer/${id}/events`);
    const refresh = () => reload();
    es.addEventListener('step', refresh);
    es.addEventListener('finding', refresh);
    es.addEventListener('done', () => {
      es.close();
      reload();
    });
    return () => es.close();
  }, [id, data?.status, reload]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return <Loading error={error} />;
  return (
    <Card
      title={`Session #${data.id} · ${data.mode === 'ai' ? 'AI agent' : 'heuristic monkey'}`}
      actions={
        data.status === 'done' ? (
          <a className="btn secondary small" href={`/files/explorer/${data.id}/trace.zip`} download>
            trace.zip
          </a>
        ) : (
          <Badge value={data.status === 'running' ? 'running' : 'failed'} />
        )
      }
    >
      <p className="muted">{data.charter}</p>
      {data.summary && <div className="alert ok">{data.summary}</div>}
      {data.error && <div className="alert error">{data.error}</div>}
      <h3>Findings ({data.findings.length})</h3>
      {data.findings.length ? (
        <table className="table compact">
          <tbody>
            {data.findings.map((f, i) => (
              <tr key={i}>
                <td>
                  <Badge value={f.severity} />
                </td>
                <td>
                  <strong>{f.title}</strong>
                  <div className="muted small">
                    step {f.step} · {f.oracle} · {f.description.slice(0, 220)}
                  </div>
                </td>
                <td>
                  {f.defectId ? (
                    <Link to={`/defects/${f.defectId}`}>DEF-{String(f.defectId).padStart(3, '0')}</Link>
                  ) : (
                    <Btn
                      small
                      kind="secondary"
                      onClick={async () => {
                        const r = await api<{ id: number }>(`/api/explorer/${data.id}/findings/${i}/defect`, { method: 'POST' });
                        navigate(`/defects/${r.id}`);
                      }}
                    >
                      Log defect
                    </Btn>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Empty>{data.status === 'running' ? 'Exploring…' : 'No findings.'}</Empty>
      )}
      <h3>Steps</h3>
      <ol className="agent-steps">
        {data.steps.map((s) => (
          <li key={s.index} className={s.ok ? '' : 'failed'}>
            <a href={fileUrl(s.screenshot)} target="_blank" rel="noreferrer">
              <img src={fileUrl(s.screenshot)} alt={`Step ${s.index}`} loading="lazy" />
            </a>
            <div>
              <strong>
                {s.index}. {s.outcome}
              </strong>
              <div className="muted small">{s.thought}</div>
              <div className="muted small">{new URL(s.url).pathname + new URL(s.url).search}</div>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}
