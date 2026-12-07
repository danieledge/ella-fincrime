import type { FreeTextNotice, StreamEvent } from '@ella/stream-client';
import type { HandleRows, Row } from '@ella/view-registry';
import {
  ApiError,
  type ApiClient,
  type Assessment,
  type EvidenceSnapshot,
  type RespondBody,
  type Connector,
  type SourceStatus,
  type WhoAmI,
  type Workspace,
} from '../types';
import { ALERTS, mockTriage, ruleText } from './alerts';
import { EV, EVIDENCE_TOOLS, mockHandleRows } from './data';
import { MAPPING, createMockDiscovery } from './discovery';
import { createMockExplore, exploreHandleRows } from './explore';
import { createMockKnowledge } from './knowledge';
import { adminWho, isAdmin, isApprover, type WhoFn } from './who';
import { MockInvestigations, mockChallenge, mockConcept, mockGovernance, mockPanel, mockRationale, mockViews } from './extras';
import {
  specComparison,
  specDistribution,
  specGraph,
  specSankey,
  specShared,
  specStats,
  specTimeseries,
  specTransactions,
} from './specs';

export interface MockOptions {
  /** Pause between stream events, in milliseconds. 0 in tests. */
  delayMs?: number;
  /** Who is acting, asked at each call, so a screen can be tried as each role. Default: an administrator. */
  who?: WhoFn;
}

type Body = Record<string, unknown>;

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'));
    const t = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => {
      clearTimeout(t);
      reject(new DOMException('aborted', 'AbortError'));
    });
  });

/** Builds numbered events for one run so the stream looks like the real one. */
class Run {
  private seq: number;
  constructor(
    readonly id: string,
    startSeq = 0,
  ) {
    this.seq = startSeq;
  }
  ev(event: StreamEvent['event'], body: Body): StreamEvent {
    const more = event === 'run_finished' ? { free_text_notice: FT_NONE, ...body } : body;
    return { event, run_id: this.id, seq: this.seq++, ...more } as unknown as StreamEvent;
  }
}

const FT_GATE = { qualified: false, gate_reason: 'no redaction pipeline is configured', instruction_text: 'scrub' as const, pipeline: null };
const FT_NONE: FreeTextNotice = { ...FT_GATE, state: 'none', notices: [] };
const ftWithheld = (source: string, chars: number): FreeTextNotice => ({
  ...FT_GATE,
  state: 'withheld',
  notices: [{ code: 'free_text_withheld', source, chars, occurrences: 1, reason: 'free text withheld: no approved redactor', replaced: null }],
});

const QUERIES = [
  { handle: 'h_flow01', label: 'flows', language: 'sql' as const, text: "SELECT counterparty_from, counterparty_to, SUM(amount_base) AS amount_base\nFROM transactions\nWHERE account_id = 'ACCT_A' AND booked_at BETWEEN '2026-03-01' AND '2026-03-14'\nGROUP BY 1, 2" },
  { handle: 'h_daily01', label: 'daily totals', language: 'sql' as const, text: "SELECT booked_at::date AS day, SUM(CASE WHEN direction = 'CR' THEN amount_base END) AS credits,\n       SUM(CASE WHEN direction = 'DR' THEN amount_base END) AS debits\nFROM transactions\nWHERE account_id = 'ACCT_A' GROUP BY 1 ORDER BY 1" },
];

