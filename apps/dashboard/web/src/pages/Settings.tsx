import { useEffect, useState } from 'react';
import { api, type Meta } from '../api';
import { Badge, Btn, Card, Loading, toast, useLoad } from '../ui';

interface LinearStatus {
  configured: boolean;
  connected?: boolean;
  user?: string;
  team?: string;
  error?: string;
  lastSync?: string | null;
}
interface SettingsData {
  exitCriteria: Record<string, number | boolean>;
  schedule: { enabled: boolean; hour: number; suite: string };
}

const CRITERIA_LABELS: Record<string, string> = {
  minPassRate: 'Minimum pass rate (%)',
  requireP1Pass: 'All P1 test cases must pass',
  maxOpenS1: 'Maximum open S1 defects',
  maxOpenS2: 'Maximum open S2 defects',
  minRequirementCoverage: 'Minimum acceptance-criteria coverage (%)',
  maxFlakyRate: 'Maximum flaky result rate (%)',
};

export function Settings({ meta }: { meta: Meta | null }) {
  const { data: linear, reload } = useLoad<LinearStatus>('/api/linear');
  const { data: settings } = useLoad<SettingsData>('/api/settings');
  const [crit, setCrit] = useState<Record<string, number | boolean> | null>(null);
  const [sched, setSched] = useState<SettingsData['schedule'] | null>(null);
  useEffect(() => {
    if (settings) {
      setCrit(settings.exitCriteria);
      setSched(settings.schedule);
    }
  }, [settings]);
  const sync = async (what: string) => {
    const r = await api<Record<string, number>>('/api/linear/sync', { body: { what } });
    toast(`Linear sync: ${Object.entries(r).map(([k, v]) => `${v} ${k}`).join(', ')}`);
    reload();
  };
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Integrations &amp; settings</h1>
        </div>
      </header>
      <div className="grid2">
        <Card title="Linear">
          {!linear ? (
            <Loading />
          ) : !linear.configured ? (
            <>
              <p>Not connected. Linear becomes the place where user stories, test cases and bugs live, and developers' status changes flow back here.</p>
              <ol className="flow">
                <li>
                  In Linear open <strong>Settings → Security &amp; access → Personal API keys</strong> and create a key.
                </li>
                <li>
                  Add it to <code>.env</code> as <code>LINEAR_API_KEY</code>, plus <code>LINEAR_TEAM_KEY</code> (the prefix of your issue ids, e.g. <code>QA</code>).
                </li>
                <li>Restart the dashboard, then press “Sync everything”.</li>
              </ol>
            </>
          ) : linear.connected ? (
            <>
              <p>
                <Badge value="passed" /> Connected as <strong>{linear.user}</strong> to team <strong>{linear.team}</strong>. Auto-create bugs: {meta?.linear.autoSync ? 'on' : 'off'}.
              </p>
              <div className="actions left">
                <Btn onClick={() => sync('all')}>Sync everything</Btn>
                <Btn kind="secondary" onClick={() => sync('stories')}>
                  Push stories
                </Btn>
                <Btn kind="secondary" onClick={() => sync('test-cases')}>
                  Push test cases
                </Btn>
                <Btn kind="secondary" onClick={() => sync('defects')}>
                  Push defects
                </Btn>
                <Btn kind="secondary" onClick={() => sync('pull')}>
                  Pull status changes
                </Btn>
              </div>
              <p className="muted small">Status changes are also pulled every 2 minutes. A bug moved to Done in Linear becomes Fixed here and is verified by the next passing run.</p>
              {meta?.linear.lastError && <div className="alert error">Last error: {meta.linear.lastError}</div>}
            </>
          ) : (
            <div className="alert error">Configured but not reachable: {linear.error}</div>
          )}
        </Card>
        <Card title="AI">
          <p>
            Status: {meta?.ai.enabled ? <Badge value="ai" /> : <Badge value="not-run" />} {meta?.ai.enabled ? `model ${meta.ai.model}` : 'rule-based fallback (no key)'}
          </p>
          <p className="muted small">
            Set <code>ANTHROPIC_API_KEY</code> (and optionally <code>AI_MODEL</code>) in <code>.env</code> to enable AI test design, spec generation, failure triage, the exploratory agent, AI
            assertions and report summaries. Usage so far: {meta?.ai.usage.calls ?? 0} calls, {((meta?.ai.usage.input ?? 0) + (meta?.ai.usage.output ?? 0)).toLocaleString()} tokens.
          </p>
          <h3>Application under test</h3>
          <p>
            {meta?.shop.url} <Badge value={meta?.shop.reachable ? 'passed' : 'failed'} /> · test hooks {meta?.shop.testHooks ? 'on' : 'off'}
          </p>
        </Card>
      </div>
      <div className="grid2">
        <Card title="Exit criteria (closure report)">
          {crit && (
            <>
              {Object.entries(crit).map(([k, v]) => (
                <label key={k} className={typeof v === 'boolean' ? 'check' : ''}>
                  {typeof v === 'boolean' ? (
                    <>
                      <input type="checkbox" checked={v} onChange={(e) => setCrit({ ...crit, [k]: e.target.checked })} /> {CRITERIA_LABELS[k] ?? k}
                    </>
                  ) : (
                    <>
                      {CRITERIA_LABELS[k] ?? k}
                      <input type="number" value={v} onChange={(e) => setCrit({ ...crit, [k]: Number(e.target.value) })} />
                    </>
                  )}
                </label>
              ))}
              <div className="actions left">
                <Btn
                  onClick={async () => {
                    await api('/api/settings', { method: 'PUT', body: { exitCriteria: crit } });
                    toast('Exit criteria saved');
                  }}
                >
                  Save criteria
                </Btn>
              </div>
            </>
          )}
        </Card>
        <Card title="Nightly schedule">
          {sched && (
            <>
              <label className="check">
                <input type="checkbox" checked={sched.enabled} onChange={(e) => setSched({ ...sched, enabled: e.target.checked })} /> Run automatically every night
              </label>
              <div className="row">
                <label>
                  Hour (local time)
                  <select value={sched.hour} onChange={(e) => setSched({ ...sched, hour: Number(e.target.value) })}>
                    {Array.from({ length: 24 }, (_, h) => (
                      <option key={h} value={h}>
                        {String(h).padStart(2, '0')}:00
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Suite
                  <select value={sched.suite} onChange={(e) => setSched({ ...sched, suite: e.target.value })}>
                    {Object.entries(meta?.suites ?? {}).map(([k, s]) => (
                      <option key={k} value={k}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div className="actions left">
                <Btn
                  onClick={async () => {
                    await api('/api/settings', { method: 'PUT', body: { schedule: sched } });
                    toast('Schedule saved');
                  }}
                >
                  Save schedule
                </Btn>
              </div>
            </>
          )}
        </Card>
      </div>
    </>
  );
}
