import { config } from './config.ts';
import { type Db, json, now } from './db.ts';
import { addEvent, defectBus, defectKey, type DefectStatus, setStatus } from './defects.ts';
import { latestByTestCase } from './metrics.ts';
import { getStories, getTestCases } from './qa.ts';

/**
 * Linear integration (GraphQL API, https://api.linear.app/graphql).
 *
 * Push:  user stories -> issues labelled "User Story"
 *        test cases   -> sub-issues of their story labelled "Test Case" (description carries steps and the latest result)
 *        defects      -> issues labelled "Bug", priority from severity, related to the story, workflow state from the defect status
 * Pull:  developers work defects in Linear; moving a bug to a completed state marks it Fixed here, which queues it
 *        for automated re-test; a passing re-test verifies it and the result is commented back on the issue.
 */

type Fetch = typeof fetch;
interface State {
  id: string;
  name: string;
  type: string;
  position: number;
}
interface TeamInfo {
  id: string;
  key: string;
  name: string;
  states: State[];
}

export class LinearClient {
  constructor(
    private readonly apiKey: string,
    private readonly fetchImpl: Fetch = fetch,
  ) {}

  async gql<T>(query: string, variables: Record<string, unknown> = {}): Promise<T> {
    const res = await this.fetchImpl('https://api.linear.app/graphql', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        // Personal API keys are sent as-is; OAuth access tokens use the Bearer scheme.
        Authorization: this.apiKey.startsWith('lin_api_') ? this.apiKey : `Bearer ${this.apiKey}`,
      },
      body: JSON.stringify({ query, variables }),
      signal: AbortSignal.timeout(15_000),
    });
    const body = (await res.json().catch(() => ({}))) as { data?: T; errors?: { message: string }[] };
    if (body.errors?.length) throw new Error(`Linear: ${body.errors.map((e) => e.message).join('; ')}`);
    if (!res.ok || !body.data) throw new Error(`Linear HTTP ${res.status}`);
    return body.data;
  }

  async viewer() {
    return (await this.gql<{ viewer: { id: string; name: string; email: string } }>('query { viewer { id name email } }')).viewer;
  }

  async team(key: string): Promise<TeamInfo> {
    const data = await this.gql<{ teams: { nodes: (Omit<TeamInfo, 'states'> & { states: { nodes: State[] } })[] } }>(
      `query($key: String!) { teams(filter: { key: { eq: $key } }) { nodes { id key name states { nodes { id name type position } } } } }`,
      { key },
    );
    const t = data.teams.nodes[0];
    if (!t) throw new Error(`Linear team with key "${key}" not found`);
    return { ...t, states: t.states.nodes.sort((a, b) => a.position - b.position) };
  }

  async ensureLabels(teamId: string, names: Record<string, string>): Promise<Record<string, string>> {
    const data = await this.gql<{ issueLabels: { nodes: { id: string; name: string; team: { id: string } | null }[] } }>(
      'query { issueLabels(first: 250) { nodes { id name team { id } } } }',
    );
    const out: Record<string, string> = {};
    for (const [name, color] of Object.entries(names)) {
      const found = data.issueLabels.nodes.find((l) => l.name.toLowerCase() === name.toLowerCase() && (!l.team || l.team.id === teamId));
      if (found) out[name] = found.id;
      else {
        const created = await this.gql<{ issueLabelCreate: { issueLabel: { id: string } } }>(
          'mutation($input: IssueLabelCreateInput!) { issueLabelCreate(input: $input) { success issueLabel { id } } }',
          { input: { name, color, teamId } },
        );
        out[name] = created.issueLabelCreate.issueLabel.id;
      }
    }
    return out;
  }

  async createIssue(input: Record<string, unknown>) {
    const d = await this.gql<{ issueCreate: { issue: { id: string; identifier: string; url: string; state: { name: string } } } }>(
      'mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { id identifier url state { name } } } }',
      { input },
    );
    return d.issueCreate.issue;
  }

  async updateIssue(id: string, input: Record<string, unknown>) {
    await this.gql('mutation($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) { success } }', { id, input });
  }

  async comment(issueId: string, body: string) {
    await this.gql('mutation($input: CommentCreateInput!) { commentCreate(input: $input) { success } }', { input: { issueId, body } });
  }

  async relate(issueId: string, relatedIssueId: string) {
    await this.gql('mutation($input: IssueRelationCreateInput!) { issueRelationCreate(input: $input) { success } }', {
      input: { issueId, relatedIssueId, type: 'related' },
    });
  }

  async issueStates(ids: string[]) {
    if (!ids.length) return [];
    const d = await this.gql<{ issues: { nodes: { id: string; identifier: string; state: { name: string; type: string } }[] } }>(
      'query($ids: [ID!]) { issues(first: 100, filter: { id: { in: $ids } }) { nodes { id identifier state { name type } } } }',
      { ids },
    );
    return d.issues.nodes;
  }
}