function scenario(question: string, run: Run, resumed = false): StreamEvent[] {
  const q = question.toLowerCase();
  const out: StreamEvent[] = resumed ? [] : [run.ev('run_started', { kind: 'ask', question })];
  const step = (name: string) => out.push(run.ev('step_started', { step: name }), run.ev('step_finished', { step: name, ok: true }));

  if (/network|shares|share |address|device|link/.test(q)) {
    step('resolve_entities');
    step('traverse');
    out.push(
      run.ev('text_delta', { text: `PERSON_001 shares ADDR_003 with PERSON_007 [${EV.address}]. ` }),
      run.ev('text_delta', { text: `ACCT_F, ACCT_K and ACCT_B all log in from DEV_009 [${EV.device}]. ` }),
      run.ev('text_delta', { text: `ACCT_F and ACCT_K received 45,300 from ACCT_A in the window [${EV.flows}]. ` }),
      run.ev('view_spec', { spec: specGraph() }),
      run.ev('view_spec', { spec: specShared() }),
    );
    out.push(
      run.ev('run_finished', {
        status: 'done',
        answer: { text: 'PERSON_001 and PERSON_007 share an address, and three accounts share one device.', figures: [] },
        handles: ['h_net1n', 'h_net1e', 'h_net1t'],
        assumptions: ['Two hops from PERSON_001, all relationship types.'],
        assumption: false,
        followups: ['List the shared devices', 'Compare PERSON_001 and PERSON_007', 'Show the flows into ACCT_A'],
        queries: [{ handle: 'h_net1n', label: 'network', language: 'sql', text: "SELECT * FROM links WHERE source = 'PERSON_001' OR target = 'PERSON_001' -- two hops, all link types" }],
        concepts: [],
        free_text_notice: ftWithheld('rows.description', 212),
        evidence: [{ handle: 'h_net1n', evidence_id: EV.network, row_count: 14 }],
      }),
    );
    return out;
  }

  if (/compare|peer|distribution|turnover|segment/.test(q)) {
    step('resolve_entities');
    step('compare_to_baseline');
    out.push(
      run.ev('text_delta', { text: `ACCT_A received 48,200 in March, well above the segment [${EV.daily}]. ` }),
      run.ev('text_delta', { text: `PERSON_001 has a higher risk rating and an older KYC refresh than PERSON_007 [${EV.kyc}]. ` }),
      run.ev('view_spec', { spec: specDistribution() }),
      run.ev('view_spec', { spec: specComparison() }),
      run.ev('run_finished', {
        status: 'done',
        answer: { text: 'ACCT_A is far above its segment and the peer group.', figures: [] },
        handles: ['h_dist01', 'h_dist02'],
        assumptions: ['Segment means accounts with the same customer segment code.', 'Peers are all personal and business accounts, March only.'],
        assumption: false,
        followups: ['Show the flows through ACCT_A', 'Who else shares an address with PERSON_001?'],
        concepts: [],
        evidence: [{ handle: 'h_dist01', evidence_id: EV.daily, row_count: 37 }],
        queries: [{ handle: 'h_dist01', label: 'peer totals', language: 'sql', text: "SELECT account, SUM(amount_base) AS monthly_credits\nFROM transactions WHERE direction = 'CR' AND booked_at >= '2026-03-01' GROUP BY 1" }],
      }),
    );
    return out;
  }

  // Default: flows through the subject account.
  step('resolve_entities');
  step('search_transactions');
  step('choose_views');
  out.push(
    run.ev('text_delta', { text: `ACCT_A received six credits totalling 48,200 between 3 and 12 March [${EV.daily}]. ` }),
    run.ev('text_delta', { text: `94% of that left within 24 hours, to ACCT_F and ACCT_K [${EV.flows}]. ` }),
    run.ev('text_delta', { text: `The same account moved 6,100 in the 14 days before [${EV.daily}]. ` }),
    run.ev('view_spec', { spec: specStats() }),
    run.ev('view_spec', { spec: specSankey() }),
    run.ev('view_spec', { spec: specTimeseries() }),
    run.ev('view_spec', { spec: specTransactions() }),
    run.ev('run_finished', {
      status: 'done',
      answer: { text: 'ACCT_A passed on 94% of its credits within a day.', figures: [] },
      handles: ['h_flow01', 'h_daily01', 'h_tx01'],
      assumptions: ['Window is 1 to 14 March 2026, the alert window.', 'Amounts are in the base currency.'],
      assumption: false,
      concepts: resumed ? [{ concept_id: 'high_risk_customer', scope: 'shared', version: 2 }] : [],
      evidence: [
        { handle: 'h_flow01', evidence_id: EV.flows, row_count: 13 },
        { handle: 'h_daily01', evidence_id: EV.daily, row_count: 14 },
      ],
      followups: ['Who else shares an address with PERSON_001?', 'Compare ACCT_A with its peer group', 'Show only credits above 9,000'],
      queries: QUERIES,
    }),
  );
  return out;
}

