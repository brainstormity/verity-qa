import { useState } from 'react';
import { api, type Defect, type Meta } from '../api';
import { Badge, Btn, Card, Empty, fileUrl, fmtDate, Link, Loading, Modal, navigate, toast, useLoad } from '../ui';

const COLUMNS: { title: string; statuses: string[] }[] = [
  { title: 'New / Open', statuses: ['New', 'Open', 'Reopened'] },
  { title: 'In progress', statuses: ['In Progress'] },
  { title: 'Fixed · awaiting re-test', statuses: ['Fixed'] },
  { title: 'Verified', statuses: ['Verified'] },
  { title: 'Closed / Rejected', statuses: ['Closed', 'Rejected', 'Duplicate'] },
];

export function Defects({ meta }: { meta: Meta | null }) {
  const { data, error } = useLoad<Defect[]>('/api/defects');
  const [view, setView] = useState<'board' | 'table'>('board');
  const [sev, setSev] = useState('');
  const [creating, setCreating] = useState(false);
  if (!data) return <Loading error={error} />;
  const rows = data.filter((d) => !sev || d.severity === sev);
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Defects</h1>
          <p className="muted">
            Logged automatically from failed runs (with evidence and triage), from the AI explorer, or by hand. A passing re-test verifies a fixed defect; a new failure reopens it.
            {meta?.linear.configured ? ' Synced with Linear.' : ''}
          </p>
        </div>
        <div className="actions">
          <select aria-label="Severity" value={sev} onChange={(e) => setSev(e.target.value)}>
            <option value="">All severities</option>
            {['S1', 'S2', 'S3', 'S4'].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <div className="seg">
            <button type="button" className={view === 'board' ? 'on' : ''} onClick={() => setView('board')}>
              Board
            </button>
            <button type="button" className={view === 'table' ? 'on' : ''} onClick={() => setView('table')}>
              Table
            </button>
          </div>
          <Btn onClick={() => setCreating(true)}>Log defect</Btn>
        </div>
      </header>
      {!data.length ? (
        <Card>
          <Empty>No defects yet. Run a suite with a fault switched on (Fault injection) to see the workflow.</Empty>
        </Card>
      ) : view === 'board' ? (
        <div className="board">
          {COLUMNS.map((c) => {
            const items = rows.filter((d) => c.statuses.includes(d.status));
            return (
              <section key={c.title} className="col">
                <h2>
                  {c.title} <span className="muted">{items.length}</span>
                </h2>
                {items.map((d) => (
                  <Link key={d.id} to={`/defects/${d.id}`} className="dcard">
                    <div className="dcard-top">
                      <strong>{d.key}</strong> <Badge value={d.severity} /> <Badge value={d.status} />
                    </div>
                    <div className="dcard-title">{d.title}</div>
                    <div className="muted small">
                      {d.test_case_id ?? d.source} · ×{d.occurrences}
                      {d.linear_identifier ? ` · ${d.linear_identifier}` : ''}
                      {d.passing_since_run ? ` · passing since #${d.passing_since_run}` : ''}
                    </div>
                  </Link>
                ))}
              </section>
            );
          })}
        </div>
      ) : (
        <Card>
          <table className="table">
            <thead>
              <tr>
                <th>Defect</th>
                <th>Title</th>
                <th>Severity</th>
                <th>Status</th>
                <th>Test case</th>
                <th>Seen</th>
                <th>Triage</th>
                <th>Linear</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id} className="clickable" onClick={() => navigate(`/defects/${d.id}`)}>
                  <td>
                    <Link to={`/defects/${d.id}`}>{d.key}</Link>
                  </td>
                  <td>{d.title}</td>
                  <td>
                    <Badge value={d.severity} />
                  </td>
                  <td>
                    <Badge value={d.status} />
                  </td>
                  <td>{d.test_case_id ?? '—'}</td>
                  <td>×{d.occurrences}</td>
                  <td>{d.triage ? `${d.triage.category} (${d.triage.mode})` : '—'}</td>
                  <td>{d.linear_identifier ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {creating && <NewDefect onClose={() => setCreating(false)} />}
    </>
  );
}

function NewDefect({ onClose }: { onClose: () => void }) {
  const [f, setF] = useState({ title: '', severity: 'S3', storyId: '', testCaseId: '', steps: '', expected: '', actual: '' });
  return (
    <Modal title="Log a defect" onClose={onClose} wide>
      <label>
        Title
        <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="What is wrong, where" />
      </label>
      <div className="row">
        <label>
          Severity
          <select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>
            <option value="S1">S1 blocker</option>
            <option value="S2">S2 major</option>
            <option value="S3">S3 minor</option>
            <option value="S4">S4 trivial</option>
          </select>
        </label>
        <label>
          Story
          <input value={f.storyId} onChange={(e) => setF({ ...f, storyId: e.target.value })} placeholder="US-04" />
        </label>
        <label>
          Test case
          <input value={f.testCaseId} onChange={(e) => setF({ ...f, testCaseId: e.target.value })} placeholder="TC-030" />
        </label>
      </div>
      <label>
        Steps to reproduce (one per line)
        <textarea rows={4} value={f.steps} onChange={(e) => setF({ ...f, steps: e.target.value })} />
      </label>
      <div className="row">
        <label>
          Expected
          <textarea rows={2} value={f.expected} onChange={(e) => setF({ ...f, expected: e.target.value })} />
        </label>
        <label>
          Actual
          <textarea rows={2} value={f.actual} onChange={(e) => setF({ ...f, actual: e.target.value })} />
        </label>
      </div>
      <div className="actions">
        <Btn
          disabled={!f.title}
          onClick={async () => {
            const r = await api<{ id: number }>('/api/defects', { body: { ...f, steps: f.steps.split('\n').filter(Boolean) } });
            navigate(`/defects/${r.id}`);
          }}
        >
          Log defect
        </Btn>
      </div>
    </Modal>
  );
}

export function DefectDetail({ id, meta }: { id: number; meta: Meta | null }) {
  const { data, error, setData } = useLoad<Defect>(`/api/defects/${id}`, [id]);
  const [note, setNote] = useState('');
  if (!data) return <Loading error={error} />;
  const patch = async (body: Record<string, unknown>) => {
    const d = await api<Defect>(`/api/defects/${id}`, { method: 'PATCH', body });
    setData(d);
    setNote('');
  };
  const images = data.evidence.filter((e) => e.contentType.startsWith('image/'));
  const videos = data.evidence.filter((e) => e.contentType.startsWith('video/'));
  const files = data.evidence.filter((e) => !e.contentType.startsWith('image/') && !e.contentType.startsWith('video/'));
  return (
    <>
      <header className="page-head">
        <div>
          <p className="crumbs">
            <Link to="/defects">Defects</Link> / {data.key}
          </p>
          <h1>
            {data.key} · {data.title}
          </h1>
          <p>
            <Badge value={data.status} /> <Badge value={data.severity} />{' '}
            <span className="muted">
              {data.source} · seen ×{data.occurrences} · created {fmtDate(data.created_at)}
              {data.last_run_id ? ` · last failed in run #${data.last_run_id}` : ''}
            </span>
          </p>
          {data.passing_since_run && ['New', 'Open', 'In Progress', 'Reopened'].includes(data.status) && (
            <div className="alert ok">The linked test has passed since run #{data.passing_since_run}. If the fix is intended, mark it Fixed and verify.</div>
          )}
        </div>
        <div className="actions">
          {data.linear_url ? (
            <a className="btn secondary" href={data.linear_url} target="_blank" rel="noreferrer">
              {data.linear_identifier} · {data.linear_state} ↗
            </a>
          ) : meta?.linear.configured ? (
            <Btn kind="secondary" onClick={async () => setData(await api<Defect>(`/api/defects/${id}/linear`, { method: 'POST' }))}>
              Create in Linear
            </Btn>
          ) : null}
          {data.test_case_id && (
            <Btn
              kind="secondary"
              onClick={async () => {
                const r = await api<{ id: number }>('/api/runs', { body: { suite: 'custom', grep: `@${data.test_case_id}\\b`, label: `Re-test ${data.key}` } });
                navigate(`/runs/${r.id}`);
              }}
            >
              ▶ Re-test
            </Btn>
          )}
        </div>
      </header>

      <Card title="Workflow">
        <div className="workflow">
          {['New', 'Open', 'In Progress', 'Fixed', 'Verified', 'Closed'].map((s) => (
            <span key={s} className={`wf-step ${data.status === s ? 'current' : ''}`}>
              {s}
            </span>
          ))}
        </div>
        <div className="row">
          <label>
            Note (optional)
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why the change, build number, etc." />
          </label>
          <label>
            Severity
            <select value={data.severity} onChange={(e) => patch({ severity: e.target.value })}>
              {['S1', 'S2', 'S3', 'S4'].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="actions left">
          {data.transitions.map((t) => (
            <Btn key={t} kind={t === 'Reopened' || t === 'Rejected' ? 'danger' : t === 'Closed' || t === 'Verified' ? 'primary' : 'secondary'} small onClick={() => patch({ status: t, note })}>
              → {t}
            </Btn>
          ))}
          <Btn kind="ghost" small disabled={!note} onClick={() => patch({ note })}>
            Add comment
          </Btn>
        </div>
      </Card>

      <div className="grid2">
        <Card title="Details">
          <dl className="kv">
            <dt>Test case</dt>
            <dd>{data.test_case_id ? <Link to={`/test-cases/${data.test_case_id}`}>{data.test_case_id}</Link> : '—'} {data.test_title && <span className="muted">· {data.test_title}</span>}</dd>
            <dt>Story</dt>
            <dd>{data.story_id ?? '—'}</dd>
            <dt>Environment</dt>
            <dd>{data.environment ?? '—'}</dd>
            <dt>Expected</dt>
            <dd>{data.expected ?? '—'}</dd>
            <dt>Actual</dt>
            <dd>{data.actual ?? '—'}</dd>
          </dl>
          <h3>Steps to reproduce</h3>
          <ol className="steps">
            {(data.steps.indexOf('— Automated steps executed —') >= 0 ? data.steps.slice(0, data.steps.indexOf('— Automated steps executed —')) : data.steps).map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
          {data.steps.includes('— Automated steps executed —') && (
            <details>
              <summary>Automated steps executed</summary>
              <ol className="steps">
                {data.steps.slice(data.steps.indexOf('— Automated steps executed —') + 1).map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ol>
            </details>
          )}
          {data.error && (
            <details>
              <summary>Error output</summary>
              <pre className="error-box">{data.error}</pre>
            </details>
          )}
        </Card>
        <Card
          title="Triage"
          actions={
            <Btn kind="secondary" small disabled={!meta?.ai.enabled} title={meta?.ai.enabled ? '' : 'Set ANTHROPIC_API_KEY to enable'} onClick={async () => {
              await api(`/api/defects/${id}/triage`, { method: 'POST' });
              setData(await api<Defect>(`/api/defects/${id}`));
              toast('AI triage complete');
            }}>
              ✦ AI triage
            </Btn>
          }
        >
          {data.triage ? (
            <div className="triage">
              <p>
                <Badge value={data.triage.category} /> <span className="muted">{Math.round(data.triage.confidence * 100)}% confidence · {data.triage.mode === 'ai' ? `AI (${data.triage.model})` : 'rule-based'}</span>
              </p>
              {data.triage.mode === 'ai' && data.triage.summary && (
                <p>
                  <strong>Suggested title:</strong> {data.triage.summary}{' '}
                  <button type="button" className="link" onClick={() => patch({ title: data.triage!.summary })}>
                    use
                  </button>
                </p>
              )}
              <p>
                <strong>Root cause:</strong> {data.triage.rootCause}
              </p>
              <p>
                <strong>Suggested fix:</strong> {data.triage.suggestedFix}
              </p>
              {data.triage.suggestedSeverity && <p>Suggested severity: <Badge value={data.triage.suggestedSeverity} /></p>}
              {data.triage.duplicateOf && <p className="alert warn">Possible duplicate of {data.triage.duplicateOf}</p>}
            </div>
          ) : (
            <Empty>No triage yet.</Empty>
          )}
        </Card>
      </div>

      <Card title="Evidence">
        {data.evidence.length ? (
          <>
            <div className="evidence">
              {images.map((e) => (
                <figure key={e.path}>
                  <a href={fileUrl(e.path)} target="_blank" rel="noreferrer">
                    <img src={fileUrl(e.path)} alt={e.name} />
                  </a>
                  <figcaption>
                    {e.name}
                    {e.runId ? ` · run #${e.runId}` : ''}
                  </figcaption>
                </figure>
              ))}
              {videos.map((e) => (
                <figure key={e.path}>
                  <video src={fileUrl(e.path)} controls preload="none" />
                  <figcaption>{e.name}</figcaption>
                </figure>
              ))}
            </div>
            <p className="small">
              {files.map((e) => (
                <a key={e.path} href={fileUrl(e.path)} className="sep" target="_blank" rel="noreferrer" download={e.name === 'trace' ? true : undefined}>
                  {e.name === 'trace' ? 'trace.zip (open with npx playwright show-trace)' : e.name}
                </a>
              ))}
            </p>
          </>
        ) : (
          <Empty>No evidence attached.</Empty>
        )}
      </Card>

      <div className="grid2">
        <Card title="History">
          <ul className="timeline">
            {data.events.map((e) => (
              <li key={e.id}>
                <span className="muted small">{fmtDate(e.at)}</span> · <strong>{e.actor}</strong>{' '}
                {e.to_status ? (
                  <>
                    {e.from_status ? <Badge value={e.from_status} /> : null} → <Badge value={e.to_status} />{' '}
                  </>
                ) : null}
                {e.note}
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Linked results">
          {data.results.length ? (
            <ul className="plain">
              {data.results.map((r) => (
                <li key={r.id}>
                  <Link to={`/runs/${r.run_id}`}>Run #{r.run_id}</Link> · {r.project} · <Badge value={r.outcome} />
                </li>
              ))}
            </ul>
          ) : (
            <Empty>No automated results linked.</Empty>
          )}
        </Card>
      </div>
    </>
  );
}
