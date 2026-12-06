import { ALERTS, mockTriage, ruleText, type MockTriage } from './alerts';
import { EVIDENCE_TOOLS } from './data';
import { specGraph, specSankey, specTimeseries, specTransactions } from './specs';
import {
  ApiError,
  type ChallengeResult,
  type ClaimCheck,
  type ConceptDraft,
  type ConceptRecord,
  type GovernanceSummary,
  type IndicatorStatus,
  type InvAnnotation,
  type InvItem,
  type InvPin,
  type InvSummary,
  type Investigation,
  type NarrativeExport,
  type RecommendationPanel,
  type TraceStep,
  type TriageViews,
} from '../types';

const STAMP = '2026-03-14T10:42:00+00:00';
const stampNow = () => new Date(0).toISOString().replace('.000Z', '+00:00');

const INDICATORS: [string, string][] = [
  ['IND-STRUCT-01', 'Repeated cash deposits just under the reporting threshold'],
  ['IND-PASS-01', 'Funds moved out soon after they came in'],
  ['IND-GEO-01', 'Payments to high-risk jurisdictions'],
  ['IND-WATCH-01', 'Counterparty matches the watchlist'],
  ['IND-TURNOVER-01', 'Turnover well above what the customer declared'],
  ['IND-KYC-01', 'Turnover in line with what the customer declared'],
  ['IND-BASE-01', 'The same pattern was already running before the window'],
];

const OPPOSITE: Record<string, string> = {
  ESCALATE: 'CLOSE_FALSE_POSITIVE',
  SAR_CONSIDERATION: 'CLOSE_FALSE_POSITIVE',
  CLOSE_FALSE_POSITIVE: 'ESCALATE',
  REQUEST_INFORMATION: 'ESCALATE',
  INSUFFICIENT_EVIDENCE: 'ESCALATE',
};

export function mockViews(alertId: string): TriageViews {
  const alert = ALERTS.find((a) => a.alert_id === alertId);
  const t = mockTriage(alertId);
  if (!alert || !t) throw new ApiError('alert not found', 404);
  return {
    alert_id: alertId,
    run_id: t.run_id,
    views: [
      { id: 'flows', label: 'Flows', spec: specSankey(alert.account_id), empty_reason: null },
      { id: 'timeline', label: 'Timeline', spec: specTimeseries(alert.account_id), empty_reason: null },
      { id: 'network', label: 'Network', spec: specGraph(), empty_reason: null },
      { id: 'records', label: 'Records', spec: specTransactions(alert.account_id), empty_reason: null },
    ],
    documents: { connected: false, note: 'No document source is connected. Documents such as statements, ID files or adverse media would appear here once a source is connected and approved. Nothing is shown in its place.' },
  };
}

function claimChecks(t: MockTriage): ClaimCheck[] {
  return t.claims.map((c) => ({
    claim_id: c.id,
    text: c.text,
    polarity: c.polarity,
    verification: c.verification,
    reason: c.reason,
    evidence_ids: c.evidence_ids,
    struck: c.verification !== 'verified',
  }));
}

