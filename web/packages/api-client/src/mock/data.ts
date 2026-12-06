/**
 * Deterministic synthetic data for the mock API. Names are tokens (PERSON_001, ACCT_A, ORG_014).
 * Nothing here is random at run time: the same build shows the same figures.
 */
import type { HandleRows, Row } from '@ella/view-registry';

export const EV = {
  alert: 'EV-3f9a1c07b2d4e815',
  flows: 'EV-81aa04c2d9e7b350',
  daily: 'EV-5be2d7019c4a6f38',
  kyc: 'EV-a40c93e51f7d2b66',
  screening: 'EV-c7d15b8a02e94f13',
  network: 'EV-2d6f80b3a1c5e974',
  address: 'EV-9e03b7d46a1c58f2',
  device: 'EV-6a1f4c9d30b8e527',
  prior: 'EV-d58e2a71c60b9f43',
} as const;

export const EVIDENCE_TOOLS: Record<string, { tool: string; connector: string; rows: number }> = {
  [EV.alert]: { tool: 'alerts.get', connector: 'tm-alert-feed', rows: 1 },
  [EV.flows]: { tool: 'transactions.search', connector: 'payments-store', rows: 57 },
  [EV.daily]: { tool: 'transactions.aggregate', connector: 'payments-store', rows: 14 },
  [EV.kyc]: { tool: 'customers.get', connector: 'kyc-store', rows: 1 },
  [EV.screening]: { tool: 'screening.search', connector: 'screening-index', rows: 0 },
  [EV.network]: { tool: 'graph.traverse', connector: 'payments-store', rows: 21 },
  [EV.address]: { tool: 'customers.search', connector: 'kyc-store', rows: 2 },
  [EV.device]: { tool: 'devices.search', connector: 'channel-logs', rows: 3 },
  [EV.prior]: { tool: 'alerts.search', connector: 'tm-alert-feed', rows: 2 },
};

const NODES: Row[] = [
  { id: 'PERSON_001', label: 'PERSON_001', type: 'person', community: '1' },
  { id: 'PERSON_007', label: 'PERSON_007', type: 'person', community: '1' },
  { id: 'PERSON_019', label: 'PERSON_019', type: 'person', community: '2' },
  { id: 'PERSON_044', label: 'PERSON_044', type: 'person', community: '3' },
  { id: 'ORG_014', label: 'ORG_014', type: 'org', community: '2' },
  { id: 'ORG_031', label: 'ORG_031', type: 'org', community: '3' },
  { id: 'MERCHANT_204', label: 'MERCHANT_204', type: 'org', community: '2' },
  { id: 'ACCT_A', label: 'ACCT_A', type: 'account', community: '1' },
  { id: 'ACCT_B', label: 'ACCT_B', type: 'account', community: '2' },
  { id: 'ACCT_F', label: 'ACCT_F', type: 'account', community: '1' },
  { id: 'ACCT_K', label: 'ACCT_K', type: 'account', community: '1' },
  { id: 'ADDR_003', label: 'ADDR_003', type: 'address', community: '1' },
  { id: 'ADDR_011', label: 'ADDR_011', type: 'address', community: '3' },
  { id: 'DEV_009', label: 'DEV_009', type: 'device', community: '1' },
];

const E = (source: string, target: string, type: string, amount_base: number | null, evidence_id: string): Row => ({
  source,
  target,
  type,
  amount_base,
  evidence_id,
});

const EDGES: Row[] = [
  E('PERSON_001', 'ACCT_A', 'owns', null, EV.kyc),
  E('PERSON_007', 'ACCT_K', 'owns', null, EV.kyc),
  E('PERSON_019', 'ACCT_B', 'owns', null, EV.kyc),
  E('ORG_014', 'ACCT_A', 'pays', 19600, EV.flows),
  E('PERSON_019', 'ACCT_A', 'pays', 8400, EV.flows),
  E('MERCHANT_204', 'ACCT_A', 'pays', 7900, EV.flows),
  E('ORG_031', 'ACCT_A', 'pays', 6500, EV.flows),
  E('PERSON_044', 'ACCT_A', 'pays', 5800, EV.flows),
  E('ACCT_A', 'ACCT_F', 'pays', 29900, EV.flows),
  E('ACCT_A', 'ACCT_K', 'pays', 15400, EV.flows),
  E('PERSON_001', 'ADDR_003', 'shares_address', null, EV.address),
  E('PERSON_007', 'ADDR_003', 'shares_address', null, EV.address),
  E('PERSON_044', 'ADDR_011', 'shares_address', null, EV.address),
  E('ORG_031', 'ADDR_011', 'shares_address', null, EV.address),
  E('ACCT_F', 'DEV_009', 'shares_device', null, EV.device),
  E('ACCT_K', 'DEV_009', 'shares_device', null, EV.device),
  E('ACCT_B', 'DEV_009', 'shares_device', null, EV.device),
  E('ORG_014', 'MERCHANT_204', 'owns', null, EV.network),
];

// Credits and debits per day, 1 to 14 March. Credits total 48,200; debits total 45,300 (94%).
const CREDITS = [0, 0, 9800, 0, 8400, 9800, 0, 7900, 0, 6500, 0, 5800, 0, 0];
const DEBITS = [0, 0, 0, 9400, 0, 8300, 9200, 0, 7100, 0, 6400, 0, 4900, 0];

const day = (i: number) => `2026-03-${String(i + 1).padStart(2, '0')}`;

