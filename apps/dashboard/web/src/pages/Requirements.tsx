import { Fragment, useState } from 'react';
import { api, type Meta, type StoryRtm } from '../api';
import { Badge, Btn, Card, Empty, Link, Loading, navigate, toast, useLoad } from '../ui';

export function Requirements({ meta }: { meta: Meta | null }) {
  const { data, error, reload } = useLoad<StoryRtm[]>('/api/stories');
  const [open, setOpen] = useState<string | null>(null);
  if (!data) return <Loading error={error} />;
  const acs = data.flatMap((s) => s.acceptanceStatus);
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Requirements &amp; traceability</h1>
          <p className="muted">
            {data.length} user stories · {acs.length} acceptance criteria · {acs.filter((a) => a.status !== 'uncovered').length} covered · {acs.filter((a) => a.status === 'passed').length} verified. Source:{' '}
            <code>qa/requirements.yaml</code>
          </p>
        </div>
        <div className="actions">
          <a className="btn secondary" href="/api/reports/rtm.csv">
            Export RTM (CSV)
          </a>
          <Btn
            kind="secondary"
            onClick={async () => {
              const r = await api<{ errors: string[]; warnings: string[] }>('/api/qa/reload', { method: 'POST' });
              toast(r.errors.length ? `QA files have ${r.errors.length} error(s)` : `Reloaded · ${r.warnings.length} warning(s)`, r.errors.length ? 'error' : 'ok');
              reload();
            }}
          >
            Reload YAML
          </Btn>
        </div>
      </header>
      {meta?.qa.warnings.length ? <div className="alert warn">Coverage gaps: {meta.qa.warnings.join(' · ')}</div> : null}
      <Card>
        <table className="table">
          <thead>
            <tr>
              <th>Story</th>
              <th>Title</th>
              <th>Priority</th>
              <th>Acceptance criteria</th>
              <th>Test cases</th>
              <th>Open defects</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <Fragment key={s.id}>
                <tr className="clickable" onClick={() => setOpen(open === s.id ? null : s.id)}>
                  <td>
                    <button type="button" className="link" aria-expanded={open === s.id}>
                      {open === s.id ? '▾' : '▸'} {s.id}
                    </button>
                  </td>
                  <td>
                    {s.title}
                    <div className="muted small">{s.epic}</div>
                  </td>
                  <td>{s.priority}</td>
                  <td>
                    <div className="ac-dots">
                      {s.acceptanceStatus.map((a) => (
                        <span key={a.id} className={`dot-${a.status}`} title={`${a.id}: ${a.status}`} />
                      ))}
                    </div>
                  </td>
                  <td>{s.testCases.length}</td>
                  <td>{s.defects.length || '—'}</td>
                  <td>
                    <Badge value={s.status} />
                  </td>
                </tr>
                {open === s.id && (
                  <tr className="detail-row">
                    <td colSpan={7}>
                      <p className="story-text">{s.story}</p>
                      {s.linear_url && (
                        <p>
                          Linear: <a href={s.linear_url} target="_blank" rel="noreferrer">{s.linear_identifier} ↗</a>
                        </p>
                      )}
                      <table className="table compact">
                        <thead>
                          <tr>
                            <th>Criterion</th>
                            <th>Text</th>
                            <th>Covered by</th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {s.acceptanceStatus.map((a) => (
                            <tr key={a.id}>
                              <td>{a.id}</td>
                              <td>{a.text}</td>
                              <td>
                                {a.testCases.length ? (
                                  a.testCases.map((t) => (
                                    <Link key={t} to={`/test-cases/${t}`} className="chip">
                                      {t}
                                    </Link>
                                  ))
                                ) : (
                                  <span className="muted">none</span>
                                )}
                              </td>
                              <td>
                                <Badge value={a.status} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {s.defects.length > 0 && (
                        <p>
                          Defects:{' '}
                          {s.defects.map((d) => (
                            <Link key={d.id} to={`/defects/${d.id}`} className="chip">
                              DEF-{String(d.id).padStart(3, '0')} <Badge value={d.severity} />
                            </Link>
                          ))}
                        </p>
                      )}
                      <div className="actions">
                        <Btn
                          small
                          onClick={async () => {
                            const r = await api<{ mode: string; ids: string[] }>(`/api/stories/${s.id}/generate-tests`, { method: 'POST' });
                            toast(`${r.ids.length} draft test case(s) created (${r.mode === 'ai' ? 'AI' : 'rule-based'})`);
                            navigate('/test-cases?status=draft');
                          }}
                        >
                          ✦ Design more test cases {meta?.ai.enabled ? 'with AI' : '(rule-based)'}
                        </Btn>
                        <Link to={`/test-cases?story=${s.id}`} className="btn ghost small">
                          View test cases
                        </Link>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
        {!data.length && <Empty>No stories loaded. Check qa/requirements.yaml.</Empty>}
      </Card>
    </>
  );
}