export function mockPanel(alertId: string, version = 1): RecommendationPanel {
  const t = mockTriage(alertId);
  if (!t) throw new ApiError('alert not found', 404);
  const r = t.recommendation;
  const met = new Map(t.indicator_hits.map((h) => [h.indicator_id, h]));
  const indicators: IndicatorStatus[] = INDICATORS.map(([id, title]) => {
    const h = met.get(id);
    if (h) return { indicator_id: id, title, status: 'met', polarity: h.polarity, strength: h.strength, detail: 'Met.', evidence_ids: h.evidence_ids };
    if (t.not_evaluated.includes(id)) return { indicator_id: id, title, status: 'could_not_evaluate', polarity: null, strength: null, detail: 'The evidence it needs was not obtained, so it was not evaluated.', evidence_ids: [] };
    return { indicator_id: id, title, status: 'not_met', polarity: null, strength: null, detail: 'Evaluated on the evidence gathered and did not fire.', evidence_ids: [] };
  });
  const reasons = r.confidence?.reasons ?? [];
  const steps: TraceStep[] = [
    { step: 'load_alert', label: 'Load the alert', tools: ['get_alert'], evidence_ids: t.evidence.filter((e) => e.tool.startsWith('alerts')).map((e) => e.evidence_id), detail: 'Read the alert from the monitoring feed.' },
    { step: 'gather_evidence', label: 'Gather evidence', tools: t.evidence.filter((e) => !e.tool.startsWith('alerts')).map((e) => e.tool), evidence_ids: t.evidence.filter((e) => !e.tool.startsWith('alerts')).map((e) => e.evidence_id), detail: 'Read-only lookups. Each result is stored with a hash.' },
    { step: 'compute_indicators', label: 'Evaluate indicators', tools: [], evidence_ids: [...new Set(t.indicator_hits.flatMap((h) => h.evidence_ids))], detail: `Plain code, no model. ${t.indicator_hits.length} met, ${INDICATORS.length - t.indicator_hits.length - t.not_evaluated.length} not met, ${t.not_evaluated.length} could not be evaluated.` },
    { step: 'draft_recommendation', label: 'Draft the recommendation', tools: [], evidence_ids: [], detail: 'Model mock-model, prompt p0. It sees tokens, never real names. 1 draft.' },
    { step: 'check_citations', label: 'Check every claim against its evidence', tools: [], evidence_ids: [...new Set(t.claims.flatMap((c) => c.evidence_ids))], detail: `round 1: ${t.claims.length} claims, ${t.claims.filter((c) => c.verification === 'verified').length} verified, ${t.claims.filter((c) => c.verification !== 'verified').length} failed` },
    { step: 'finalise', label: 'Apply the policy floor and issue', tools: [], evidence_ids: [], detail: `Proposed ${r.proposed_disposition}, issued ${r.disposition}.` },
  ];
  const band = r.confidence?.band ?? 'high';
  return {
    alert_id: alertId,
    run_id: t.run_id,
    evidence_reviewed: t.evidence.length,
    gaps: r.gaps,
    confidence: {
      band,
      reasons: reasons.length ? reasons : ['Every required source answered and every claim passed the citation check.'],
      would_be_higher_if: band === 'high' ? [] : reasons.map((x) => `The reason is resolved: ${x.replace(/\.$/, '').toLowerCase()}.`),
      calibrated: false,
      basis: 'Counted from the reasons above: none is high, one is moderate, two or more is low. This is a first draft and has not been checked against outcomes.',
    },
    indicators,
    human_checks: [...r.gaps.map((g) => `Look into this gap yourself: ${g}`), 'Confirm the key facts in the source system before acting. ELLA cannot see the case system.'],
    disposition: r.disposition as RecommendationPanel['disposition'],
    proposed_disposition: r.proposed_disposition as RecommendationPanel['proposed_disposition'],
    floor_applied: r.floor_applied,
    needs_human: r.needs_human,
    steps,
    claims: claimChecks(t),
    run: {
      version,
      run_id: t.run_id,
      created_at: STAMP,
      model_id: 'mock-model',
      model_tier: 'scripted',
      prompt_version: 'p0',
      rubric_version: 'r0',
      indicator_pack_version: 'ind-pack/0.1.0',
      graph_version: 'g0',
    },
  };
}

export function mockChallenge(alertId: string): ChallengeResult {
  const t = mockTriage(alertId);
  if (!t) throw new ApiError('alert not found', 404);
  const original = t.recommendation.disposition;
  const proposed = OPPOSITE[original] ?? 'ESCALATE';
  const against = original === 'ESCALATE' || original === 'SAR_CONSIDERATION';
  const side = t.claims.filter((c) => (against ? c.polarity === 'mitigates' : c.polarity === 'supports_suspicion'));
  return {
    alert_id: alertId,
    run_id: t.run_id,
    argued_against: original as ChallengeResult['argued_against'],
    challenge: {
      disposition: proposed as ChallengeResult['challenge']['disposition'],
      proposed_disposition: proposed as ChallengeResult['challenge']['proposed_disposition'],
      floor_applied: [],
      needs_human: false,
      gaps: [],
      claims: claimChecks({ ...t, claims: side.length ? side : t.claims.slice(0, 1) }),
      model_id: 'mock-model',
      prompt_version: 'challenge-p0',
    },
    note: `This pass argued against ${original} from the same evidence. It proposed ${proposed} and ended at ${proposed}. It can rearrange the evidence; it cannot add to it.`,
    wrote_nothing: true,
  };
}

