import { ApiError, type ApiClient } from '../types';
import type {
  KnowledgeBatch,
  KnowledgeConflict,
  KnowledgeCoverage,
  KnowledgeDiff,
  KnowledgeItem,
  KnowledgeRun,
  KnowledgeStartInput,
  QueueItem,
} from '../sources';

const stamp = () => new Date().toISOString().replace(/\.\d+Z$/, '+00:00');

interface Seed {
  type: QueueItem['type'];
  key: string;
  title: string;
  tier: QueueItem['tier'];
  confidence: number;
  impact: number;
  origin: string;
  path: string;
  lines: [number, string][];
  conflict?: boolean;
  batch?: string;
  flags?: string[];
  machine?: boolean;
  predicate?: string;
  share?: number;
}

const SQL = 'sql/customer_segments.sql';
const SEEDS: Seed[] = [
  { type: 'concept', key: 'concept|customers|wholesale_customer', title: 'wholesale customer', tier: 'C', confidence: 0.6, impact: 5, origin: 'static_code', path: SQL, conflict: true, predicate: "(segment_code in ('W1', 'W2') and status = 'active')", share: 0.267,
    lines: [[3, '-- reporting view'], [5, 'CREATE VIEW rpt.v_wholesale_customers AS'], [6, '  SELECT customer_id, name, segment_code, status'], [7, '  FROM customers'], [8, "  WHERE segment_code IN ('W1', 'W2')"], [9, "    AND status = 'active';"]] },
  { type: 'term', key: 'term|wholesale customer', title: 'wholesale customer (policy wording)', tier: 'C', confidence: 0.55, impact: 3, origin: 'document', path: 'docs/segmentation_policy.md', conflict: true,
    lines: [[5, '## Segments'], [7, 'A wholesale customer is a business customer whose expected monthly turnover is 50,000 or more.']] },
  { type: 'concept', key: 'concept|customers|high_risk_customer', title: 'high risk customer', tier: 'C', confidence: 0.58, impact: 4, origin: 'static_code', path: 'sql/risk_views.sql', flags: ['check against data flagged: share outside the proposed range'], predicate: "risk_rating = 'high'", share: 0.4,
    lines: [[1, 'CREATE VIEW rpt.v_high_risk_customers AS'], [2, "  SELECT customer_id, risk_rating FROM customers WHERE risk_rating = 'high';"]] },
  { type: 'field_def', key: 'field_def|customers.expected_monthly_turnover', title: 'customers.expected_monthly_turnover', tier: 'B', confidence: 0.74, impact: 2, origin: 'data_dictionary', machine: true, path: 'docs/data_dictionary.md',
    lines: [[12, '| expected_monthly_turnover | Turnover the customer declared at onboarding, per month, in GBP |']] },
  { type: 'field_def', key: 'field_def|customers.segment_code', title: 'customers.segment_code', tier: 'B', confidence: 0.78, impact: 2, origin: 'data_dictionary', machine: true, path: 'docs/data_dictionary.md',
    lines: [[9, '| segment_code | Commercial segment. R1 and R2 retail, W1 and W2 wholesale |']] },
  { type: 'code_list', key: 'code_list|customers.status|labels', title: 'customers.status labels', tier: 'A', confidence: 0.9, impact: 1, origin: 'static_code', batch: 'bt_codes', path: SQL,
    lines: [[14, "CASE status WHEN 'active' THEN 'Active' WHEN 'dormant' THEN 'Dormant' WHEN 'closed' THEN 'Closed' END"]] },
  { type: 'code_list', key: 'code_list|customers.segment_code|selected_by|wholesale_customer', title: 'segment codes selected by wholesale customer', tier: 'A', confidence: 0.9, impact: 1, origin: 'static_code', batch: 'bt_codes', path: SQL, lines: [[8, "  WHERE segment_code IN ('W1', 'W2')"]] },
  ...['customer_id', 'name', 'segment_code', 'status', 'risk_rating', 'country'].map<Seed>((c, i) => ({
    type: 'lineage', key: `lineage|rpt.v_wholesale_customers.${c}`, title: `rpt.v_wholesale_customers.${c}`, tier: 'A', confidence: 0.85, impact: 1, origin: 'static_code', batch: 'bt_lineage', path: SQL,
    lines: [[6 + (i % 2), `  SELECT ${c} ...`]],
  })),
];

