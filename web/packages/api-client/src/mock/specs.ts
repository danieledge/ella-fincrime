import { EV } from './data';

// Specs as the server would send them. They carry handles and evidence ids, not data.
const prov = (node: string, engine = 'sql-warehouse') => ({ runId: 'run_mock', node, engine });

export const specStats = () => ({
  specVersion: '1.0',
  id: 'vs_stats01',
  kind: 'stat-tiles',
  title: 'ACCT_A, 1 to 14 March',
  data: { handles: ['h_stat01', 'h_stat00'] },
  evidence: [EV.flows],
  provenance: prov('choose_views', 'duckdb'),
  a11y: { summary: 'Credits of 48,200 in the window against 6,100 before. 94% left within a day. 7 counterparties.' },
  body: {
    tiles: [
      { label: 'Credits received', handle: 'h_stat01', field: 'credits_total', format: 'currency', compareTo: { handle: 'h_stat00', field: 'credits_total', label: 'the 14 days before' } },
      { label: 'Moved out within 24 hours', handle: 'h_stat01', field: 'onward_share', format: 'percent', compareTo: { handle: 'h_stat00', field: 'onward_share', label: 'the 14 days before' } },
      { label: 'Counterparties', handle: 'h_stat01', field: 'counterparties', format: 'integer' },
      { label: 'Median hours to move on', handle: 'h_stat01', field: 'hours_to_move', format: 'integer' },
    ],
  },
});

export const specSankey = (account = 'ACCT_A') => ({
  specVersion: '1.0',
  id: 'vs_flow01',
  kind: 'sankey',
  title: `Flow of funds through ${account}, 1 to 14 March`,
  caption: 'Flows under 1% of the total are hidden.',
  data: { handle: 'h_flow01', rowCount: 13, sampled: false },
  evidence: [EV.flows],
  provenance: prov('choose_views'),
  a11y: { summary: `Five sources paid ${account} 48,200 in total. 94% left to two accounts, ACCT_F (29,900) and ACCT_K (15,400).` },
  body: { source: 'counterparty_from', target: 'counterparty_to', value: 'amount_base', stages: ['origin', 'subject', 'beneficiary'], minFlowShare: 0.01, valueFormat: 'currency' },
});

export const specTimeseries = (account = 'ACCT_A') => ({
  specVersion: '1.0',
  id: 'vs_daily01',
  kind: 'timeseries',
  title: `Daily credits and debits, ${account}`,
  data: { handle: 'h_daily01', rowCount: 14, sampled: false },
  evidence: [EV.daily],
  provenance: prov('choose_views', 'duckdb'),
  a11y: { summary: 'Line chart by day. Six credits between 3 and 12 March, none above 9,800. Debits follow within a day, 45,300 in total.' },
  body: {
    x: 'day',
    series: [
      { field: 'credits', label: 'Credits', mark: 'bar', format: 'currency' },
      { field: 'debits', label: 'Debits', mark: 'line', format: 'currency' },
    ],
    band: { low: 'band_low', high: 'band_high' },
    annotations: [{ at: '2026-03-14', label: 'Alert raised' }],
  },
});

export const specTransactions = (account = 'ACCT_A') => ({
  specVersion: '1.0',
  id: 'vs_tx01',
  kind: 'table',
  title: `Transactions, ${account}`,
  data: { handle: 'h_tx01', rowCount: 12, sampled: false },
  evidence: [EV.flows],
  provenance: prov('choose_views'),
  a11y: { summary: 'Twelve transactions, six credits and six debits, 3 to 13 March.' },
  body: {
    columns: [
      { field: 'txn_date', label: 'Date', format: 'date' },
      { field: 'direction', label: 'Direction' },
      { field: 'counterparty', label: 'Counterparty', format: 'token' },
      { field: 'amount_base', label: 'Amount', format: 'currency' },
      { field: 'channel', label: 'Channel' },
    ],
    sort: { field: 'txn_date', direction: 'asc' },
    highlight: [{ field: 'amount_base', op: 'gt', value: 9000, tone: 'notice' }],
    rowEvidenceField: 'evidence_id',
    pageSize: 25,
  },
});

export const specGraph = () => ({
  specVersion: '1.0',
  id: 'vs_net01',
  kind: 'graph',
  title: 'Network of PERSON_001, two hops',
  data: { nodes: 'h_net1n', edges: 'h_net1e', nodeCount: 14, edgeCount: 18, sampled: false },
  evidence: [EV.network, EV.address, EV.device],
  provenance: prov('traverse', 'graph'),
  a11y: { summary: '14 entities. PERSON_001 shares ADDR_003 with PERSON_007. ACCT_F, ACCT_K and ACCT_B share DEV_009.' },
  body: {
    focus: ['PERSON_001'],
    layout: 'force',
    highlightPaths: [{ nodes: ['PERSON_001', 'ADDR_003', 'PERSON_007'], label: 'shared address' }],
    clusterBy: 'community',
    edgeWeight: 'amount_base',
  },
});

export const specShared = () => ({
  specVersion: '1.0',
  id: 'vs_shared01',
  kind: 'table',
  title: 'Entities sharing an address or device with the subject',
  data: { handle: 'h_net1t', rowCount: 4, sampled: false },
  evidence: [EV.address, EV.device],
  provenance: prov('traverse', 'graph'),
  a11y: { summary: 'Four entities share an address or a device with the subject network.' },
  body: {
    columns: [
      { field: 'entity', label: 'Entity', format: 'token' },
      { field: 'shares', label: 'Shared item', format: 'token' },
      { field: 'via', label: 'How' },
    ],
    rowEvidenceField: 'evidence_id',
  },
});

export const specDistribution = () => ({
  specVersion: '1.0',
  id: 'vs_dist01',
  kind: 'distribution',
  title: 'Monthly credits, same segment against all accounts',
  data: { handle: 'h_dist01', rowCount: 37, sampled: false },
  evidence: [EV.daily],
  provenance: prov('compare_to_baseline', 'duckdb'),
  a11y: { summary: 'Histogram of monthly credits. ACCT_A at 48,200 is far above the segment and the peer group.' },
  body: { field: 'monthly_credits', chart: 'histogram', bins: 10, peerGroup: { handle: 'h_dist02', field: 'monthly_credits' }, valueFormat: 'currency' },
});

export const specComparison = () => ({
  specVersion: '1.0',
  id: 'vs_cmp01',
  kind: 'comparison',
  title: 'PERSON_001 and PERSON_007',
  data: { left: 'h_cmpl01', right: 'h_cmpr01' },
  evidence: [EV.kyc],
  provenance: prov('compare', 'sql-warehouse'),
  a11y: { summary: 'Both are wholesale contractors. PERSON_001 has a higher risk rating, an older KYC refresh and more turnover.' },
  body: {
    leftLabel: 'PERSON_001',
    rightLabel: 'PERSON_007',
    flagDifferences: true,
    attributes: [
      { field: 'segment', label: 'Segment' },
      { field: 'occupation', label: 'Occupation' },
      { field: 'risk_rating', label: 'Risk rating (source)' },
      { field: 'accounts', label: 'Accounts', format: 'integer' },
      { field: 'kyc_refreshed', label: 'KYC last refreshed', format: 'date' },
      { field: 'turnover_90d', label: 'Turnover, 90 days', format: 'currency' },
      { field: 'counterparties', label: 'Counterparties', format: 'integer' },
    ],
  },
});
