import { ApiError } from '../types';
import type {
  ActivationResult,
  MappingVersion,
  ReleaseState,
  ShadowComparison,
  ShadowExample,
  ShadowGates,
  ShadowPolicy,
  ShadowRelease,
  ShadowReport,
  ShadowStartInput,
} from '../sources';
import { isAdmin, isApprover, isInvestigator, type WhoFn } from './who';

const FLOORS: ShadowGates = { min_compared: 30, min_agreement: 0.99, max_shadow_error_rate: 0.01, max_cost_ratio: 5, max_latency_ratio: null };
const AT = '2026-03-14T10:42:00+00:00';
const SNAPSHOT = {
  state: 'ok',
  write_access: false,
  privileges: [],
  fingerprint: null,
  acknowledged_by: null,
  acknowledged_at: null,
  expires_at: null,
  reason: null,
  verified: true,
};

interface Rec {
  rel: ShadowRelease;
  fetched: number;
  history: NonNullable<ShadowRelease['history']>;
}

/** Offline stand-in for the release routes. The rules are the server's: administrators start shadow, only an approver who is not the author or a reviewer promotes, and only on a passing report.
 *  There is no real traffic here, so each report read adds a batch of simulated comparisons. The first
 *  mapping version agrees with the reference; later ones disagree on amounts, so the failing case can be seen. */