const COVERAGE_GAPS = ['Supply the code table for customers.customer_type: values business, individual have no meaning in the files read.', 'Supply the policy that defines "high risk": the view selects risk_rating = high, but no document says what makes a customer high risk.'];

function tokenRows(n: number): Record<string, unknown>[] {
  return Array.from({ length: n }, (_, i) => ({ customer_id: `PERSON_${i + 1}`, segment_code: i % 2 ? 'W2' : 'W1', status: 'active' }));
}

interface Rec {
  run: KnowledgeRun;
  items: KnowledgeItem[];
  batches: KnowledgeBatch[];
  conflicts: KnowledgeConflict[];
  diff: KnowledgeDiff;
}

/** Stateful stand-in for the knowledge routes, with the server's rules: a conflicted concept stays a draft, a bulk accept needs a passed QA sample. */
export function createMockKnowledge(): Pick<
  ApiClient,
  | 'knowledgeRuns'
  | 'knowledgeStart'
  | 'knowledgeRun'
  | 'knowledgeQueue'
  | 'knowledgeItem'
  | 'knowledgeAccept'
  | 'knowledgeReject'
  | 'knowledgeBatches'
  | 'knowledgeSample'
  | 'knowledgeQa'
  | 'knowledgeAcceptBatch'
  | 'knowledgeConflicts'
  | 'knowledgeResolve'
  | 'knowledgeCoverage'
  | 'knowledgeDiff'
