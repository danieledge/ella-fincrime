import { ApiError, type ApiClient, type MappingReview } from '../types';
import { createMockShadow } from './shadow';
import { adminWho, isAdmin, type WhoFn } from './who';
import type {
  ActivationResult,
  CoverageItem,
  Decision,
  DiscoveryRun,
  Evidence,
  MappingChange,
  MappingVersion,
  Proposal,
  QaRecord,
} from '../sources';

/** A mapping review in the shape of GET /mapping, for the offline mock. */
export const MAPPING: MappingReview = {
  source: 'payments-store, tm-alert-feed',
  read_only: true,
  basis:
    "the declared semantic model compared with each source's own column list; the field names are the same on both sides, so no match here is inferred",
  scanned_datasets: ['customers', 'accounts', 'transactions'],
  counts: { matched: 9, unmapped_source_field: 2 },
  rows: [
    { dataset: 'customers', source_field: 'customer_id', source_type: 'TEXT', canonical_field: 'customer_id', role: 'id', type: 'text', token_family: 'PERSON', status: 'matched' },
    { dataset: 'customers', source_field: 'name', source_type: 'TEXT', canonical_field: 'name', role: 'name', type: 'text', token_family: 'NAME', status: 'matched' },
    { dataset: 'customers', source_field: 'risk_rating', source_type: 'TEXT', canonical_field: 'risk_rating', role: 'dimension', type: 'text', token_family: '', status: 'matched' },
    { dataset: 'accounts', source_field: 'account_id', source_type: 'TEXT', canonical_field: 'account_id', role: 'id', type: 'text', token_family: 'ACCT', status: 'matched' },
    { dataset: 'accounts', source_field: 'opened', source_type: 'TEXT', canonical_field: 'opened', role: 'time', type: 'date', token_family: '', status: 'matched' },
    { dataset: 'transactions', source_field: 'txn_id', source_type: 'TEXT', canonical_field: 'txn_id', role: 'id', type: 'text', token_family: '', status: 'matched' },
    { dataset: 'transactions', source_field: 'amount', source_type: 'REAL', canonical_field: 'amount', role: 'measure', type: 'number', token_family: '', status: 'matched' },
    { dataset: 'transactions', source_field: 'counterparty_id', source_type: 'TEXT', canonical_field: 'counterparty_id', role: 'id', type: 'text', token_family: 'MERCHANT', status: 'matched' },
    { dataset: 'transactions', source_field: 'ts', source_type: 'TEXT', canonical_field: 'ts', role: 'time', type: 'date', token_family: '', status: 'matched' },
    { dataset: 'transactions', source_field: 'branch_ref', source_type: 'TEXT', canonical_field: '', role: '', type: '', token_family: '', status: 'unmapped_source_field' },
    { dataset: 'transactions', source_field: 'batch_no', source_type: 'INTEGER', canonical_field: '', role: '', type: '', token_family: '', status: 'unmapped_source_field' },
  ],
};