const DAILY: Row[] = CREDITS.map((c, i) => ({
  day: day(i),
  credits: c,
  debits: DEBITS[i],
  band_low: 0,
  band_high: 3200,
}));

const TX: Row[] = [
  ['2026-03-03', 'CR', 'ORG_014', 9800],
  ['2026-03-04', 'DR', 'ACCT_F', 9400],
  ['2026-03-05', 'CR', 'PERSON_019', 8400],
  ['2026-03-06', 'CR', 'ORG_014', 9800],
  ['2026-03-06', 'DR', 'ACCT_K', 8300],
  ['2026-03-07', 'DR', 'ACCT_F', 9200],
  ['2026-03-08', 'CR', 'MERCHANT_204', 7900],
  ['2026-03-09', 'DR', 'ACCT_K', 7100],
  ['2026-03-10', 'CR', 'ORG_031', 6500],
  ['2026-03-11', 'DR', 'ACCT_F', 6400],
  ['2026-03-12', 'CR', 'PERSON_044', 5800],
  ['2026-03-13', 'DR', 'ACCT_F', 4900],
].map(([txn_date, direction, counterparty, amount_base]) => ({
  txn_date,
  direction,
  counterparty,
  amount_base,
  channel: 'FPS',
  evidence_id: EV.flows,
}));

const FLOWS: Row[] = [
  ['ORG_014', 'ACCT_A', 9800],
  ['ORG_014', 'ACCT_A', 9800],
  ['PERSON_019', 'ACCT_A', 8400],
  ['MERCHANT_204', 'ACCT_A', 7900],
  ['ORG_031', 'ACCT_A', 6500],
  ['PERSON_044', 'ACCT_A', 5800],
  ['ACCT_A', 'ACCT_F', 9400],
  ['ACCT_A', 'ACCT_F', 9200],
  ['ACCT_A', 'ACCT_F', 6400],
  ['ACCT_A', 'ACCT_F', 4900],
  ['ACCT_A', 'ACCT_K', 8300],
  ['ACCT_A', 'ACCT_K', 7100],
  ['ACCT_A', 'MERCHANT_204', 120], // small refund-like flow, hidden by the minimum share
].map(([counterparty_from, counterparty_to, amount_base]) => ({ counterparty_from, counterparty_to, amount_base }));

/** Linear congruential generator so "random" fixture values are the same on every run. */
function lcg(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

function turnover(n: number, seed: number, centre: number, spread: number): Row[] {
  const r = lcg(seed);
  return Array.from({ length: n }, (_, i) => {
    // Sum of three uniforms gives a bell shape; round to 100.
    const u = (r() + r() + r()) / 3;
    return { account: `ACCT_${String(i + 1).padStart(3, '0')}`, monthly_credits: Math.max(200, Math.round((centre + (u - 0.5) * spread) / 100) * 100) };
  });
}

const SEGMENT = [...turnover(36, 11, 6000, 9000), { account: 'ACCT_A', monthly_credits: 48200 }];
const PEERS = turnover(120, 29, 5200, 11000);

const COMPARE_LEFT: Row[] = [
  {
    segment: 'Wholesale', risk_rating: 'High', accounts: 3, kyc_refreshed: '2024-01-09', turnover_90d: 212400, occupation: 'Contractor', counterparties: 41,
  },
];
const COMPARE_RIGHT: Row[] = [
  {
    segment: 'Wholesale', risk_rating: 'Medium', accounts: 2, kyc_refreshed: '2025-10-02', turnover_90d: 38900, occupation: 'Contractor', counterparties: 12,
  },
];

const SHARED: Row[] = [
  { entity: 'PERSON_007', shares: 'ADDR_003', via: 'Shared address', evidence_id: EV.address },
  { entity: 'ACCT_K', shares: 'DEV_009', via: 'Shared device', evidence_id: EV.device },
  { entity: 'ACCT_F', shares: 'DEV_009', via: 'Shared device', evidence_id: EV.device },
  { entity: 'ACCT_B', shares: 'DEV_009', via: 'Shared device', evidence_id: EV.device },
];

const STAT_NOW: Row[] = [{ credits_total: 48200, onward_share: 0.94, counterparties: 7, hours_to_move: 18 }];
const STAT_PRIOR: Row[] = [{ credits_total: 6100, onward_share: 0.31, counterparties: 4, hours_to_move: 96 }];

const HANDLES: Record<string, Row[]> = {
  h_stat01: STAT_NOW,
  h_stat00: STAT_PRIOR,
  h_flow01: FLOWS,
  h_daily01: DAILY,
  h_tx01: TX,
  h_net1n: NODES,
  h_net1e: EDGES,
  h_net1t: SHARED,
  h_dist01: SEGMENT,
  h_dist02: PEERS,
  h_cmpl01: COMPARE_LEFT,
  h_cmpr01: COMPARE_RIGHT,
};

export function mockHandleRows(handle: string, limit?: number): HandleRows | null {
  const rows = HANDLES[handle];
  if (!rows) return null;
  const cut = limit ? rows.slice(0, limit) : rows;
  const first = rows[0] ?? {};
  return {
    handle,
    columns: Object.keys(first).map((field) => ({ field })),
    rows: cut,
    rowCount: rows.length,
    truncated: cut.length < rows.length,
  };
}

export const SUMMARY = {
  credits: CREDITS.reduce((a, b) => a + b, 0),
  debits: DEBITS.reduce((a, b) => a + b, 0),
};
