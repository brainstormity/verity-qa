import { useMemo, useState } from 'react';
import { api, type Meta, type TestCase } from '../api';
import { Badge, Btn, Card, Empty, fmtDate, fmtDur, Link, Loading, Modal, navigate, toast, useLoad, usePath } from '../ui';

const TYPES = ['functional', 'negative', 'api', 'accessibility', 'performance', 'security', 'visual', 'ai', 'exploratory'];

export function TestCases() {
  const path = usePath();
  const params = new URLSearchParams(path.split('?')[1] ?? '');
  const { data, error } = useLoad<TestCase[]>('/api/test-cases');
  const [q, setQ] = useState('');
  const [story, setStory] = useState(params.get('story') ?? '');
  const [type, setType] = useState('');
  const [auto, setAuto] = useState('');
  const [status, setStatus] = useState(params.get('status') ?? '');
  const [creating, setCreating] = useState(false);
  const rows = useMemo(
    () =>
      (data ?? []).filter(
        (c) =>
          (!q || `${c.id} ${c.title}`.toLowerCase().includes(q.toLowerCase())) &&
          (!story || c.story_id === story) &&
          (!type || c.type === type) &&
          (!auto || c.automation === auto) &&
          (!status || (status === 'draft' ? c.status === 'draft' : c.latest.status === status)),
      ),
    [data, q, story, type, auto, status],
  );
  if (!data) return <Loading error={error} />;
  const stories = [...new Set(data.map((c) => c.story_id))].sort();
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Test cases</h1>
          <p className="muted">
            {data.length} test cases · {data.filter((c) => c.automation === 'automated').length} automated with Playwright · {data.filter((c) => c.status === 'draft').length} drafts awaiting review. Source: <code>qa/test-cases.yaml</code>
          </p>
        </div>
        <div className="actions">
          <Btn onClick={() => setCreating(true)}>New test case</Btn>
        </div>
      </header>
      <Card>
        <div className="filters">
          <input type="search" placeholder="Search id or title" aria-label="Search test cases" value={q} onChange={(e) => setQ(e.target.value)} />
          <select aria-label="Story" value={story} onChange={(e) => setStory(e.target.value)}>
            <option value="">All stories</option>
            {stories.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select aria-label="Type" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All types</option>
            {TYPES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
          <select aria-label="Automation" value={auto} onChange={(e) => setAuto(e.target.value)}>
            <option value="">Automated + manual</option>
            <option value="automated">Automated</option>
            <option value="manual">Manual</option>
          </select>
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any status</option>
            {['passed', 'failed', 'flaky', 'blocked', 'not-run', 'draft'].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Title</th>
              <th>Story</th>
              <th>Type</th>
              <th>Priority</th>
              <th>Automation</th>
              <th>Latest result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id} className="clickable" onClick={() => navigate(`/test-cases/${c.id}`)}>
                <td>
                  <Link to={`/test-cases/${c.id}`}>{c.id}</Link>
                </td>
                <td>
                  {c.title} {c.status === 'draft' && <Badge value="draft" />} {c.source === 'ai' && <Badge value="ai" />}
                </td>
                <td>{c.story_id}</td>
                <td>{c.type}</td>
                <td>{c.priority}</td>
                <td>{c.automation}</td>
                <td>
                  <Badge value={c.latest.status} />
                  {c.latest.runId ? <span className="muted small"> run #{c.latest.runId}</span> : c.latest.source === 'manual' ? <span className="muted small"> manual</span> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <Empty>No test cases match these filters.</Empty>}
      </Card>
      {creating && <NewCase stories={stories} onClose={() => setCreating(false)} />}
    </>
  );
}

function NewCase({ stories, onClose }: { stories: string[]; onClose: () => void }) {
  const [f, setF] = useState({ title: '', story_id: stories[0] ?? 'US-01', type: 'functional', priority: 'P2', steps: 'Open the page | The page loads' });
  return (
    <Modal title="New manual test case" onClose={onClose}>
      <label>
        Title
        <input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
      </label>
      <div className="row">
        <label>
          Story
          <select value={f.story_id} onChange={(e) => setF({ ...f, story_id: e.target.value })}>
            {stories.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Type
          <select value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}>
            {TYPES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label>
          Priority
          <select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>
            {['P1', 'P2', 'P3'].map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Steps (one per line: action | expected result)
        <textarea rows={5} value={f.steps} onChange={(e) => setF({ ...f, steps: e.target.value })} />
      </label>
      <div className="actions">
        <Btn
          onClick={async () => {
            const steps = f.steps.split('\n').filter(Boolean).map((l) => {
              const [action, expected] = l.split('|').map((s) => s.trim());
              return { action, expected: expected || 'As specified' };
            });
            const r = await api<{ id: string }>('/api/test-cases', { body: { ...f, steps } });
            toast(`${r.id} created`);
            navigate(`/test-cases/${r.id}`);
          }}
          disabled={!f.title}
        >
          Create
        </Btn>
      </div>
    </Modal>
  );
}

interface CaseDetail extends TestCase {
  story: { id: string; title: string; acceptance: { id: string; text: string }[] } | null;
  history: { id: number; run_id: number; title: string; project: string; outcome: string; duration_ms: number; error_message: string; defect_id: number | null; started_at: string }[];
  manual: { id: number; status: string; notes: string | null; tester: string; created_at: string }[];
  defects: { id: number; key: string; title: string; status: string; severity: string }[];
  generatedSpec: string | null;
}

export function TestCaseDetail({ id, meta }: { id: string; meta: Meta | null }) {
  const { data, error, reload } = useLoad<CaseDetail>(`/api/test-cases/${id}`);
  const [code, setCode] = useState<{ code: string; mode: string } | null>(null);
  const [manual, setManual] = useState({ status: 'pass', notes: '' });
  if (!data) return <Loading error={error} />;
  const dashboardOwned = data.source !== 'repo';
  return (
    <>
      <header className="page-head">
        <div>
          <p className="crumbs">
            <Link to="/test-cases">Test cases</Link> / {data.id}
          </p>
          <h1>
            {data.id} · {data.title}
          </h1>
          <p>
            <Badge value={data.latest.status} /> {data.status === 'draft' && <Badge value="draft" />} <span className="muted">{data.type} · {data.priority} · {data.automation} · source: {data.source}</span>
            {data.linear_url && (
              <>
                {' '}
                · <a href={data.linear_url} target="_blank" rel="noreferrer">{data.linear_identifier} ↗</a>
              </>
            )}
          </p>
        </div>
        <div className="actions">
          {data.automation === 'automated' && (
            <Btn
              kind="secondary"
              onClick={async () => {
                const r = await api<{ id: number }>('/api/runs', { body: { suite: 'custom', grep: `@${data.id}\\b`, label: `Re-test ${data.id}` } });
                navigate(`/runs/${r.id}`);
              }}
            >
              ▶ Run this test
            </Btn>
          )}
          {data.status === 'draft' && (
            <>
              <Btn
                onClick={async () => {
                  await api(`/api/test-cases/${data.id}`, { method: 'PATCH', body: { status: 'active' } });
                  toast(`${data.id} approved`);
                  reload();
                }}
              >
                Approve draft
              </Btn>
              <Btn
                kind="danger"
                onClick={async () => {
                  await api(`/api/test-cases/${data.id}`, { method: 'DELETE' });
                  navigate('/test-cases?status=draft');
                }}
              >
                Discard
              </Btn>
            </>
          )}
        </div>
      </header>

      <div className="grid2">
        <Card title="Test steps">
          {data.preconditions && (
            <p>
              <strong>Preconditions:</strong> {data.preconditions}
            </p>
          )}
          <table className="table compact">
            <thead>
              <tr>
                <th>#</th>
                <th>Action</th>
                <th>Expected result</th>
              </tr>
            </thead>
            <tbody>
              {data.steps.map((s, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>{s.action}</td>
                  <td>{s.expected}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.story && (
            <>
              <h3>
                Traces to {data.story.id} · {data.story.title}
              </h3>
              <ul className="plain">
                {data.story.acceptance
                  .filter((a) => data.covers.includes(a.id))
                  .map((a) => (
                    <li key={a.id}>
                      <strong>{a.id}</strong> {a.text}
                    </li>
                  ))}
              </ul>
            </>
          )}
        </Card>
        <Card title="Manual execution">
          <p className="muted small">Record a manual run of this case (any case can be executed by hand, e.g. on a real device).</p>
          <div className="row">
            <label>
              Result
              <select value={manual.status} onChange={(e) => setManual({ ...manual, status: e.target.value })}>
                <option value="pass">Pass</option>
                <option value="fail">Fail</option>
                <option value="blocked">Blocked</option>
              </select>
            </label>
          </div>
          <label>
            Notes
            <textarea rows={3} value={manual.notes} onChange={(e) => setManual({ ...manual, notes: e.target.value })} placeholder="Device, build, observations…" />
          </label>
          <div className="actions">
            <Btn
              onClick={async () => {
                await api(`/api/test-cases/${data.id}/manual-result`, { body: manual });
                toast('Result recorded');
                setManual({ status: 'pass', notes: '' });
                reload();
              }}
            >
              Record result
            </Btn>
            {manual.status === 'fail' && (
              <Btn
                kind="secondary"
                onClick={async () => {
                  const r = await api<{ id: number }>('/api/defects', {
                    body: { title: `${data.title} — failed in manual execution`, testCaseId: data.id, storyId: data.story_id, steps: data.steps.map((s) => s.action), expected: data.steps.map((s) => s.expected).join(' '), actual: manual.notes, severity: data.priority === 'P1' ? 'S2' : 'S3' },
                  });
                  navigate(`/defects/${r.id}`);
                }}
              >
                Log defect
              </Btn>
            )}
          </div>
          {data.manual.length > 0 && (
            <ul className="timeline">
              {data.manual.map((m) => (
                <li key={m.id}>
                  <Badge value={m.status} /> {fmtDate(m.created_at)} · {m.tester} {m.notes && <span className="muted">— {m.notes}</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card
        title="Playwright automation"
        actions={
          <Btn
            kind="secondary"
            small
            onClick={async () => {
              setCode(await api<{ code: string; mode: string }>(`/api/test-cases/${data.id}/generate-spec`, { method: 'POST' }));
            }}
          >
            ✦ Generate spec {meta?.ai.enabled ? 'with AI' : '(template)'}
          </Btn>
        }
      >
        {data.automation === 'automated' && data.source === 'repo' && (
          <p className="muted">
            Implemented in the suite under <code>tests/specs</code> and tagged <code>@{data.id}</code>.
          </p>
        )}
        {code ? (
          <>
            <p className="muted small">{code.mode === 'ai' ? 'Generated by AI from the test steps, fixtures and page objects. Review before saving.' : 'Template with one test.step per test step. Fill in the TODOs.'}</p>
            <textarea className="code" rows={18} value={code.code} onChange={(e) => setCode({ ...code, code: e.target.value })} spellCheck={false} />
            {dashboardOwned && (
              <div className="actions">
                <Btn
                  onClick={async () => {
                    const r = await api<{ file: string }>(`/api/test-cases/${data.id}/save-spec`, { body: { code: code.code } });
                    toast(`Saved to ${r.file}`);
                    reload();
                  }}
                >
                  Save to suite
                </Btn>
              </div>
            )}
          </>
        ) : data.generatedSpec ? (
          <pre className="code">{data.generatedSpec}</pre>
        ) : null}
      </Card>

      <div className="grid2">
        <Card title="Execution history">
          {data.history.length ? (
            <table className="table compact">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>When</th>
                  <th>Project</th>
                  <th>Result</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {data.history.map((h) => (
                  <tr key={h.id} title={h.error_message || h.title}>
                    <td>
                      <Link to={`/runs/${h.run_id}`}>#{h.run_id}</Link>
                    </td>
                    <td>{fmtDate(h.started_at)}</td>
                    <td>{h.project}</td>
                    <td>
                      <Badge value={h.outcome} /> {h.defect_id && <Link to={`/defects/${h.defect_id}`}>DEF-{String(h.defect_id).padStart(3, '0')}</Link>}
                    </td>
                    <td>{fmtDur(h.duration_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty>Not executed yet.</Empty>
          )}
        </Card>
        <Card title="Defects">
          {data.defects.length ? (
            <ul className="plain">
              {data.defects.map((d) => (
                <li key={d.id}>
                  <Link to={`/defects/${d.id}`}>{d.key}</Link> <Badge value={d.severity} /> <Badge value={d.status} /> {d.title}
                </li>
              ))}
            </ul>
          ) : (
            <Empty>No defects linked.</Empty>
          )}
        </Card>
      </div>
    </>
  );
}