// ------------------------------------------------------------------ mapping helpers (pure, unit-tested)
export const SEVERITY_TO_PRIORITY: Record<string, number> = { S1: 1, S2: 2, S3: 3, S4: 4 }; // 1 urgent … 4 low
export const PRIORITY_TO_LINEAR: Record<string, number> = { P1: 2, P2: 3, P3: 4 };

/** Picks the Linear workflow state that best matches a local defect status. */
export function stateForStatus(states: State[], status: DefectStatus): State | undefined {
  const byType = (t: string) => states.filter((s) => s.type === t);
  const named = (re: RegExp, t: string) => byType(t).find((s) => re.test(s.name)) ?? byType(t)[0];
  switch (status) {
    case 'New':
    case 'Open':
    case 'Reopened':
      return named(/todo/i, 'unstarted') ?? byType('backlog')[0];
    case 'In Progress':
      return named(/progress/i, 'started');
    case 'Fixed':
      return named(/review|qa|test/i, 'started');
    case 'Verified':
    case 'Closed':
      return byType('completed')[0];
    case 'Rejected':
    case 'Duplicate':
      return byType('canceled')[0];
  }
}

/** Interprets a Linear state change made by a developer as a local status change (or none). */
export function statusFromLinear(stateType: string, current: DefectStatus): DefectStatus | null {
  const open = ['New', 'Open', 'In Progress', 'Reopened'].includes(current);
  if (stateType === 'completed' && open) return 'Fixed';
  if (stateType === 'canceled' && open) return 'Rejected';
  if (stateType === 'started' && (current === 'New' || current === 'Open')) return 'In Progress';
  return null;
}

export function defectDescription(d: Record<string, unknown>, publicUrl: string): string {
  const steps = json<string[]>(d.steps, []);
  const evidence = json<{ name: string; path: string }[]>(d.evidence, []);
  const triage = json<{ category: string; rootCause: string; suggestedFix: string } | null>(d.triage, null);
  return [
    `**${defectKey(Number(d.id))}** · Severity **${d.severity}** · Logged by Verity from ${d.source === 'automation' ? `automated run #${d.first_run_id}` : String(d.source)}`,
    `**Test case:** ${d.test_case_id ?? '—'} · **Story:** ${d.story_id ?? '—'} · **Environment:** ${d.environment ?? '—'}`,
    '### Steps to reproduce',
    steps.length ? steps.map((s, i) => (s.startsWith('—') ? s : `${i + 1}. ${s}`)).join('\n') : '_See linked test case._',
    '### Expected',
    String(d.expected ?? '—'),
    '### Actual',
    String(d.actual ?? '—'),
    d.error ? `### Error\n\`\`\`\n${String(d.error).slice(0, 1500)}\n\`\`\`` : '',
    triage ? `### Triage\n${triage.category}: ${triage.rootCause}\n\nSuggested fix: ${triage.suggestedFix}` : '',
    evidence.length ? `### Evidence\n${evidence.map((e) => `- [${e.name}](${publicUrl}/files/${e.path})`).join('\n')}` : '',
    `[Open in Verity](${publicUrl}/defects/${d.id})`,
  ]
    .filter(Boolean)
    .join('\n\n');
}

// ------------------------------------------------------------------ sync service
const LABELS = { 'User Story': '#5e6ad2', 'Test Case': '#26b5ce', Bug: '#eb5757', Verity: '#4f46e5' };

