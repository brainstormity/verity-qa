import { useEffect, useRef, useState } from 'react';
import { api, type Meta, type Result, type Run } from '../api';
import { Badge, Btn, Card, Empty, fileUrl, fmtDate, fmtDur, Link, Loading, navigate, Progress, toast, useLoad } from '../ui';

const PROJECTS = ['api', 'chromium', 'mobile'];

export function Runs({ meta }: { meta: Meta | null }) {
  const { data, error } = useLoad<{ runs: Run[]; active: { id: number } | null }>('/api/runs');
  const [suite, setSuite] = useState('smoke');
  const [projects, setProjects] = useState<string[]>([]);
  const [grep, setGrep] = useState('');
  const [workers, setWorkers] = useState(2);
  const suites = meta?.suites ?? {};
  const start = async () => {
    const r = await api<{ id: number }>('/api/runs', { body: { suite: grep && suite === 'custom' ? 'custom' : suite, grep: suite === 'custom' ? grep : undefined, projects, workers } });
    toast(`Run #${r.id} queued`);
    navigate(`/runs/${r.id}`);
  };
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Test runs</h1>
          <p className="muted">Runs Playwright on this machine against {meta?.shop.url}. Results, evidence and defects are recorded automatically.</p>
        </div>
      </header>
      <Card title="Start a run">
        <div className="suite-grid">
          {Object.entries(suites).map(([key, s]) => (
            <button key={key} type="button" className={`suite ${suite === key ? 'on' : ''}`} onClick={() => setSuite(key)} aria-pressed={suite === key}>
              <strong>{s.label}</strong>
              <span>{s.description}</span>
            </button>
          ))}
          <button type="button" className={`suite ${suite === 'custom' ? 'on' : ''}`} onClick={() => setSuite('custom')} aria-pressed={suite === 'custom'}>
            <strong>Custom selection</strong>
            <span>Any tag or test case id, e.g. @TC-030|@US-05 or @critical.</span>
          </button>
        </div>
        <div className="row run-opts">
          {suite === 'custom' && (
            <label>
              Grep (tags, ids or title text)
              <input value={grep} onChange={(e) => setGrep(e.target.value)} placeholder="@TC-030|@TC-042" />
            </label>
          )}
          <fieldset className="checks">
            <legend>Projects {projects.length ? '' : '(suite default)'}</legend>
            {PROJECTS.map((p) => (
              <label key={p} className="check">
                <input type="checkbox" checked={projects.includes(p)} onChange={(e) => setProjects(e.target.checked ? [...projects, p] : projects.filter((x) => x !== p))} /> {p}
              </label>
            ))}
          </fieldset>
          <label>
            Workers
            <select value={workers} onChange={(e) => setWorkers(Number(e.target.value))}>
              {[1, 2, 3, 4].map((w) => (
                <option key={w}>{w}</option>
              ))}
            </select>
          </label>
          <Btn onClick={start} disabled={suite === 'custom' && !grep}>
            ▶ Start run
          </Btn>
        </div>
      </Card>
      <Card title="History">
        {!data ? (
          <Loading error={error} />
        ) : data.runs.length ? (
          <table className="table">
            <thead>
              <tr>
                <th>Run</th>
                <th>Suite</th>
                <th>Started</th>
                <th>Duration</th>
                <th>Results</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {data.runs.map((r) => (
                <tr key={r.id} className="clickable" onClick={() => navigate(`/runs/${r.id}`)}>
                  <td>
                    <Link to={`/runs/${r.id}`}>#{r.id}</Link>
                  </td>
                  <td>
                    {r.label} <span className="muted small">{r.trigger !== 'dashboard' ? r.trigger : ''}</span>
                  </td>
                  <td>{fmtDate(r.started_at)}</td>
                  <td>{fmtDur(r.duration_ms)}</td>
                  <td>
                    <span className="pill green">{r.passed}</span> <span className="pill red">{r.failed}</span> <span className="pill amber">{r.flaky}</span> <span className="pill gray">{r.skipped}</span>
                  </td>
                  <td>
                    <Badge value={r.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>No runs yet. Start one above.</Empty>
        )}
      </Card>
    </>
  );
}

interface RunData extends Run {
  results: Result[];
  hasHtml: boolean;
  active: { id: number; progress: { done: number; total: number } } | null;
  projects: string[];
  faults: string[];
}

export function RunDetail({ id }: { id: number }) {
  const { data, error, reload } = useLoad<RunData>(`/api/runs/${id}`, [id]);
  const [log, setLog] = useState<string[]>([]);
  const [progress, setProgress] = useState<{ done: number; total: number }>({ done: 0, total: 0 });
  const [filter, setFilter] = useState<string>('');
  const [open, setOpen] = useState<number | null>(null);
  const logRef = useRef<HTMLPreElement>(null);
  const live = data && (data.status === 'running' || data.status === 'queued');

  useEffect(() => {
    if (!live) return;
    api<{ lines: string[] }>(`/api/runs/${id}/log`).then((r) => setLog(r.lines));
    const es = new EventSource(`/api/runs/${id}/events`);
    es.addEventListener('log', (e) => setLog((l) => [...l.slice(-1500), JSON.parse((e as MessageEvent).data)]));
    es.addEventListener('progress', (e) => {
      const p = JSON.parse((e as MessageEvent).data);
      if (p.total) setProgress({ done: p.done ?? 0, total: p.total });
    });
    es.addEventListener('done', () => {
      es.close();
      setTimeout(reload, 500);
    });
    return () => es.close();
  }, [id, live, reload]);

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [log]);

  useEffect(() => {
    if (data && !live && !log.length) api<{ lines: string[] }>(`/api/runs/${id}/log`).then((r) => setLog(r.lines));
  }, [data, live, id, log.length]);

  if (!data) return <Loading error={error} />;
  const results = data.results.filter((r) => !filter || r.outcome === filter);
  const order = { failed: 0, flaky: 1, passed: 2, skipped: 3 };
  results.sort((a, b) => order[a.outcome] - order[b.outcome] || a.title.localeCompare(b.title));
  return (
    <>
      <header className="page-head">
        <div>
          <p className="crumbs">
            <Link to="/runs">Test runs</Link> / #{data.id}
          </p>
          <h1>
            Run #{data.id} · {data.label}
          </h1>
          <p>
            <Badge value={data.status} /> <span className="muted">{fmtDate(data.started_at)} · {fmtDur(data.duration_ms)} · projects: {data.projects.join(', ')} · started from {data.trigger}</span>
          </p>
          {data.faults.length > 0 && <p className="muted small">Fault injection active: {data.faults.join(', ')}</p>}
        </div>
        <div className="actions">
          {live && (
            <Btn kind="danger" onClick={() => api(`/api/runs/${id}/cancel`, { method: 'POST' })}>
              Cancel
            </Btn>
          )}
          {!live && data.failed > 0 && (
            <Btn
              kind="secondary"
              onClick={async () => {
                const r = await api<{ id: number }>('/api/runs', { body: { suite: 'rerun', fromRun: id } });
                navigate(`/runs/${r.id}`);
              }}
            >
              ↻ Re-run failures
            </Btn>
          )}
          {data.hasHtml && (
            <a className="btn secondary" href={`/files/runs/${id}/html/index.html`} target="_blank" rel="noreferrer">
              Playwright report ↗
            </a>
          )}
          {!live && data.total > 0 && (
            <a className="btn secondary" href={`/api/reports/execution/${id}?format=html`} target="_blank" rel="noreferrer">
              Execution report ↗
            </a>
          )}
        </div>
      </header>
      {data.error && <div className="alert error">{data.error}</div>}
      {live && (
        <Card title="Live progress">
          <Progress done={progress.done || data.active?.progress.done || 0} total={progress.total || data.active?.progress.total || 0} />
        </Card>
      )}
      {!live && (
        <div className="stats">
          <button type="button" className={`stat as-btn ${filter === '' ? 'on' : ''}`} onClick={() => setFilter('')}>
            <div className="stat-label">Total</div>
            <div className="stat-value">{data.total}</div>
          </button>
          {(['passed', 'failed', 'flaky', 'skipped'] as const).map((o) => (
            <button key={o} type="button" className={`stat as-btn ${o === 'passed' ? 'good' : o === 'failed' ? 'bad' : o === 'flaky' ? 'warn' : ''} ${filter === o ? 'on' : ''}`} onClick={() => setFilter(filter === o ? '' : o)}>
              <div className="stat-label">{o}</div>
              <div className="stat-value">{data[o]}</div>
            </button>
          ))}
        </div>
      )}
      {!live && (
        <Card title={`Results${filter ? ` · ${filter}` : ''}`}>
          {results.length ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Test</th>
                  <th>Test case</th>
                  <th>Project</th>
                  <th>Duration</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {results.map((r) => (
                  <ResultRow key={r.id} r={r} open={open === r.id} toggle={() => setOpen(open === r.id ? null : r.id)} />
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>No results{filter ? ` with outcome ${filter}` : ''}.</Empty>
          )}
        </Card>
      )}
      <Card title="Console output">
        <pre className="console" ref={logRef}>
          {log.join('\n') || 'Waiting for output…'}
        </pre>
      </Card>
    </>
  );
}

function ResultRow({ r, open, toggle }: { r: Result; open: boolean; toggle: () => void }) {
  const shots = r.attachments.filter((a) => a.contentType.startsWith('image/'));
  const video = r.attachments.find((a) => a.contentType.startsWith('video/'));
  const trace = r.attachments.find((a) => a.name === 'trace');
  const others = r.attachments.filter((a) => !a.contentType.startsWith('image/') && !a.contentType.startsWith('video/') && a.name !== 'trace');
  return (
    <>
      <tr className="clickable" onClick={toggle}>
        <td>
          <button type="button" className="link" aria-expanded={open}>
            {open ? '▾' : '▸'}
          </button>{' '}
          {r.title}
          <div className="muted small">{r.title_path.slice(1, -1).join(' › ')}</div>
        </td>
        <td>
          {r.test_case_ids.map((t) => (
            <Link key={t} to={`/test-cases/${t}`} className="chip">
              {t}
            </Link>
          ))}
        </td>
        <td>{r.project}</td>
        <td>{fmtDur(r.duration_ms)}</td>
        <td>
          <Badge value={r.outcome} /> {r.retries > 0 && <span className="muted small">retry ×{r.retries}</span>}{' '}
          {r.defect_id && (
            <Link to={`/defects/${r.defect_id}`} className="chip">
              DEF-{String(r.defect_id).padStart(3, '0')}
            </Link>
          )}
        </td>
      </tr>
      {open && (
        <tr className="detail-row">
          <td colSpan={5}>
            {r.error_message && <pre className="error-box">{r.error_message}</pre>}
            {r.annotations.filter((a) => a.description).map((a, i) => (
              <p key={i} className="muted small">
                <strong>{a.type}:</strong> {a.description}
              </p>
            ))}
            {r.steps.length > 0 && (
              <details>
                <summary>Steps ({r.steps.length})</summary>
                <ol className="steps">
                  {r.steps.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ol>
              </details>
            )}
            <div className="evidence">
              {shots.map((s) => (
                <a key={s.path} href={fileUrl(s.path)} target="_blank" rel="noreferrer">
                  <img src={fileUrl(s.path)} alt={s.name} />
                </a>
              ))}
              {video && <video src={fileUrl(video.path)} controls preload="none" />}
            </div>
            <p className="small">
              {trace && (
                <a href={fileUrl(trace.path)} download>
                  Download trace.zip
                </a>
              )}
              {others.map((o) => (
                <a key={o.path} href={fileUrl(o.path)} target="_blank" rel="noreferrer" className="sep">
                  {o.name}
                </a>
              ))}
              <span className="muted sep">
                {r.file}:{r.line}
              </span>
            </p>
          </td>
        </tr>
      )}
    </>
  );
}