export function mockRationale(alertId: string, revealed: { view: string; reason: string } | null, showRec: boolean) {
  const t = mockTriage(alertId);
  const a = ALERTS.find((x) => x.alert_id === alertId);
  if (!t || !a) throw new ApiError('alert not found', 404);
  const lines = [
    `ELLA rationale for alert ${alertId}. Advisory draft, not a decision. Nothing was sent to any system.`,
    `Rule: ${a.scenario}. ${ruleText(a.scenario)}`,
    `Window ${a.window_start} to ${a.window_end}, score ${a.score.toFixed(2)}. Subject ${a.customer_id}, account ${a.account_id} (tokens).`,
  ];
  const cited = new Set<string>();
  for (const [title, pol] of [['Supports suspicion', 'supports_suspicion'], ['Mitigates', 'mitigates']] as const) {
    const sel = t.claims.filter((c) => c.polarity === pol);
    lines.push(`${title}:${sel.length ? '' : ' none found.'}`);
    for (const c of sel) {
      lines.push(`- ${c.text} [${c.evidence_ids.join(', ')}]`);
      c.evidence_ids.forEach((e) => cited.add(e));
    }
  }
  if (revealed) lines.push(`Analyst view: ${revealed.view}. Reason: ${revealed.reason}`);
  if (revealed && showRec) lines.push(`Assistant suggestion: ${t.recommendation.disposition}, confidence ${t.recommendation.confidence?.band ?? 'high'} (not calibrated).`);
  lines.push('Evidence:');
  for (const e of t.evidence) lines.push(`- ${e.evidence_id} ${e.tool}, ${e.row_count} rows, hash ${e.content_hash.slice(0, 12)}`);
  const text = lines.join('\n') + '\n';
  return { alert_id: alertId, text, sha256: 'mock'.padEnd(64, '0'), evidence_ids: [...cited].sort(), includes_recommendation: Boolean(revealed && showRec) };
}

// ---- investigations -------------------------------------------------------------------------
const PHRASES = ['suspicious activity report', 'sar filed', 'we have reported', 'reported to the authorities', 'tipping off', 'do not tell'];

export class MockInvestigations {
  private invs = new Map<string, { id: string; title: string; alert_id: string | null; created_at: string; items: InvItem[]; notes: InvAnnotation[] }>();
  private next = 1;
  private itemSeq = 1;
  private noteSeq = 1;

  private get(id: string) {
    const v = this.invs.get(id);
    if (!v) throw new ApiError('investigation not found', 404);
    return v;
  }

  private shape(id: string): Investigation {
    const v = this.get(id);
    const items = v.items.map((x, i) => ({ ...x, position: i + 1 }));
    return {
      investigation_id: v.id,
      title: v.title,
      alert_id: v.alert_id,
      created_at: v.created_at,
      owner: 'mock',
      items: items.length,
      annotations: v.notes.length,
      item_list: items,
      annotation_list: v.notes,
    };
  }

  list(): InvSummary[] {
    return [...this.invs.values()].reverse().map((v) => ({ investigation_id: v.id, title: v.title, alert_id: v.alert_id, created_at: v.created_at, items: v.items.length, annotations: v.notes.length }));
  }

  create(title: string, alertId: string | null = null): Investigation {
    const id = `INV-mock${String(this.next++).padStart(4, '0')}`;
    this.invs.set(id, { id, title, alert_id: alertId, created_at: STAMP, items: [], notes: [] });
    return this.shape(id);
  }

  forAlert(alertId: string): string | null {
    return [...this.invs.values()].find((v) => v.alert_id === alertId)?.id ?? null;
  }

  detail(id: string) {
    return this.shape(id);
  }

  pin(id: string, body: InvPin, source = 'pinned'): Investigation {
    const v = this.get(id);
    if (body.kind === 'evidence') {
      const e = body.evidence_id ? EVIDENCE_TOOLS[body.evidence_id] : undefined;
      if (!body.evidence_id || !e) throw new ApiError('evidence not found', 404);
      if (v.items.some((x) => x.evidence_id === body.evidence_id)) throw new ApiError('that item is already on the board', 409);
      v.items.push({ item_id: this.itemSeq++, kind: 'evidence', position: 0, title: e.tool, evidence_id: body.evidence_id, spec: null, tool: e.tool, row_count: e.rows, content_hash: body.evidence_id.slice(3).padEnd(64, '0'), source, added_by: 'mock', added_at: STAMP });
    } else {
      const spec = body.spec as { id?: string; title?: string } | undefined;
      if (!spec || typeof spec.id !== 'string') throw new ApiError('the view spec is not valid', 422);
      if (v.items.some((x) => (x.spec as { id?: string } | null)?.id === spec.id)) throw new ApiError('that item is already on the board', 409);
      v.items.push({ item_id: this.itemSeq++, kind: 'widget', position: 0, title: body.title ?? spec.title ?? 'View', evidence_id: null, spec: body.spec ?? null, tool: null, row_count: null, content_hash: null, source, added_by: 'mock', added_at: STAMP });
    }
    return this.shape(id);
  }