export class LinearSync {
  private team: TeamInfo | null = null;
  private labels: Record<string, string> = {};
  lastError: string | null = null;
  lastSync: string | null = null;

  constructor(
    private readonly db: Db,
    private readonly client: LinearClient | null,
    private readonly teamKey: string,
  ) {}

  get configured() {
    return Boolean(this.client && this.teamKey);
  }

  private async ready() {
    if (!this.client || !this.teamKey) throw new Error('Linear is not configured: set LINEAR_API_KEY and LINEAR_TEAM_KEY in .env');
    if (!this.team) {
      this.team = await this.client.team(this.teamKey);
      this.labels = await this.client.ensureLabels(this.team.id, LABELS);
    }
    return { client: this.client, team: this.team, labels: this.labels };
  }

  async status() {
    if (!this.configured) return { configured: false };
    try {
      const { client, team } = await this.ready();
      const me = await client.viewer();
      return { configured: true, connected: true, user: me.name, team: `${team.name} (${team.key})`, lastSync: this.lastSync };
    } catch (e) {
      return { configured: true, connected: false, error: (e as Error).message };
    }
  }

  async syncStories() {
    const { client, team, labels } = await this.ready();
    const cases = getTestCases(this.db, false);
    let n = 0;
    for (const s of getStories(this.db)) {
      const description = [
        s.story,
        '### Acceptance criteria',
        ...s.acceptance.map((a) => `- **${a.id}** ${a.text}`),
        '### Test cases',
        ...cases.filter((c) => c.story_id === s.id).map((c) => `- ${c.id} ${c.title} (${c.automation})`),
        `_Synced from Verity · ${s.epic}_`,
      ].join('\n');
      const input = { title: `[${s.id}] ${s.title}`, description, priority: PRIORITY_TO_LINEAR[s.priority] ?? 3 };
      if (s.linear_id) await client.updateIssue(s.linear_id, input);
      else {
        const issue = await client.createIssue({ ...input, teamId: team.id, labelIds: [labels['User Story'], labels.Verity] });
        this.db.run('UPDATE stories SET linear_id = ?, linear_identifier = ?, linear_url = ? WHERE id = ?', issue.id, issue.identifier, issue.url, s.id);
      }
      n++;
    }
    return n;
  }

  async syncTestCases() {
    const { client, team, labels } = await this.ready();
    const stories = new Map(getStories(this.db).map((s) => [s.id, s]));
    const latest = latestByTestCase(this.db);
    let n = 0;
    for (const c of getTestCases(this.db, false)) {
      const parent = stories.get(c.story_id)?.linear_id;
      const r = latest.get(c.id);
      const description = [
        `**Type:** ${c.type} · **Priority:** ${c.priority} · **Automation:** ${c.automation}`,
        c.preconditions ? `**Preconditions:** ${c.preconditions}` : '',
        '| # | Action | Expected |',
        '|---|---|---|',
        ...c.steps.map((s, i) => `| ${i + 1} | ${s.action.replace(/\|/g, '\\|')} | ${s.expected.replace(/\|/g, '\\|')} |`),
        `**Latest result:** ${r ? `${r.status}${r.runId ? ` (run #${r.runId})` : ''} · ${r.at}` : 'not run yet'}`,
      ]
        .filter(Boolean)
        .join('\n');
      const input = { title: `[${c.id}] ${c.title}`, description, priority: PRIORITY_TO_LINEAR[c.priority] ?? 3 };
      if (c.linear_id) await client.updateIssue(c.linear_id, input);
      else {
        const issue = await client.createIssue({ ...input, teamId: team.id, labelIds: [labels['Test Case'], labels.Verity], ...(parent ? { parentId: parent } : {}) });
        this.db.run('UPDATE test_cases SET linear_id = ?, linear_identifier = ?, linear_url = ? WHERE id = ?', issue.id, issue.identifier, issue.url, c.id);
      }
      n++;
    }
    return n;
  }