const GOLD = [
  { id: 'shared:high_risk_customer@2', concept_id: 'high_risk_customer', version: 2, scope: 'shared' as const, status: 'approved', basis: 'approved', label: 'High-risk customer', definition_text: 'Customers whose source risk rating is High.', count: 41 },
  { id: 'shared:high_risk_jurisdiction@1', concept_id: 'high_risk_jurisdiction', version: 1, scope: 'shared' as const, status: 'approved', basis: 'approved', label: 'High-risk jurisdiction', definition_text: 'Counterparties in a country on the high-risk list.', count: 17 },
];

function ambiguity(question: string, run: Run): StreamEvent[] {
  const prompt = "'high-risk' could mean more than one thing. Which one do you mean?";
  return [
    run.ev('run_started', { kind: 'ask', question }),
    run.ev('step_started', { step: 'resolve_terms' }),
    run.ev('ambiguity', { term: 'high-risk', allow_assumption: true, candidates: GOLD }),
    run.ev('interrupt', {
      interrupt_id: 'int_mock0001',
      kind: 'choose_concept',
      term: 'high-risk',
      prompt,
      reason: 'several',
      options: GOLD,
      allow_assumption: true,
      preview: null,
    }),
    run.ev('run_finished', { status: 'waiting', answer: null, handles: [], assumptions: [], assumption: false, followups: [], queries: [], evidence: [], concepts: [] }),
  ];
}

function undefinedTerm(question: string, run: Run): StreamEvent[] {
  const prompt = "I have no definition for 'wholesale'. Tell me what it means, or say to proceed without it.";
  return [
    run.ev('run_started', { kind: 'ask', question }),
    run.ev('step_started', { step: 'resolve_terms' }),
    run.ev('ambiguity', { term: 'wholesale', allow_assumption: false, candidates: [] }),
    run.ev('interrupt', { interrupt_id: 'int_mock0002', kind: 'define_concept', term: 'wholesale', prompt, reason: 'none', options: [], allow_assumption: false, preview: null }),
    run.ev('run_finished', { status: 'waiting', answer: null, handles: [], assumptions: [], assumption: false, followups: [], queries: [], evidence: [], concepts: [] }),
  ];
}

const src = (id: string, datasets: string[], extra: Partial<SourceStatus> = {}): SourceStatus => ({
  id,
  state: 'ok',
  write_access: false,
  verified: true,
  banner: '',
  acknowledged_by: null,
  acknowledged_at: null,
  expires_at: null,
  grant_count: 0,
  fingerprint: null,
  datasets,
  connector_class: 'sql',
  classification: 'synthetic',
  ...extra,
});

/** The grants the mock write-capable source reports, as the connector wrote them. */
const GRANTS = ['DELETE on screening.watchlist', 'INSERT on screening.watchlist', 'UPDATE on screening.watchlist'];
const MASKED_GRANTS = [
  { privilege: 'DELETE', object: 'sc*****.wa*****' },
  { privilege: 'INSERT', object: 'sc*****.wa*****' },
  { privilege: 'UPDATE', object: 'sc*****.wa*****' },
];
const FINGERPRINT = 'a41c9e07d2b35f68c1e0a7b94d3f2e86';
const MOCK_NOW = Date.parse('2026-03-14T10:42:00+00:00');

const SOURCES: SourceStatus[] = [
  src('payments-store', ['transactions', 'accounts']),
  src('tm-alert-feed', ['alerts'], { connector_class: 'file-drop' }),
  src('kyc-store', ['customers']),
  src('screening-index', ['watchlist'], {
    connector_class: 'search-index',
    state: 'acknowledged',
    write_access: true,
    banner: 'account has write access, acknowledged by an administrator on 2026-03-01',
    acknowledged_by: 'admin',
    acknowledged_at: '2026-03-01T09:00:00+00:00',
    expires_at: '2026-05-30T09:00:00+00:00',
    fingerprint: FINGERPRINT,
    grant_count: 3,
  }),
];