  unpin(id: string, itemId: number): Investigation {
    const v = this.get(id);
    if (!v.items.some((x) => x.item_id === itemId)) throw new ApiError('item not found', 404);
    v.items = v.items.filter((x) => x.item_id !== itemId);
    return this.shape(id);
  }

  move(id: string, itemId: number, dir: 'up' | 'down'): Investigation {
    const v = this.get(id);
    const at = v.items.findIndex((x) => x.item_id === itemId);
    if (at < 0) throw new ApiError('item not found', 404);
    const to = dir === 'up' ? at - 1 : at + 1;
    if (to >= 0 && to < v.items.length) {
      const a = v.items[at] as InvItem;
      v.items[at] = v.items[to] as InvItem;
      v.items[to] = a;
    }
    return this.shape(id);
  }

  annotate(id: string, text: string, itemId?: number | null): Investigation {
    const v = this.get(id);
    if (itemId != null && !v.items.some((x) => x.item_id === itemId)) throw new ApiError('item not found', 404);
    v.notes.push({ annotation_id: this.noteSeq++, item_id: itemId ?? null, initials: 'MK', author: 'mock', text: text.trim(), at: stampNow() });
    return this.shape(id);
  }

  export(id: string): NarrativeExport {
    const inv = this.shape(id);
    const lines = [
      'DRAFT, ADVISORY. Generated with AI assistance. Not filed. Verify before use.',
      'Values are tokens. Nothing here has been sent to any system.',
      '',
      `Investigation ${inv.investigation_id}: ${inv.title}`,
      '',
      'Evidence and views, in the order set on the board:',
    ];
    let cited = 0;
    inv.item_list.forEach((it, i) => {
      const refs = it.kind === 'evidence' ? [it.evidence_id as string] : ((it.spec as { evidence?: string[] } | null)?.evidence ?? []);
      cited += refs.length ? 1 : 0;
      lines.push(it.kind === 'evidence' ? `${i + 1}. [${it.evidence_id}] ${it.tool}, ${it.row_count} rows` : `${i + 1}. View: ${it.title} [${refs.join(', ') || 'no evidence reference'}]`);
      for (const n of inv.annotation_list.filter((a) => a.item_id === it.item_id)) lines.push(`   Note (${n.initials}, ${n.at.slice(0, 16).replace('T', ' ')}): ${n.text}`);
    });
    const general = inv.annotation_list.filter((a) => a.item_id === null);
    if (general.length) {
      lines.push('', 'Notes:');
      for (const n of general) lines.push(`- (${n.initials}, ${n.at.slice(0, 16).replace('T', ' ')}) ${n.text}`);
    }
    const text = lines.join('\n') + '\n';
    const human = [inv.title, ...inv.annotation_list.map((n) => n.text)].join(' ').toLowerCase();
    const found = PHRASES.filter((p) => human.includes(p));
    return {
      investigation_id: id,
      filename: `${id}-draft-advisory.txt`,
      text,
      sha256: 'mock'.padEnd(64, '0'),
      linter_is_stub: true,
      checks: [
        found.length
          ? { id: 'tipping-off-phrases', status: 'warn', text: `Wording to check before this goes anywhere near a customer: ${found.map((f) => `"${f}"`).join(', ')}. This draft is internal.` }
          : { id: 'tipping-off-phrases', status: 'ok', text: 'None of the phrases on the short stub list were found. This is not a tipping-off review.' },
        { id: 'citations', status: cited === inv.item_list.length ? 'ok' : 'warn', text: `${cited} of ${inv.item_list.length} items carry an evidence reference.` },
      ],
    };
  }
}