> {
  const runs = new Map<string, Rec>();
  const bySource = new Map<string, string>();
  let n = 0;

  const get = (id: string) => {
    const r = runs.get(id);
    if (!r) throw new ApiError('run not found', 404);
    return r;
  };
  const findItem = (id: string): [Rec, KnowledgeItem] => {
    for (const r of runs.values()) {
      const it = r.items.find((x) => x.id === id);
      if (it) return [r, it];
    }
    throw new ApiError('item not found', 404);
  };
  const line = (it: KnowledgeItem): QueueItem => ({
    id: it.id, type: it.type, key: it.key, title: it.title, tier: it.tier, band: it.band, confidence: it.confidence, state: it.state, origin: it.origin,
    flags: it.flags, impact: it.impact, conflicts: it.conflicts.length, machine_drafted: it.machine_drafted, batch_id: it.batch_id,
    needs_revalidation: it.needs_revalidation, validation: it.validation?.status ?? null,
  });
  const counts = (r: Rec) => ({
    items: r.items.length,
    by_type: Object.fromEntries([...new Set(r.items.map((i) => i.type))].map((t) => [t, r.items.filter((i) => i.type === t).length])),
    by_tier: Object.fromEntries(['A', 'B', 'C'].map((t) => [t, r.items.filter((i) => i.tier === t).length])),
    conflicts: r.conflicts.length,
    batches: r.batches.length,
    machine_drafted: r.items.filter((i) => i.machine_drafted).length,
    validated: r.items.filter((i) => i.validation?.status === 'ok').length,
    flagged: r.items.filter((i) => i.flags.length > 0).length,
    queries: 9,
    statements: 3,
  });
  const batchView = (r: Rec, b: KnowledgeBatch, withSample = true): KnowledgeBatch => ({
    ...b,
    size: b.item_ids.length,
    sample_size: b.sample_ids.length,
    ...(withSample ? { sample: b.sample_ids.map((id) => r.items.find((i) => i.id === id)).filter((i): i is KnowledgeItem => Boolean(i)).map(line) } : {}),
  });

  function build(input: KnowledgeStartInput, second: boolean): Rec {
    const id = `kb_mock${String(++n).padStart(4, '0')}`;
    const conflictId = `cf_${id}`;
    const items: KnowledgeItem[] = SEEDS.map((s, i) => {
      const itemId = `it_${id}_${i}`;
      const band = s.confidence >= 0.8 ? 'high' : s.confidence >= 0.65 ? 'medium' : 'low';
      return {
        id: itemId, run_id: id, type: s.type, key: s.key, title: s.title, tier: s.tier, band, confidence: s.confidence, state: 'pending', origin: s.origin,
        flags: s.flags ?? [], impact: s.impact, machine_drafted: Boolean(s.machine), batch_id: s.batch ? `${s.batch}_${id}` : null, needs_revalidation: second && s.key.includes('wholesale_customer'),
        payload: { id: s.key.split('|').pop(), entity: 'customers', label: s.title, synonyms: s.type === 'concept' ? ['wholesale'] : [], description: s.machine ? `Machine-drafted description of ${s.title}.` : '', how: s.predicate ? 'filter of a reporting view' : undefined, tests: s.predicate ? [{ kind: 'count_range', min: 5, max: 11 }] : [] },
        citations: [{ path: s.path, start_line: s.lines[0]?.[0] ?? null }],
        validation: s.predicate ? { status: s.flags?.length ? 'flagged' : 'ok', flags: s.flags ?? [], compiled_text: s.predicate, entity_rows: 30, selected: Math.round((s.share ?? 0) * 30), share: s.share, tests: [{ kind: 'count_range', min: 5, max: 11 }] } : { status: 'ok', flags: [] },
        signals: [{ name: `origin ${s.origin}`, effect: 0.7, note: '' }, ...(s.machine ? [{ name: 'description drafted by a model', effect: -0.1, note: 'a person has not read it yet' }] : [])],
        links: [],
        sources: [{ path: s.path, start_line: s.lines[0]?.[0], end_line: s.lines[s.lines.length - 1]?.[0], lines: s.lines.map(([nn, text]) => ({ n: nn, text })) }],
        conflicts: [],
        sample_rows: s.predicate ? tokenRows(5) : [],
        review_actions: ['accept', 'edit', 'reject', ...(s.conflict ? ['resolve_conflict'] : [])],
        reject_reason: '',
        changes: null,
      };
    });
    const conflict: KnowledgeConflict = {
      id: conflictId, run_id: id, kind: 'basis_differs', severity: 'high',
      item_ids: items.filter((_, i) => SEEDS[i]?.conflict).map((x) => x.id),
      summary: 'the document defines the term by turnover (monthly turnover is 50,000 or more); the code selects by segment_code and status',
      document: { term: 'wholesale customer', definition: 'business customer whose expected monthly turnover is 50,000 or more', citation: { path: 'docs/segmentation_policy.md', start_line: 7, quote: 'A wholesale customer is a business customer whose expected monthly turnover is 50,000 or more.' } },
      code: { concept: 'wholesale_customer', predicate: "(segment_code in ('W1', 'W2') and status = 'active')", citation: { path: SQL, start_line: 5, quote: "CREATE VIEW rpt.v_wholesale_customers AS SELECT customer_id, name, segment_code, status FROM customers WHERE segment_code IN ('W1', 'W2') AND status = 'active';" } },
      data: { comparable: true, both: 5, code_only: 3, document_only: 1 },
      default_taken: 'code',
      rule: 'A stored flag or code wins for which rows a term selects; the disagreement is still raised to the owner.',
      triage_blocked: true, status: 'open', resolution: null,
    };
    for (const it of items) if (conflict.item_ids.includes(it.id)) it.conflicts = [conflict];
    const batches: KnowledgeBatch[] = [...new Set(items.map((i) => i.batch_id).filter((b): b is string => Boolean(b)))].map((bid) => {
      const members = items.filter((i) => i.batch_id === bid);
      return { id: bid, run_id: id, type: members[0]?.type ?? 'lineage', source: SQL, item_ids: members.map((m) => m.id), status: 'open', seed: null, sample_ids: [], reviews: {}, allowed_errors: 0, size: members.length, sample_size: 0 };
    });
    const run: KnowledgeRun = {
      id, source: input.source, status: 'done', created_at: stamp(), created_by: 'mock-user', counts: { items: 0, by_type: {}, by_tier: {}, conflicts: 1, batches: batches.length, machine_drafted: 0, validated: 0, flagged: 0, queries: 9, statements: 3 },
      error: '', inventory: { files: input.files.map((f) => ({ path: f.path, kind: f.path.endsWith('.sql') ? 'sql' : 'text', size: (f.text ?? f.base64 ?? '').length })), skipped: [], bytes_read: input.files.reduce((a, f) => a + (f.text ?? f.base64 ?? '').length, 0) },
      secret_findings: 0, secret_findings_by_rule: {}, baseline_run: second ? (bySource.get(input.source) ?? null) : null, gaps: [], model_use: { policy: 'none' }, as_of: '2026-03-14',
    };
    const diff: KnowledgeDiff = second
      ? {
          baseline_run: bySource.get(input.source) ?? null,
          artefacts: { added: [], removed: [], changed: [{ path: SQL, effect: 'facts changed' }, { path: 'docs/data_dictionary.md', effect: 'no effect on any fact' }] },
          items: {
            added: [{ key: 'concept|customers|dormant_customer', type: 'concept', title: 'dormant customer' }],
            removed: [],
            changed: [{ key: 'concept|customers|wholesale_customer', type: 'concept', title: 'wholesale customer', before: { expr: "segment_code in ('W1', 'W2')" }, after: { expr: "segment_code in ('W1', 'W2', 'W3')" }, accepted_before: 'shared:wholesale_customer@1' }],
          },
          revalidate: [{ key: 'concept|customers|wholesale_customer', reason: 'its definition changed', accepted_before: 'shared:wholesale_customer@1' }],
        }
      : { baseline_run: null, note: 'no earlier run of this source to compare with' };
    const rec: Rec = { run, items, batches, conflicts: [conflict], diff };
    run.counts = counts(rec);
    return rec;
  }

  return {
    async knowledgeRuns() {
      return [...runs.values()].map((r) => ({ id: r.run.id, source: r.run.source, status: r.run.status, created_at: r.run.created_at, created_by: r.run.created_by, counts: counts(r) }));
    },
    async knowledgeStart(input) {
      if (input.files.length === 0 && !input.archive_base64) throw new ApiError('give at least one file or an archive', 422);
      const rec = build(input, bySource.has(input.source));
      runs.set(rec.run.id, rec);
      bySource.set(input.source, rec.run.id);
      return { ...rec.run, counts: counts(rec) };
    },
    async knowledgeRun(id) {
      const r = get(id);
      return { ...r.run, counts: counts(r) };
    },
    async knowledgeQueue(id, o) {
      const r = get(id);
      const st = o?.state ?? 'all';
      let items = r.items.filter((i) => (st === 'all' ? true : i.state === st));
      if (o?.type) items = items.filter((i) => i.type === o.type);
      if (o?.tier) items = items.filter((i) => i.tier === o.tier);
      if (o?.conflictsOnly) items = items.filter((i) => i.conflicts.length > 0);
      const rank = { C: 0, B: 1, A: 2 } as const;
      items = [...items].sort((a, b) => rank[a.tier] - rank[b.tier] || b.impact - a.impact || a.confidence - b.confidence);
      const groups: Record<string, Record<string, number>> = {};
      for (const i of items) {
        const g = (groups[i.tier] ??= {});
        g[i.band] = (g[i.band] ?? 0) + 1;
      }
      return { run_id: id, groups, items: items.map(line) };
    },
    async knowledgeItem(id) {
      return { ...findItem(id)[1] };
    },
    async knowledgeAccept(id, edits) {
      const [r, it] = findItem(id);
      if (it.state !== 'pending') throw new ApiError('this item has already been decided', 409);
      if (edits) it.payload = { ...it.payload, ...edits };
      it.state = 'accepted';
      it.review_actions = [];
      // A conflicted concept is kept as a draft: accepting does not submit it.
      void r;
      return { ...it };
    },
    async knowledgeReject(id, reason) {
      const [, it] = findItem(id);
      if (it.state !== 'pending') throw new ApiError('this item has already been decided', 409);
      it.state = 'rejected';
      it.reject_reason = reason;
      it.review_actions = [];
      return { ...it };
    },
    async knowledgeBatches(id) {
      const r = get(id);
      return r.batches.map((b) => batchView(r, b, false));
    },
    async knowledgeSample(bid) {
      for (const r of runs.values()) {
        const b = r.batches.find((x) => x.id === bid);
        if (!b) continue;
        if (b.status === 'open') {
          const k = Math.min(b.item_ids.length, Math.max(3, Math.ceil(Math.sqrt(b.item_ids.length) * 1.5)));
          b.sample_ids = b.item_ids.slice(0, k);
          b.seed = 1135955882;
          b.status = 'sampled';
        }
        return batchView(r, b);
      }
      throw new ApiError('batch not found', 404);
    },
    async knowledgeQa(bid, reviews) {
      for (const r of runs.values()) {
        const b = r.batches.find((x) => x.id === bid);
        if (!b) continue;
        if (b.status === 'open') throw new ApiError('draw the sample first', 409);
        for (const v of reviews) b.reviews[v.item_id] = { verdict: v.verdict, note: v.note ?? '' };
        if (Object.keys(b.reviews).length >= b.sample_ids.length) {
          const errors = Object.values(b.reviews).filter((x) => x.verdict === 'error').length;
          if (errors > b.allowed_errors) {
            b.status = 'failed';
            for (const id of b.item_ids) {
              const it = r.items.find((x) => x.id === id);
              if (it) {
                it.tier = 'B';
                it.batch_id = null;
              }
            }
          } else b.status = 'passed';
        }
        return batchView(r, b);
      }
      throw new ApiError('batch not found', 404);
    },
    async knowledgeAcceptBatch(bid) {
      for (const r of runs.values()) {
        const b = r.batches.find((x) => x.id === bid);
        if (!b) continue;
        if (b.status !== 'passed') throw new ApiError('the QA sample has not passed, so the batch cannot be accepted', 409);
        for (const id of b.item_ids) {
          const it = r.items.find((x) => x.id === id);
          if (it && it.state === 'pending') {
            it.state = 'accepted';
            it.review_actions = [];
          }
        }
        b.status = 'accepted';
        return batchView(r, b);
      }
      throw new ApiError('batch not found', 404);
    },
    async knowledgeConflicts(id) {
      return get(id).conflicts.map((c) => ({ ...c }));
    },
    async knowledgeResolve(cid, decision, note) {
      if (!note.trim()) throw new ApiError('a decision needs a note', 422);
      for (const r of runs.values()) {
        const c = r.conflicts.find((x) => x.id === cid);
        if (!c) continue;
        c.status = 'resolved';
        c.resolution = { decision, note, by: 'mock-approver' };
        if (decision === 'code') for (const it of r.items) it.conflicts = it.conflicts.map((x) => (x.id === cid ? { ...c } : x));
        return { ...c };
      }
      throw new ApiError('conflict not found', 404);
    },
    async knowledgeCoverage(id): Promise<KnowledgeCoverage> {
      const r = get(id);
      const by_state: Record<string, number> = {};
      for (const i of r.items) by_state[`${i.type}:${i.state}`] = (by_state[`${i.type}:${i.state}`] ?? 0) + 1;
      const concepts = r.items.filter((i) => i.type === 'concept');
      return {
        run_id: id,
        concepts: { found: concepts.length, by_state, by_tier: counts(r).by_tier, blocked_unmapped: [], check_flagged: concepts.filter((c) => c.flags.length > 0).map((c) => String(c.payload.id)) },
        terms_without_code: [],
        tables_and_fields: {
          entities: { customers: { fields: 10, described: 2, used_by_a_concept: ['risk_rating', 'segment_code', 'status'], undocumented: ['country'] }, accounts: { fields: 5, described: 0, used_by_a_concept: [], undocumented: ['account_id'] } },
          undocumented_fields: ['accounts.account_id', 'customers.country'],
          code_values_without_meaning: [{ field: 'customers.customer_type', values: ['business', 'individual'] }],
        },
        code: { files_skipped: [], statements_not_analysed: [], unmapped_attributes: [], tables_read_not_supplied: ['rpt.cust_flags'], all_gaps: 1 },
        conflicts: { open: r.conflicts.filter((c) => c.status === 'open').length, items: r.conflicts.map((c) => ({ id: c.id, kind: c.kind, summary: c.summary, status: c.status })) },
        ratios: {
          fields_described: { have: 2, of: 25 },
          terms_with_code: { have: 1, of: 1 },
          concepts_accepted: { have: concepts.filter((c) => c.state === 'accepted').length, of: concepts.length },
        },
        supply_next: COVERAGE_GAPS,
      };
    },
    async knowledgeDiff(id) {
      return get(id).diff;
    },
  };
}