export function createMockShadow(
  who: WhoFn,
  versions: Map<string, MappingVersion[]>,
  runs: { reviewers: (runId: string) => string[]; creator: (runId: string) => string },
  policy: { required: boolean },
) {
  const recs = new Map<string, Rec>();
  let n = 0;

  const get = (id: string) => {
    const r = recs.get(id);
    if (!r) throw new ApiError('no such release', 404);
    return r;
  };
  const need = (ok: boolean, msg: string) => {
    if (!ok) throw new ApiError(msg, 403);
  };
  const step = (r: Rec, to: ReleaseState, note = '', reportId: string | null = null) => {
    r.history.push({ from_state: r.rel.state, to_state: to, by: who().subject, at: AT, note, report_id: reportId });
    r.rel.state = to;
  };
  const move = (r: Rec): ShadowRelease => ({ ...r.rel, history: [...r.history], counters: counters(r) });
  const counters = (r: Rec): Record<string, number> => {
    const seen = r.fetched * 16;
    return r.rel.state === 'draft' ? {} : { asks_seen: seen, asks_sampled: seen };
  };

  function report(r: Rec): ShadowReport {
    const bad = r.rel.version !== '1.0.0';
    const compared = Math.min(r.fetched * 16, 160);
    const disagreed = bad ? Math.round(compared * 0.16) : 0;
    const agreed = compared - disagreed;
    const rate = compared ? agreed / compared : 0;
    const gates = r.rel.gates ?? FLOORS;
    const checks = [
      { name: 'reference', ok: true, detail: 'there is a path to compare with' },
      { name: 'compared', ok: compared >= gates.min_compared, detail: `${compared} queries compared, at least ${gates.min_compared} needed` },
      { name: 'agreement', ok: compared > 0 && rate >= gates.min_agreement, detail: `agreement ${(rate * 100).toFixed(2)}%, at least ${(gates.min_agreement * 100).toFixed(2)}% needed` },
      { name: 'errors', ok: true, detail: `the mapping refused or failed on 0 of ${compared} queries (0.00%); at most 1.00% allowed` },
      { name: 'cost', ok: true, detail: 'the mapping issues 1.0 source queries per reference query; at most 5.0 allowed' },
    ];
    const examples: ShadowExample[] = bad && disagreed
      ? [
          { kind: 'value_differs', label: 'flow by country', entity: 'transactions', reference: { counterparty_country: 'GB', n: '12', total: '9{4}.9{2}' }, shadow: { counterparty_country: 'GB', n: '12', total: '9{5}.9{2}' }, note: 'total: shadow is 10 times the reference', ask_run_id: 'ask_mock0001', at: AT },
          { kind: 'value_differs', label: 'flow by country', entity: 'transactions', reference: { counterparty_country: 'FR', n: '4', total: '9{3}.9{2}' }, shadow: { counterparty_country: 'FR', n: '4', total: '9{4}.9{2}' }, note: 'total: shadow is 10 times the reference', ask_run_id: 'ask_mock0002', at: AT },
        ]
      : [];
    return {
      release_id: r.rel.release_id,
      connector_id: r.rel.connector_id,
      version: r.rel.version,
      state: r.rel.state,
      generated_at: AT,
      reference: 'oracle',
      sample_rate: r.rel.settings?.sample_rate ?? null,
      window: { first: compared ? AT : null, last: compared ? AT : null },
      gates,
      asks: { seen: compared, sampled: compared, dropped_busy: 0, without_reference: 0 },
      queries: { compared, agreed, disagreed, shadow_errors: 0, reference_errors: 0 },
      agreement: { rate: Math.round(rate * 10000) / 10000, wilson_low: Math.round(Math.max(0, rate - 0.06) * 10000) / 10000, wilson_high: 1 },
      disagreement_kinds: disagreed ? { values: disagreed } : {},
      fields_not_mapped: ['customers.occupation'],
      cost: { reference_queries: compared, shadow_queries: compared, reference_rows: compared * 7, shadow_rows: compared * 7, queries_ratio: 1, rows_ratio: 1 },
      latency_ms: { reference: { mean: 5.3, p50: 5.4, p95: 6.7 }, shadow: { mean: 3.9, p50: 3.7, p95: 5.2 }, p95_ratio: 0.78 },
      examples,
      checks,
      passing: checks.every((c) => c.ok),
    };
  }

  return {
    async shadowPolicy(): Promise<ShadowPolicy> {
      return { default_sample_rate: 0.2, floors: FLOORS, required: policy.required };
    },
    async shadowReleases(cid?: string) {
      need(isInvestigator(who()), 'Your role does not allow this.');
      return [...recs.values()].filter((r) => !cid || r.rel.connector_id === cid).map((r) => ({ ...r.rel, counters: counters(r) }));
    },
    async shadowRelease(id: string) {
      need(isInvestigator(who()), 'Your role does not allow this.');
      const r = get(id);
      if (r.rel.state === 'shadow') r.fetched += 1; // simulated traffic: one batch per read
      return { ...move(r), ...(r.rel.gates ? { report: report(r) } : {}) };
    },
    async shadowCreate(cid: string, version: string, note = '') {
      need(isAdmin(who()), 'Your role does not allow this.');
      const v = (versions.get(cid) ?? []).find((x) => x.version === version);
      if (!v) throw new ApiError('no such approved mapping version', 404);
      if ([...recs.values()].some((r) => r.rel.connector_id === cid && r.rel.version === version && (r.rel.state === 'draft' || r.rel.state === 'shadow'))) {
        throw new ApiError(`${version} already has an open release`, 409);
      }
      const id = `MR-mock${String(++n).padStart(4, '0')}`;
      const rel: ShadowRelease = {
        release_id: id,
        connector_id: cid,
        version,
        content_hash: v.content_hash,
        run_id: v.run_id,
        author: runs.creator(v.run_id),
        reviewers: runs.reviewers(v.run_id),
        approved_by: v.approved_by ?? 'mock-approver',
        approved_at: v.approved_at ?? AT,
        created_by: who().subject,
        created_at: AT,
        shadow_skipped: false,
        state: 'draft',
        activated_by: null,
        activated_at: null,
        promoted_by: null,
        promoted_at: null,
        retired_by: null,
        retired_at: null,
        retire_reason: null,
        privilege_snapshot: null,
        settings: null,
        gates: null,
        reference_kind: null,
        counters: {},
      };
      const r: Rec = { rel, fetched: 0, history: [{ from_state: null, to_state: 'draft', by: who().subject, at: AT, note, report_id: null }] };
      recs.set(id, r);
      return move(r);
    },
    async shadowStart(id: string, input: ShadowStartInput) {
      need(isAdmin(who()), 'Your role does not allow this.');
      const r = get(id);
      if (r.rel.state !== 'draft') throw new ApiError(`only a draft release can start shadow; this one is ${r.rel.state}`, 409);
      const rate = input.sample_rate ?? 0.2;
      if (!(rate > 0 && rate <= 1)) throw new ApiError('the sample rate is above 0 and at most 1', 422);
      if ((input.min_compared ?? FLOORS.min_compared) < FLOORS.min_compared) throw new ApiError("the pass criteria cannot be looser than this deployment's minimum", 422);
      if ([...recs.values()].some((x) => x !== r && x.rel.connector_id === r.rel.connector_id && x.rel.state === 'shadow')) {
        throw new ApiError('another release is already in shadow on this connector', 409);
      }
      step(r, 'shadow');
      Object.assign(r.rel, {
        activated_by: who().subject,
        activated_at: AT,
        privilege_snapshot: { ...SNAPSHOT },
        settings: { sample_rate: rate, max_queries_per_ask: 6 },
        gates: { ...FLOORS, min_compared: input.min_compared ?? FLOORS.min_compared },
        reference_kind: 'oracle',
      });
      return move(r);
    },
    async shadowRate(id: string, rate: number) {
      need(isAdmin(who()), 'Your role does not allow this.');
      const r = get(id);
      if (r.rel.state !== 'shadow') throw new ApiError('the sample rate can change only while a release is in shadow', 409);
      if (!(rate >= 0 && rate <= 1)) throw new ApiError('the sample rate is between 0 and 1', 422);
      r.rel.settings = { sample_rate: rate, max_queries_per_ask: 6 };
      return move(r);
    },
    async shadowReport(id: string) {
      need(isInvestigator(who()), 'Your role does not allow this.');
      const r = get(id);
      if (r.rel.state === 'draft') throw new ApiError('shadow has not started', 409);
      if (r.rel.state === 'shadow') r.fetched += 1; // simulated traffic: one batch per read
      return report(r);
    },
    async shadowComparisons(id: string, outcome?: ShadowComparison['outcome']) {
      need(isInvestigator(who()), 'Your role does not allow this.');
      const rep = report(get(id));
      const rows: ShadowComparison[] = rep.examples.map((e, i) => ({
        id: i + 1,
        ask_run_id: e.ask_run_id ?? '',
        ordinal: 0,
        at: AT,
        label: e.label,
        entity: e.entity,
        tool: 'query_aggregate',
        outcome: 'disagree',
        kind: 'values',
        reference_kind: 'oracle',
        ref_queries: 1,
        ref_rows: 7,
        ref_ms: 5,
        shadow_queries: 1,
        shadow_rows: 7,
        shadow_ms: 4,
        examples: [e],
      }));
      return outcome && outcome !== 'disagree' ? [] : rows;
    },
    async shadowPromote(id: string, note = '') {
      const w = who();
      const r = get(id);
      need(isApprover(w), 'the approver role is needed to promote a release');
      need(w.subject !== r.rel.author && !r.rel.reviewers.includes(w.subject), 'the person who promotes must be someone other than the author of the mapping or anyone who reviewed it');
      if (r.rel.state !== 'shadow') throw new ApiError(`only a release in shadow can be promoted; this one is ${r.rel.state}`, 409);
      const rep = report(r);
      if (!rep.passing) throw new ApiError(`the shadow report does not pass: ${rep.checks.filter((c) => !c.ok).map((c) => c.detail).join('; ')}`, 409);
      for (const o of recs.values()) {
        if (o !== r && o.rel.connector_id === r.rel.connector_id && o.rel.state === 'live') {
          step(o, 'retired', `replaced by ${id}`);
          Object.assign(o.rel, { retired_by: w.subject, retired_at: AT, retire_reason: `replaced by ${id}` });
        }
      }
      step(r, 'live', note, `SR-mock${r.fetched}`);
      Object.assign(r.rel, { promoted_by: w.subject, promoted_at: AT, privilege_at_promotion: { ...SNAPSHOT } });
      for (const v of versions.get(r.rel.connector_id) ?? []) v.state = v.version === r.rel.version ? 'active' : v.state === 'active' ? 'superseded' : v.state;
      return { ...move(r), ask_bound: true };
    },
    async shadowRetire(id: string, reason: string) {
      need(isAdmin(who()), 'Your role does not allow this.');
      if (reason.trim().length < 3) throw new ApiError('give a reason', 422);
      const r = get(id);
      if (r.rel.state === 'retired') throw new ApiError('this release is already retired', 409);
      if (r.rel.state === 'live') for (const v of versions.get(r.rel.connector_id) ?? []) if (v.version === r.rel.version) v.state = 'approved';
      step(r, 'retired', reason);
      Object.assign(r.rel, { retired_by: who().subject, retired_at: AT, retire_reason: reason });
      return move(r);
    },
    /** Direct activation leaves a live release marked as having skipped shadow. */
    recordDirect(cid: string, version: string, res: ActivationResult) {
      const v = (versions.get(cid) ?? []).find((x) => x.version === version);
      if (!v) return;
      for (const o of recs.values()) if (o.rel.connector_id === cid && o.rel.state === 'live') step(o, 'retired', 'replaced');
      const id = `MR-mock${String(++n).padStart(4, '0')}`;
      const rel: ShadowRelease = {
        release_id: id, connector_id: cid, version, content_hash: v.content_hash, run_id: v.run_id,
        author: runs.creator(v.run_id), reviewers: runs.reviewers(v.run_id), approved_by: v.approved_by ?? '', approved_at: v.approved_at ?? AT,
        created_by: who().subject, created_at: AT, shadow_skipped: true, state: 'live', activated_by: who().subject, activated_at: AT,
        promoted_by: who().subject, promoted_at: AT, retired_by: null, retired_at: null, retire_reason: null,
        privilege_snapshot: { ...SNAPSHOT }, settings: null, gates: null, reference_kind: null, counters: {},
      };
      recs.set(id, { rel, fetched: 0, history: [{ from_state: null, to_state: 'live', by: who().subject, at: AT, note: 'activated without a shadow period', report_id: null }] });
      void res;
    },
    recordDirectOff(cid: string) {
      for (const o of recs.values()) if (o.rel.connector_id === cid && o.rel.state === 'live') {
        step(o, 'retired', 'deactivated');
        Object.assign(o.rel, { retired_by: who().subject, retired_at: AT, retire_reason: 'deactivated' });
      }
    },
  };
}