// ---- governance -----------------------------------------------------------------------------
export function mockGovernance(assessed: number, overrides: number, runs: number): GovernanceSummary {
  const col = (name: string, role: string, type: string) => ({ name, role, type, surrogate: '' });
  const spec = (kind: string, title: string, handle: string, body: Record<string, unknown>, summary: string, data = true) => ({
    specVersion: '1.0',
    id: `vs_gov${handle.slice(-4)}`,
    kind,
    title,
    ...(data ? { data: { handle } } : {}),
    provenance: { runId: 'governance', node: 'governance-summary', engine: 'ella-stores' },
    a11y: { summary },
    body,
  });
  return {
    generated_at: STAMP,
    freshness: 'Read from the stores when this page loaded. Nothing is cached.',
    models: [
      { role: 'Triage recommendations', model_id: 'mock-model', tier: 'scripted', admission: 'not_required', note: 'A scripted model used for the demo and tests; it is not a hosted model and needs no admission.' },
      { role: 'Ask and explore', model_id: 'mock-model', tier: 'scripted', admission: 'not_required', note: 'A scripted model used for the demo and tests; it is not a hosted model and needs no admission.' },
    ],
    connectors: [
      { id: 'payments-store', state: 'ok', write_access: false, acknowledged_at: null, expires_at: null, days_left: null },
      { id: 'screening-index', state: 'acknowledged', write_access: true, acknowledged_at: '2026-03-01T09:00:00+00:00', expires_at: '2026-05-30T09:00:00+00:00', days_left: 77 },
    ],
    triage_runs: runs,
    ask_runs: 3,
    replays: 0,
    assessed,
    overrides,
    override_rate: assessed ? overrides / assessed : null,
    abstentions: 0,
    abstention_rate: runs ? 0 : null,
    leak_blocks: 0,
    divergence_note: 'Override rate is the share of recorded analyst views that differ from the assistant\'s final disposition. It counts only runs where an analyst recorded a view.',
    charts: [
      { spec: spec('stat-tiles', 'Headline figures', 'h_govhead', { tiles: [{ label: 'Triage runs', handle: 'h_govhead', field: 'triage_runs', format: 'integer' }, ...(assessed ? [{ label: 'Analyst override rate', handle: 'h_govhead', field: 'override_rate', format: 'percent' }] : []), { label: 'Leak blocks', handle: 'h_govhead', field: 'leak_blocks', format: 'integer' }] }, 'Headline figures.', false), datasets: [{ handle: 'h_govhead', columns: [col('triage_runs', 'measure', 'integer'), col('override_rate', 'measure', 'number'), col('abstention_rate', 'measure', 'number'), col('leak_blocks', 'measure', 'integer')], rows: [{ triage_runs: runs, override_rate: assessed ? overrides / assessed : 0, abstention_rate: 0, leak_blocks: 0 }] }] },
      { spec: spec('timeseries', 'Triage runs per day', 'h_govday0', { x: 'date', series: [{ field: 'runs', label: 'Runs', mark: 'bar', format: 'integer' }] }, `${runs} runs in total.`), datasets: [{ handle: 'h_govday0', columns: [col('date', 'time', 'date'), col('runs', 'measure', 'integer')], rows: [{ date: '2026-03-13', runs: Math.max(0, runs - 1) }, { date: '2026-03-14', runs: Math.min(1, runs) }] }] },
      { spec: spec('table', 'What the assistant suggested', 'h_govdisp', { columns: [{ field: 'disposition', label: 'Suggested disposition' }, { field: 'runs', label: 'Runs', format: 'integer' }] }, 'Suggestions by disposition.'), datasets: [{ handle: 'h_govdisp', columns: [col('disposition', 'dimension', 'text'), col('runs', 'measure', 'integer')], rows: [{ disposition: 'ESCALATE', runs: Math.min(1, runs) }, { disposition: 'REQUEST_INFORMATION', runs: Math.max(0, runs - 1) }] }] },
      { spec: spec('table', 'Why analysts differed', 'h_govwhy0', { columns: [{ field: 'reason', label: 'Reason given' }, { field: 'analysts', label: 'Feedback records', format: 'integer' }] }, 'Reasons from recorded feedback.'), datasets: [{ handle: 'h_govwhy0', columns: [col('reason', 'dimension', 'text'), col('analysts', 'measure', 'integer')], rows: [] }] },
    ],
    not_measured: [
      { measure: 'Calibration of the confidence bands', why: 'Bands are counted from named reasons and have not been compared with reviewed outcomes.' },
      { measure: 'Model admission registry', why: 'The API does not hold an admission registry yet, so it cannot report a model\'s admission state.' },
      { measure: 'Fairness by customer group', why: 'Needs groupings the firm has judged lawful to use, and professional review.' },
    ],
  };
}

// ---- concepts -------------------------------------------------------------------------------
export function mockConcept(d: ConceptDraft, version: number, scope: ConceptRecord['scope'] = 'personal', status = 'draft'): ConceptRecord {
  return { id: d.id, version, scope, status, label: d.label, basis: scope === 'personal' ? 'personal draft' : 'submitted', author: 'mock' };
}