  async pushDefect(id: number) {
    const { client, team, labels } = await this.ready();
    const d = this.db.get<Record<string, unknown>>('SELECT * FROM defects WHERE id = ?', id);
    if (!d) throw new Error('Defect not found');
    const state = stateForStatus(team.states, d.status as DefectStatus);
    const input = {
      title: `[${defectKey(id)}] ${d.title}`,
      description: defectDescription(d, config.publicUrl),
      priority: SEVERITY_TO_PRIORITY[String(d.severity)] ?? 3,
      ...(state ? { stateId: state.id } : {}),
    };
    if (d.linear_id) {
      await client.updateIssue(String(d.linear_id), input);
    } else {
      const issue = await client.createIssue({ ...input, teamId: team.id, labelIds: [labels.Bug, labels.Verity] });
      this.db.run('UPDATE defects SET linear_id = ?, linear_identifier = ?, linear_url = ?, linear_state = ? WHERE id = ?', issue.id, issue.identifier, issue.url, state?.name ?? issue.state.name, id);
      addEvent(this.db, id, 'linear', `Created Linear issue ${issue.identifier}`, 'linear');
      const storyIssue = this.db.get<{ linear_id: string | null }>('SELECT linear_id FROM stories WHERE id = ?', d.story_id)?.linear_id;
      if (storyIssue) await client.relate(issue.id, storyIssue).catch(() => undefined);
    }
  }

  async syncDefects() {
    const ids = this.db.all<{ id: number }>('SELECT id FROM defects ORDER BY id').map((r) => r.id);
    for (const id of ids) await this.pushDefect(id);
    return ids.length;
  }

  /** Pulls workflow changes developers made in Linear back into the defect lifecycle. */
  async pull() {
    const { client } = await this.ready();
    const rows = this.db.all<{ id: number; linear_id: string; status: DefectStatus }>('SELECT id, linear_id, status FROM defects WHERE linear_id IS NOT NULL');
    const states = await client.issueStates(rows.map((r) => r.linear_id));
    let changed = 0;
    for (const s of states) {
      const row = rows.find((r) => r.linear_id === s.id);
      if (!row) continue;
      this.db.run('UPDATE defects SET linear_state = ? WHERE id = ?', s.state.name, row.id);
      const next = statusFromLinear(s.state.type, row.status);
      if (next) {
        setStatus(this.db, row.id, next, `${s.identifier} moved to "${s.state.name}" in Linear`, 'linear', false);
        changed++;
      }
    }
    this.lastSync = now();
    return changed;
  }

  async syncAll() {
    const stories = await this.syncStories();
    const testCases = await this.syncTestCases();
    const defects = await this.syncDefects();
    const pulled = await this.pull();
    this.lastSync = now();
    return { stories, testCases, defects, pulled };
  }

  /** Auto-sync hooks: new defects are created in Linear; status changes made here are mirrored and commented. */
  attach() {
    if (!this.configured) return;
    defectBus.on('created', ({ id }: { id: number }) => {
      if (!config.linear.autoSync) return;
      this.pushDefect(id).catch((e) => (this.lastError = (e as Error).message));
    });
    defectBus.on('status', ({ id, from, to, note, actor }: { id: number; from: string; to: DefectStatus; note: string; actor: string }) => {
      if (actor === 'linear') return; // avoid echoing Linear's own change back
      const d = this.db.get<{ linear_id: string | null }>('SELECT linear_id FROM defects WHERE id = ?', id);
      if (!d?.linear_id) return;
      void (async () => {
        const { client, team } = await this.ready();
        const state = stateForStatus(team.states, to);
        if (state) await client.updateIssue(d.linear_id!, { stateId: state.id });
        await client.comment(d.linear_id!, `Verity: **${from} → ${to}** — ${note}`);
        if (state) this.db.run('UPDATE defects SET linear_state = ? WHERE id = ?', state.name, id);
      })().catch((e) => (this.lastError = (e as Error).message));
    });
    setInterval(() => void this.pull().catch((e) => (this.lastError = (e as Error).message)), 120_000).unref();
  }
}

export function createLinearSync(db: Db) {
  const client = config.linear.apiKey ? new LinearClient(config.linear.apiKey) : null;
  return new LinearSync(db, client, config.linear.teamKey);
}