const NEIGHBOUR_NODES = [
  { id: 'ORG_099', label: 'ORG_099', type: 'org' },
  { id: 'ACCT_Z', label: 'ACCT_Z', type: 'account' },
];

/** What the mock evidence viewer shows: a few masked rows per evidence item. */
function evidenceRows(id: string): { columns: string[]; rows: Row[] } {
  const rows: Row[] = [
    { account_id: 'ACCT_A', amount: 9800, direction: 'credit', counterparty_id: 'MERCHANT_204' },
    { account_id: 'ACCT_A', amount: 8400, direction: 'credit', counterparty_id: 'MERCHANT_31' },
    { account_id: 'ACCT_A', amount: 7900, direction: 'debit', counterparty_id: 'ORG_014' },
  ];
  return { columns: Object.keys(rows[0] as Row), rows: id === EV.screening ? [] : rows };
}

export function createMockClient(opts: MockOptions = {}): ApiClient {
  const delay = opts.delayMs ?? 120;
  const who: WhoFn = opts.who ?? adminWho;
  // Per client, so an acknowledgement made on one screen shows on the others and a fresh page starts clean.
  const sources: SourceStatus[] = SOURCES.map((s) => ({ ...s }));
  const reasons = new Map<string, string>([['screening-index', 'Legacy service account; the owner is rotating it next quarter.']]);
  /** Administrators also get the privilege list, masked and unmasked, and the reason. Everyone else gets the count. */
  const seen = (s: SourceStatus): SourceStatus => {
    if (!s.write_access) return { ...s };
    return isAdmin(who()) ? { ...s, privileges: GRANTS, grants: MASKED_GRANTS, reason: reasons.get(s.id) ?? null } : { ...s };
  };
  const denied = () => new ApiError('Your role does not allow this.', 403);
  let n = 0;
  const pending = new Map<string, { question: string; nextSeq: number }>(); // runs waiting on a reply
  const ran = new Set<string>();
  const assessed = new Map<string, Assessment>();
  const outcomes = new Map<string, NonNullable<Workspace['feedback']>>();
  const notes = new Map<string, { text: string; recorded_at: string }[]>();
  const extra = new Map<string, HandleRows>();
  let expanded = 0;
  const stamp = () => new Date(0).toISOString();
  const invs = new MockInvestigations();
  const concepts = new Map<string, number>();

  async function* play(events: StreamEvent[], signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    for (const e of events) {
      if (delay > 0) await sleep(e.event === 'text_delta' || e.event === 'view_spec' ? delay * 2 : delay, signal);
      else if (signal?.aborted) throw new DOMException('aborted', 'AbortError');
      yield e;
    }
  }

  /** Same rules as the server: the recommendation is withheld until a view has been recorded. */
  function workspace(alertId: string): Workspace {
    const alert = ALERTS.find((a) => a.alert_id === alertId);
    if (!alert) throw new ApiError('alert not found', 404);
    const t = ran.has(alertId) ? mockTriage(alertId) : null;
    const a = assessed.get(alertId) ?? null;
    return {
      alert: {
        alert_id: alertId,
        scenario: alert.scenario,
        rule_text: ruleText(alert.scenario),
        status: alert.status,
        score: alert.score,
        created_date: alert.created_date,
        window_start: alert.window_start,
        window_end: alert.window_end,
        customer: alert.customer_id,
        account: alert.account_id,
      },
      explain: [ruleText(alert.scenario), ...(t?.claims.filter((c) => c.polarity === 'neutral').map((c) => c.text) ?? [])],
      run: t ? { run_id: t.run_id, created_at: stamp(), status: t.status, model_id: 'mock-model', prompt_version: 'p0' } : null,
      evidence: t?.evidence ?? [],
      claims: t?.claims ?? [],
      indicator_hits: t?.indicator_hits ?? [],
      not_evaluated: t?.not_evaluated ?? [],
      coverage: t?.coverage ?? {},
      assessment: a,
      revealed: a !== null,
      recommendation: a && t ? t.recommendation : null,
      feedback: a ? (outcomes.get(alertId) ?? null) : null,
      notes: notes.get(alertId) ?? [],
      free_text_notice: t ? ftWithheld('alert.narrative', 135) : { ...FT_NONE },
    };
  }

  return {
    mode: 'mock',
    ...createMockExplore(who, (signal) => (delay > 0 ? sleep(delay, signal) : Promise.resolve())),
    ask(question, o) {
      const signal = o?.signal;
      const run = new Run(`run_mock_${String(++n).padStart(3, '0')}`);
      if (/wholesale/i.test(question)) {
        const events = undefinedTerm(question, run);
        pending.set(run.id, { question, nextSeq: events.length });
        return play(events, signal);
      }
      if (/high[- ]risk/i.test(question)) {
        const events = ambiguity(question, run);
        pending.set(run.id, { question, nextSeq: events.length });
        return play(events, signal);
      }
      return play(scenario(question, run), signal);
    },
    respond(runId: string, body: RespondBody, signal) {
      const p = pending.get(runId);
      if (!p) {
        return play([{ event: 'error', run_id: runId, seq: 0, message: 'This run is not waiting for a reply.' } as StreamEvent], signal);
      }
      pending.delete(runId);
      // The same run carries on: sequence numbers continue after the paused part.
      const run = new Run(runId, p.nextSeq);
      const taught = body.choice === 'define' ? String((body.definition as { label?: string } | undefined)?.label ?? 'wholesale') : null;
      const label = taught ?? (body.choice.includes('high_risk_jurisdiction') ? 'High-risk jurisdiction' : 'High-risk customer');
      const events = [
        run.ev('text_delta', { text: `Using "${label}" as ${taught ? 'your personal draft definition. ' : 'the meaning of high-risk. '}` }),
        ...scenario('flows through ACCT_A', run, true),
      ];
      return play(events, signal);
    },
    async rows(handle, o) {
      if (delay > 0) await sleep(Math.min(delay, 80), o?.signal);
      const r = extra.get(handle) ?? exploreHandleRows(handle) ?? mockHandleRows(handle, o?.limit);
      if (!r) throw new ApiError(`Handle ${handle} was not found.`, 404);
      return r;
    },
    async alerts() {
      return ALERTS;
    },
    async workspace(alertId) {
      return workspace(alertId);
    },
    async runTriage(alertId) {
      if (!ALERTS.some((a) => a.alert_id === alertId)) throw new ApiError('alert not found', 404);
      ran.add(alertId);
      return workspace(alertId);
    },
    async assess(alertId, body) {
      if (!ran.has(alertId)) throw new ApiError('run not found', 404);
      if (assessed.has(alertId)) throw new ApiError('you have already recorded a view on this run', 409);
      if (body.view !== 'NOT_SURE' && body.reason.trim().length < 3) throw new ApiError('give a short reason for your view', 422);
      assessed.set(alertId, { view: body.view, reason: body.reason.trim(), recorded_at: stamp() });
      return workspace(alertId);
    },
    async feedback(alertId, body) {
      const a = assessed.get(alertId);
      const t = mockTriage(alertId);
      if (!a || !t) throw new ApiError('record your own view before giving feedback', 409);
      const agrees = a.view === t.recommendation.disposition;
      if (agrees && !(body.reviewed_evidence_ids?.length || body.independent_review)) {
        throw new ApiError('agreeing needs at least one reviewed item, or an independent review', 422);
      }
      if (!agrees && !body.differs_because) throw new ApiError('say why your view differs', 422);
      outcomes.set(alertId, {
        agrees,
        differs_because: agrees ? null : (body.differs_because ?? null),
        reviewed_evidence_ids: body.reviewed_evidence_ids ?? [],
        independent_review: body.independent_review ?? false,
        final_disposition: body.final_disposition ?? null,
        recorded_at: stamp(),
      });
      return workspace(alertId);
    },
    async note(alertId, text) {
      notes.set(alertId, [...(notes.get(alertId) ?? []), { text, recorded_at: stamp() }]);
      return workspace(alertId);
    },
    async evidence(id, o): Promise<EvidenceSnapshot> {
      const tool = EVIDENCE_TOOLS[id];
      if (!tool) throw new ApiError('evidence not found', 404);
      const { columns, rows } = evidenceRows(id);
      return {
        evidence_id: id,
        run_id: 'run_mock',
        tool: tool.tool,
        connector: tool.connector,
        content_hash: id.slice(3).padEnd(64, '0'),
        intact: true,
        row_count: tool.rows,
        truncated: false,
        offset: o?.offset ?? 0,
        limit: o?.limit ?? 50,
        columns,
        rows,
        view: 'masked',
      };
    },
    async status() {
      return {
        read_only: true,
        advisory: true,
        as_of: '2026-03-14 10:42',
        model: { id: 'mock-model', tier: 'scripted' },
        masking: { default: 'masked', raw_allowed: false },
        free_text: {
          qualified: false,
          reason: FT_GATE.gate_reason,
          instruction_text: 'scrub',
          pipeline: null,
          gate: { min_recall: { NAME: 0.95 }, min_samples: 300, bound: 'wilson_lower', instruction_text: 'scrub' },
          components: [],
        },
        connectors: sources.map(seen),
        attention: sources.filter((c) => c.state !== 'ok').map((c) => `${c.id}: ${c.banner}`),
      };
    },
    async whoami(): Promise<WhoAmI> {
      const w = who();
      return { subject: w.subject, roles: w.roles, is_admin: isAdmin(w), is_approver: isApprover(w), ack_default_days: 90, ack_max_days: 365 };
    },
    async acknowledgePrivilege(cid, input): Promise<Connector> {
      if (!isAdmin(who())) throw denied();
      const s = sources.find((x) => x.id === cid);
      if (!s) throw new ApiError('connector not found', 404);
      if (!s.write_access) throw new ApiError('the account has no write access; nothing to acknowledge', 409);
      if (input.reason.trim().length < 3) throw new ApiError('give a reason of at least three characters', 422);
      const days = input.ttl_days ?? 90;
      if (days < 1 || days > 365) throw new ApiError('the expiry is between 1 and 365 days', 422);
      if ([...input.privileges].sort().join('\n') !== [...GRANTS].sort().join('\n')) throw new ApiError('privileges differ from the current finding', 409);
      Object.assign(s, {
        state: 'acknowledged',
        acknowledged_by: who().subject,
        acknowledged_at: new Date(MOCK_NOW).toISOString(),
        expires_at: new Date(MOCK_NOW + days * 86_400_000).toISOString(),
        banner: 'account has write access',
      });
      reasons.set(cid, input.reason.trim());
      return seen(s);
    },
    async revokePrivilege(cid, reason): Promise<Connector> {
      if (!isAdmin(who())) throw denied();
      const s = sources.find((x) => x.id === cid);
      if (!s) throw new ApiError('connector not found', 404);
      if (s.state !== 'acknowledged') throw new ApiError('there is no acknowledgement to revoke', 409);
      if (reason.trim().length < 3) throw new ApiError('give a reason of at least three characters', 422);
      Object.assign(s, { state: 'blocked', acknowledged_by: null, acknowledged_at: null, expires_at: null, banner: 'account has write access and is not acknowledged' });
      reasons.delete(cid);
      return seen(s);
    },
    async mapping() {
      return MAPPING;
    },
    async neighbours(edges, node) {
      if (!mockHandleRows(edges) && !extra.has(edges)) throw new ApiError('handle not found or expired', 404);
      const k = ++expanded;
      const nodes = `h_xn${k}`;
      const edgeHandle = `h_xe${k}`;
      const edgeRows: Row[] = NEIGHBOUR_NODES.map((m) => ({ source: node, target: m.id, type: 'pays', amount: 1200 * k }));
      extra.set(nodes, { handle: nodes, columns: [{ field: 'id' }, { field: 'label' }, { field: 'type' }], rows: NEIGHBOUR_NODES, rowCount: 2 });
      extra.set(edgeHandle, { handle: edgeHandle, columns: [{ field: 'source' }, { field: 'target' }, { field: 'type' }], rows: edgeRows, rowCount: 2 });
      return { nodes, edges: edgeHandle, node_count: 2, edge_count: 2, evidence_id: EV.network };
    },
    async views(alertId) {
      if (!ran.has(alertId)) throw new ApiError('the assistant has not run on this alert yet', 404);
      return mockViews(alertId);
    },
    async panel(alertId) {
      if (!ran.has(alertId)) throw new ApiError('the assistant has not run on this alert yet', 404);
      if (!assessed.has(alertId)) throw new ApiError('record your own view first; the assistant view is held back', 409);
      return mockPanel(alertId);
    },
    async challenge(alertId) {
      if (!ran.has(alertId)) throw new ApiError('run not found', 404);
      if (!assessed.has(alertId)) throw new ApiError('record your own view first; the assistant view is held back', 409);
      return mockChallenge(alertId);
    },
    async replay(runId) {
      return { run_id: runId, match: true, output_sha256: 'mock'.padEnd(64, '0') };
    },
    async rationale(alertId) {
      if (!ALERTS.some((a) => a.alert_id === alertId)) throw new ApiError('alert not found', 404);
      const a = assessed.get(alertId);
      return mockRationale(alertId, ran.has(alertId) && a ? { view: a.view, reason: a.reason } : null, Boolean(a));
    },
    async promote(alertId) {
      if (!ran.has(alertId)) throw new ApiError('the assistant has not run on this alert yet', 404);
      const have = invs.forAlert(alertId);
      if (have) return { created: false, investigation: invs.detail(have) };
      const alert = ALERTS.find((x) => x.alert_id === alertId);
      const inv = invs.create(`Alert ${alertId}: ${alert?.scenario ?? ''}`, alertId);
      for (const e of mockTriage(alertId)?.evidence ?? []) invs.pin(inv.investigation_id, { kind: 'evidence', evidence_id: e.evidence_id }, 'alert triage');
      for (const v of mockViews(alertId).views) if (v.spec) invs.pin(inv.investigation_id, { kind: 'widget', spec: v.spec }, 'alert triage');
      return { created: true, investigation: invs.detail(inv.investigation_id) };
    },
    async investigations() {
      return invs.list();
    },
    async investigation(id) {
      return invs.detail(id);
    },
    async createInvestigation(title) {
      return invs.create(title.trim());
    },
    async pin(id, body) {
      return invs.pin(id, body);
    },
    async unpin(id, itemId) {
      return invs.unpin(id, itemId);
    },
    async moveItem(id, itemId, direction) {
      return invs.move(id, itemId, direction);
    },
    async annotate(id, text, itemId) {
      return invs.annotate(id, text, itemId);
    },
    async exportNarrative(id) {
      return invs.export(id);
    },
    async governance() {
      const rec = [...ran].map((a) => mockTriage(a)).filter((t) => t !== null);
      const over = [...assessed].filter(([a, v]) => v.view !== mockTriage(a)?.recommendation.disposition).length;
      return mockGovernance(assessed.size, over, rec.length);
    },
    async previewConcept(d) {
      if (!d.label.trim() || Object.keys(d.expr).length === 0) throw new ApiError('the definition is not usable', 422);
      return { count: 12, text: `${d.entity} where the condition holds`, params: {}, tests: [] };
    },
    async saveConceptDraft(d) {
      const v = (concepts.get(d.id) ?? 0) + 1;
      concepts.set(d.id, v);
      return mockConcept(d, v);
    },
    async submitForSharing(id, version, owner) {
      if (!owner.trim()) throw new ApiError('a shared concept needs an owner (a group, not a person)', 422);
      return mockConcept({ id, label: id, entity: 'customers', synonyms: [], description: '', expr: {} }, version + 1, 'shared', 'in_review');
    },
    async concept(id) {
      return { id, entity: 'customers', label: 'wholesale customer', synonyms: ['wholesale'], description: '', expr: { in: { field: 'segment_code', values: ['W1'] } }, version: concepts.get(id) ?? 1, status: 'draft' };
    },
    async fieldsByEntity() {
      return { customers: ['customer_id', 'segment_code', 'risk_rating', 'country'], transactions: ['amount', 'channel', 'counterparty_country', 'direction'], accounts: ['account_id', 'status'] };
    },
    ...createMockDiscovery(who),
    ...createMockKnowledge(),
  };
}