// ---- the mock discovery run ------------------------------------------------------------------------
// A small renamed source: three tables whose columns carry other names than the canonical model.
// [object, source field, entity, target, confidence, critical, needs you, personal-data class, masked samples, flags, alternatives]
type Row = [string, string, string, string | null, number, boolean, boolean, string, string[], string[], [string, number][]];
const ROWS: Row[] = [
  ['customer', 'c_ref', 'customers', 'customers.customer_id', 0.99, true, false, 'identifier', ['AAA-9{4}', 'AAA-9{4}'], [], []],
  ['customer', 'custnm', 'customers', 'customers.name', 0.99, true, false, 'name', ['Aa{4} Aa{6}', 'Aaaa Aa{8}'], [], [['customers.occupation', 0.86]]],
  ['customer', 'residencecountry', 'customers', 'customers.country', 0.99, false, false, 'category', ['AA'], [], [['customers.segment_code', 0.88]]],
  ['customer', 'segment', 'customers', 'customers.segment_code', 0.99, false, false, 'category', ['A9', 'A9'], [], []],
  ['customer', 'custstatus', 'customers', 'customers.status', 0.96, false, false, 'category', ['a{6}', 'a{7}'], [], []],
  ['customer', 'entitytype', 'customers', 'customers.customer_type', 0.95, false, false, 'category', ['a{8}', 'a{10}'], [], []],
  ['customer', 'custsince', 'customers', 'customers.onboarded', 0.91, false, true, 'date', [], ['constant value'], []],
  ['customer', 'jobtitle', 'customers', null, 0.12, false, true, 'category', ['a{7}', 'a{4}-a{9} a{6}'], ['best fit segment_code went to segment'], [['customers.segment_code', 0.88], ['customers.occupation', 0.86]]],
  ['dim_account', 'c_account_id', 'accounts', 'accounts.account_id', 0.99, true, false, 'identifier', ['AAA-9{6}'], [], []],
  ['dim_account', 'c_owner_id', 'accounts', 'accounts.customer_id', 0.97, true, false, 'identifier', ['AAA-9{4}'], [], []],
  ['dim_account', 'acctType', 'accounts', 'accounts.account_type', 0.99, false, false, 'category', ['a{7}'], [], []],
  ['txn', 'txn_ref', 'transactions', 'transactions.txn_id', 0.99, true, false, 'identifier', ['AAA-9{8}'], [], []],
  ['txn', 'amt_minor', 'transactions', 'transactions.amount', 0.82, true, true, 'amount', ['9{5}', '9{4}'], ['integer values only; read as minor units'], [['transactions.fee', 0.14]]],
  ['txn', 'bookingdate', 'transactions', 'transactions.ts', 0.94, true, false, 'date', [], [], []],
  ['txn', 'chnl', 'transactions', 'transactions.channel', 0.96, false, false, 'category', ['a{4}'], [], []],
  ['txn', 'CP_CTRY', 'transactions', 'transactions.counterparty_country', 0.97, false, false, 'category', ['AA'], [], []],
  ['txn', 'narrative', 'transactions', 'transactions.description', 0.93, false, false, 'free text', ['Aaaa a{4} a{6} 9{3}'], ['free text: withheld from models unless a redactor is approved'], []],
];

const IDENTITY = { kind: 'identity', divisor: null, currency_field: null, mapping: {}, separator: null, note: '' };

function band(c: number): Proposal['band'] {
  return c >= 0.9 ? 'high' : c >= 0.6 ? 'medium' : 'low';
}

function evidence(r: Row): Evidence[] {
  const k = `PF-${r[0]}.${r[1]}`;
  if (!r[3]) return [{ id: `${k}#none`, kind: 'name', text: 'no canonical attribute fits well enough', weight: 0, polarity: 'for' }];
  const tgt = r[3].split('.')[1] ?? r[3];
  return [
    { id: `${k}#name`, kind: 'name', text: `name resembles ${tgt.replace(/_/g, ' ')}`, weight: 1, polarity: 'for' },
    { id: `${k}#type`, kind: 'type', text: 'the value type fits the canonical attribute', weight: 1, polarity: 'for' },
    r[5] && r[4] < 0.9
      ? { id: `${k}#value`, kind: 'value', text: 'values are integers only; amounts may be in minor units', weight: 0.5, polarity: 'against' }
      : { id: `${k}#value`, kind: 'value', text: 'sampled values have the expected shape', weight: 0.8, polarity: 'for' },
    { id: `${k}#validation`, kind: 'validation', text: '5 sampled values returned in canonical terms; a converted value used as a filter finds its row', weight: 1, polarity: 'for' },
  ];
}

function makeProposals(): Proposal[] {
  return ROWS.map((r) => ({
    key: `${r[0]}::${r[1]}`,
    object: r[0],
    source_field: r[1],
    entity: r[2],
    target: r[3],
    confidence: r[4],
    band: band(r[4]),
    needs_you: r[6],
    critical: r[5],
    pii_class: r[7],
    evidence: evidence(r),
    alternatives: r[10].map(([target, score]) => ({ target, score })),
    masked_samples: r[8],
    flags: r[9],
    validation: r[3] ? { ok: true, parse_rate: 1, checks: ['five-row sample query in canonical terms, read-only'], problems: [] } : null,
    explanation: '',
    llm: null,
    status: 'pending' as const,
    effective_target: r[3],
    effective_transform: { ...IDENTITY },
    decided_by: null,
    decided_at: null,
    note: '',
  }));
}

