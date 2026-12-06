import { EV, EVIDENCE_TOOLS } from './data';
import type { Alert, Claim, IndicatorHit, Recommendation } from '../types';

/** The full record the mock triage run produces, before the workspace decides what to show. */
export interface MockTriage {
  run_id: string;
  alert_id: string;
  status: string;
  recommendation: Recommendation;
  claims: Claim[];
  indicator_hits: IndicatorHit[];
  not_evaluated: string[];
  evidence: { evidence_id: string; tool: string; content_hash: string; row_count: number }[];
  coverage: Record<string, string>;
}

export const ALERTS: Alert[] = [
  ['ALT-0001', 'RAPID-MOVEMENT', 'PERSON_001', 'ACCT_A', '2026-03-14', 0.91],
  ['ALT-0002', 'STRUCT-CASH', 'ORG_014', 'ACCT_D', '2026-03-14', 0.84],
  ['ALT-0003', 'HIGH-RISK-GEO', 'PERSON_033', 'ACCT_G', '2026-03-14', 0.77],
  ['ALT-0004', 'WATCHLIST-PAYMENT', 'ORG_020', 'ACCT_H', '2026-03-13', 0.88],
  ['ALT-0005', 'RAPID-MOVEMENT', 'PERSON_052', 'ACCT_M', '2026-03-13', 0.69],
  ['ALT-0006', 'STRUCT-CASH', 'PERSON_061', 'ACCT_N', '2026-03-13', 0.73],
  ['ALT-0007', 'HIGH-RISK-GEO', 'ORG_027', 'ACCT_P', '2026-03-12', 0.81],
  ['ALT-0008', 'RAPID-MOVEMENT', 'PERSON_070', 'ACCT_Q', '2026-03-12', 0.66],
].map(([alert_id, scenario, customer_id, account_id, created_date, score]) => ({
  alert_id: String(alert_id),
  scenario: String(scenario),
  customer_id: String(customer_id),
  account_id: String(account_id),
  created_date: String(created_date),
  window_start: '2026-03-01',
  window_end: '2026-03-14',
  score: Number(score),
  status: 'open',
}));

const RULE_TEXT: Record<string, string> = {
  'RAPID-MOVEMENT': 'Large inbound funds moved out again within days.',
  'STRUCT-CASH': 'Repeated cash deposits just under the reporting threshold.',
  'HIGH-RISK-GEO': 'Payments to jurisdictions on the high-risk list.',
  'WATCHLIST-PAYMENT': 'Payment to a counterparty that matches the watchlist.',
};

export const ruleText = (r: string) => RULE_TEXT[r] ?? 'No description for this rule.';

const claim = (id: string, text: string, evidence_ids: string[], polarity: Claim['polarity'], material = true): Claim => ({
  id,
  text,
  kind: 'quantitative',
  evidence_ids,
  polarity,
  material,
  verification: 'verified',
  reason: '',
});

const ref = (id: string) => {
  const t = EVIDENCE_TOOLS[id] ?? { tool: 'unknown', rows: 0 };
  return { evidence_id: id, tool: t.tool, content_hash: id.slice(3).padEnd(64, '0'), row_count: t.rows };
};

export function mockTriage(alertId: string): MockTriage | null {
  const alert = ALERTS.find((a) => a.alert_id === alertId);
  if (!alert) return null;
  const first = alertId === 'ALT-0001';
  const closeIt = ['ALT-0002', 'ALT-0006'].includes(alertId);
  const claims: Claim[] = first
    ? [
        claim('c1', 'Six credits totalling 48,200 arrived between 3 and 12 March.', [EV.daily], 'neutral'),
        claim('c2', '94% of the credited amount left the account within 24 hours.', [EV.flows], 'supports_suspicion'),
        claim('c3', 'Funds went to two accounts, ACCT_F and ACCT_K, which share one device (DEV_009).', [EV.device, EV.flows], 'supports_suspicion'),
        claim('c4', 'PERSON_001 shares an address with PERSON_007, who owns ACCT_K.', [EV.address], 'supports_suspicion'),
        claim('c5', 'The declared occupation, contractor, fits irregular income.', [EV.kyc], 'mitigates'),
        claim('c6', 'Two earlier alerts on this subject were closed as false positives.', [EV.prior], 'mitigates', false),
        claim('c7', 'The rule fired on a threshold of 80%; the observed share was 94%.', [EV.alert], 'neutral', false),
      ]
    : [
        claim('c1', `The rule ${alert.scenario} fired on ${alert.account_id}. ${ruleText(alert.scenario)}`, [EV.alert], 'neutral', false),
        closeIt
          ? claim('c2', 'The activity matches the customer profile held at onboarding.', [EV.kyc], 'mitigates')
          : claim('c2', 'The pattern in the window differs from the account history.', [EV.daily], 'supports_suspicion'),
        claim('c3', 'No screening match was found for the counterparties in the window.', [EV.screening], 'mitigates', false),
      ];
  const hits: IndicatorHit[] = first
    ? [
        { indicator_id: 'RAPID-MOVEMENT-01', pack_version: 'ind-pack/0.1.0', strength: 'high', hard: false, polarity: 'supports_suspicion', evidence_ids: [EV.flows], metrics: { onward_share: 0.94, threshold: 0.8 } },
        { indicator_id: 'SHARED-DEVICE-02', pack_version: 'ind-pack/0.1.0', strength: 'medium', hard: false, polarity: 'supports_suspicion', evidence_ids: [EV.device], metrics: { accounts_on_device: 3 } },
      ]
    : [];
  const disposition = first ? 'ESCALATE' : closeIt ? 'CLOSE_FALSE_POSITIVE' : 'REQUEST_INFORMATION';
  const evidence = [...new Set(claims.flatMap((c) => c.evidence_ids))].map(ref);
  return {
    run_id: `run_mock_${alertId.slice(-4)}`,
    alert_id: alertId,
    status: first ? 'needs_human' : 'completed',
    recommendation: {
      disposition,
      proposed_disposition: disposition,
      floor_applied: [],
      rationale_claim_ids: claims.filter((c) => c.polarity === 'supports_suspicion').map((c) => c.id),
      mitigating_claim_ids: claims.filter((c) => c.polarity === 'mitigates').map((c) => c.id),
      indicator_hit_ids: hits.map((h) => h.indicator_id),
      gaps: first ? ['Source of funds for the two largest credits is not available.', 'Adverse media source did not answer.'] : [],
      limitations: ['Advisory only. The investigator decides and acts in the firm\'s own systems.', 'Mock data: synthetic and fixed.'],
      pins: { model_id: 'mock-model', prompt_version: 'p0', rubric_version: 'r0', indicator_pack_version: 'ind-pack/0.1.0', graph_version: 'g0' },
      evidence_manifest_hash: 'mock0000',
      needs_human: first,
      confidence: first
        ? { band: 'moderate', reasons: ['Source of funds for two credits is not available.', 'KYC record was last refreshed 26 months ago.'] }
        : { band: 'high', reasons: ['All mandatory evidence was obtained.'] },
    },
    claims,
    indicator_hits: hits,
    not_evaluated: first ? ['ADVERSE-MEDIA-01'] : [],
    evidence,
    coverage: { alert: 'ok', kyc: 'ok', transactions: 'ok', screening: first ? 'failed' : 'ok' },
  };
}