const ITEMS: Omit<CoverageItem, 'status' | 'reasons'>[] = [
  { id: 'IND-STRUCT-01', label: 'Structuring below the reporting threshold', kind: 'indicator', requires: ['transactions.account_id', 'transactions.ts', 'transactions.amount', 'transactions.direction'], missing: [], not_visible: [] },
  { id: 'IND-PASS-01', label: 'Funds in and out again within days', kind: 'indicator', requires: ['transactions.account_id', 'transactions.ts', 'transactions.amount'], missing: [], not_visible: [] },
  { id: 'IND-GEO-01', label: 'Payments to high-risk jurisdictions', kind: 'indicator', requires: ['transactions.counterparty_country', 'transactions.amount'], missing: [], not_visible: [] },
  { id: 'IND-WATCH-01', label: 'Payment to a watchlisted counterparty', kind: 'indicator', requires: ['transactions.counterparty_id', 'a watchlist source'], missing: ['a watchlist source'], not_visible: [] },
  { id: 'Q-CUSTOMER-FILTER', label: 'Customers by country, risk, segment or status', kind: 'question', requires: ['customers.country', 'customers.segment_code', 'customers.status'], missing: [], not_visible: [] },
];

const stamp = () => new Date().toISOString().replace(/\.\d+Z$/, '+00:00');

interface Rec {
  run: DiscoveryRun;
  proposals: Proposal[];
  qa: QaRecord | null;
  approved: string | null;
}

/** Stateful stand-in for the discovery routes. The rules are the server's: critical mappings need a decision, a bulk accept needs its QA sample confirmed. */
export function createMockDiscovery(who: WhoFn = adminWho): Pick<
  ApiClient,
  | 'discoveryRuns'
  | 'discoveryStart'
  | 'discoveryRun'
  | 'discoveryProposals'
  | 'discoveryDecide'
  | 'discoveryBulkAccept'
  | 'discoveryConfirmQa'
  | 'discoveryDiff'
  | 'discoveryApprove'
  | 'discoveryCoverage'
  | 'discoveryReport'
  | 'discoveryVersions'
  | 'discoveryActivate'
  | 'discoveryDeactivate'
  | 'shadowPolicy'
  | 'shadowReleases'
  | 'shadowRelease'
  | 'shadowCreate'
  | 'shadowStart'
  | 'shadowRate'
  | 'shadowReport'
  | 'shadowComparisons'
  | 'shadowPromote'
  | 'shadowRetire'
> {
  const runs = new Map<string, Rec>();
  const versions = new Map<string, MappingVersion[]>();
  let n = 0;
  const policy = { required: false };
  const shadow = createMockShadow(
    who,
    versions,
    {
      creator: (runId) => runs.get(runId)?.run.created_by ?? 'mock-admin',
      reviewers: (runId) => [...new Set((runs.get(runId)?.proposals ?? []).map((p) => p.decided_by).filter((x): x is string => Boolean(x)))].sort(),
    },
    policy,
  );

  const get = (id: string) => {
    const r = runs.get(id);
    if (!r) throw new ApiError('run not found', 404);
    return r;
  };
  const stats = (r: Rec) => ({
    queries: 14,
    rows_read: 800,
    elapsed_s: 0.6,
    objects: 3,
    objects_visible: 3,
    fields: r.proposals.length,
    proposals: r.proposals.length,
    mapped: r.proposals.filter((p) => p.target).length,
    needs_you: r.proposals.filter((p) => p.needs_you && p.status === 'pending').length,
  });
  const view = (r: Rec): DiscoveryRun => ({ ...r.run, stats: stats(r), qa: r.qa });
  const accepted = (r: Rec) => r.proposals.filter((p) => p.status === 'accepted' || p.status === 'edited');

  function changes(r: Rec): MappingChange[] {
    const out: MappingChange[] = accepted(r)
      .filter((p) => p.effective_target)
      .map((p) => ({ kind: 'added' as const, where: p.effective_target as string, detail: `from ${p.object}.${p.source_field}`, critical: p.critical }))
      .sort((a, b) => a.where.localeCompare(b.where));
    return out;
  }

  return {
    async discoveryRuns() {
      return [...runs.values()].map((r) => ({ run_id: r.run.run_id, connector_id: r.run.connector_id, created_by: r.run.created_by, created_at: r.run.created_at, status: r.run.status, finished_at: r.run.finished_at }));
    },
    async discoveryStart(input) {
      if (input.datasets.length === 0) throw new ApiError('choose at least one dataset to examine', 422);
      const id = `DR-mock${String(++n).padStart(4, '0')}`;
      const run: DiscoveryRun = {
        run_id: id,
        connector_id: input.connector_id,
        created_by: 'mock-admin',
        created_at: stamp(),
        status: 'done',
        finished_at: stamp(),
        progress: { stage: 'done', done: [], queries: 14, rows: 800, elapsed_s: 0.6, message: 'finished' },
        error: null,
        scope: { datasets: input.datasets, kinds: {}, sensitive_terms: input.sensitive_terms ?? [], as_of: '2026-03-14' },
        privilege: { state: 'ok', write_access: false, privileges: [], acknowledged_by: null, verified: true, banner: '' },
      };
      const rec: Rec = { run, proposals: makeProposals(), qa: null, approved: null };
      runs.set(id, rec);
      return view(rec);
    },
    async discoveryRun(id) {
      return view(get(id));
    },
    async discoveryProposals(id) {
      return get(id).proposals.map((p) => ({ ...p }));
    },
    async discoveryDecide(id, input): Promise<Decision> {
      const r = get(id);
      const p = r.proposals.find((x) => x.key === input.key);
      if (!p) throw new ApiError('no such proposal', 404);
      if (input.action !== 'reject' && !(input.target ?? p.target)) throw new ApiError('this field has no proposed target; choose one to edit it, or reject it', 422);
      if (input.action === 'edit' && !input.target) throw new ApiError('an edit needs a target', 422);
      p.status = input.action === 'accept' ? 'accepted' : input.action === 'edit' ? 'edited' : 'rejected';
      if (input.action === 'edit') {
        p.effective_target = input.target ?? null;
        p.entity = (input.target ?? '').split('.')[0] ?? p.entity;
      }
      if (input.action === 'reject') p.effective_target = null;
      p.decided_by = 'mock-user';
      p.decided_at = stamp();
      p.note = input.note ?? '';
      return { key: p.key, action: input.action, status: p.status, target: p.effective_target };
    },
    async discoveryBulkAccept(id, min, qaSize = 5) {
      const r = get(id);
      const skipped: Record<string, number> = {};
      const done: Proposal[] = [];
      for (const p of r.proposals) {
        if (p.status !== 'pending') continue;
        if (!p.target) continue;
        if (p.needs_you) skipped['needs you'] = (skipped['needs you'] ?? 0) + 1;
        else if (p.critical) skipped['critical field'] = (skipped['critical field'] ?? 0) + 1;
        else if (p.confidence < min) skipped['below the confidence floor'] = (skipped['below the confidence floor'] ?? 0) + 1;
        else {
          p.status = 'accepted';
          p.decided_by = 'mock-user';
          p.decided_at = stamp();
          done.push(p);
        }
      }
      const sample = done.filter((_, i) => i % Math.max(1, Math.floor(done.length / qaSize)) === 0).slice(0, qaSize);
      r.qa = { keys: sample.map((p) => p.key), confirmed: false, accepted: done.length, min_confidence: min, sample_changed: 0 };
      return { accepted: done.length, skipped, qa_sample: sample.map((p) => ({ ...p })), qa_confirmed: false };
    },
    async discoveryConfirmQa(id) {
      const r = get(id);
      if (!r.qa) throw new ApiError('there is no bulk accept to confirm', 409);
      r.qa = { ...r.qa, confirmed: true, confirmed_by: 'mock-user', confirmed_at: stamp() };
      return r.qa;
    },
    async discoveryDiff(id) {
      const r = get(id);
      const prev = versions.get(r.run.connector_id) ?? [];
      return { against: prev.length ? (prev[prev.length - 1]?.version ?? null) : null, changes: changes(r), change_class: prev.length ? 'minor' : 'initial', next_version: prev.length ? `1.${prev.length}.0` : '1.0.0' };
    },
    async discoveryApprove(id, note) {
      const r = get(id);
      const open = r.proposals.filter((p) => p.critical && p.status === 'pending');
      if (open.length > 0) throw new ApiError(`${open.length} critical mappings have no decision, for example ${open[0]?.key}`, 409);
      if (r.qa && !r.qa.confirmed) throw new ApiError('the QA sample of the bulk accept has not been confirmed', 409);
      const prev = versions.get(r.run.connector_id) ?? [];
      const version = prev.length ? `1.${prev.length}.0` : '1.0.0';
      const diff = changes(r);
      const rec: MappingVersion = {
        connector_id: r.run.connector_id,
        version,
        state: 'approved',
        content_hash: `${id}${note.length}`.padEnd(64, 'e'),
        run_id: id,
        created_by: r.run.created_by,
        approved_by: 'mock-approver',
        approved_at: stamp(),
        diff,
      };
      versions.set(r.run.connector_id, [...prev, rec]);
      r.approved = version;
      return { connector_id: r.run.connector_id, version, state: 'approved', content_hash: rec.content_hash, change_class: prev.length ? 'minor' : 'initial', changes: diff.length };
    },
    async discoveryCoverage(id) {
      const r = get(id);
      const by = new Map(accepted(r).map((p) => [p.effective_target, p]));
      const items: CoverageItem[] = ITEMS.map((it) => {
        const reasons: string[] = [];
        for (const f of it.requires) {
          if (f.includes('source')) continue;
          const p = r.proposals.find((x) => x.target === f);
          if (!by.has(f)) reasons.push(p ? `mapping of ${f} still needs review` : `${f} has no field in the source`);
        }
        for (const m of it.missing) reasons.push(`needs ${m}, which is not connected`);
        const status = it.missing.length ? 'not_supported' : reasons.length ? 'degraded' : 'supported';
        return { ...it, status, reasons };
      });
      const summary: Record<string, number> = {};
      for (const i of items) summary[`${i.kind}:${i.status}`] = (summary[`${i.kind}:${i.status}`] ?? 0) + 1;
      return { basis: 'draft', items, summary };
    },
    async discoveryReport(id, kind) {
      const r = get(id);
      if (kind === 'dictionary') {
        const head = 'object,source_field,canonical_target,description,status,confidence,personal_data_class';
        return [head, ...r.proposals.map((p) => [p.object, p.source_field, p.effective_target ?? '', '', p.status, p.confidence, p.pii_class].join(','))].join('\n') + '\n';
      }
      return ['object,dimension,severity,field,finding,affects', 'customer,completeness,score,,100.0,', 'txn,validity,warning,amt_minor,integer values only; check the unit,transactions.amount'].join('\n') + '\n';
    },
    async discoveryVersions(cid) {
      return [...(versions.get(cid) ?? [])];
    },
    async discoveryActivate(cid, version): Promise<ActivationResult> {
      if (!isAdmin(who())) throw new ApiError('Your role does not allow this.', 403);
      if (policy.required) throw new ApiError('this deployment requires a shadow period: create a release for this version, start shadow, and promote it once its report passes', 409);
      const list = versions.get(cid) ?? [];
      const v = list.find((x) => x.version === version);
      if (!v) throw new ApiError('no such version', 404);
      const prev = list.find((x) => x.state === 'active');
      if (prev) prev.state = 'superseded';
      v.state = 'active';
      const res = { connector_id: cid, version, state: 'active', previous: prev?.version ?? null, ask_bound: true };
      shadow.recordDirect(cid, version, res);
      return res;
    },
    async discoveryDeactivate(cid) {
      if (!isAdmin(who())) throw new ApiError('Your role does not allow this.', 403);
      const v = (versions.get(cid) ?? []).find((x) => x.state === 'active');
      if (!v) throw new ApiError('nothing is active for this connector', 404);
      shadow.recordDirectOff(cid);
      v.state = 'approved';
      return { connector_id: cid, state: 'inactive' };
    },
    shadowPolicy: shadow.shadowPolicy,
    shadowReleases: shadow.shadowReleases,
    shadowRelease: shadow.shadowRelease,
    shadowCreate: shadow.shadowCreate,
    shadowStart: shadow.shadowStart,
    shadowRate: shadow.shadowRate,
    shadowReport: shadow.shadowReport,
    shadowComparisons: shadow.shadowComparisons,
    shadowPromote: shadow.shadowPromote,
    shadowRetire: shadow.shadowRetire,
  };
}
