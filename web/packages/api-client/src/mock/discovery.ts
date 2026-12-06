import type { DiscoveryProposal } from '../types';

export const DISCOVERY: DiscoveryProposal = {
  source: 'payments-store (SQL, read-only account)',
  scanned: '14 tables, 212 columns, sampled 1,000 rows each',
  steps: [
    { id: 'connect', label: 'Connect', state: 'done' },
    { id: 'scope', label: 'Scope', state: 'done' },
    { id: 'discover', label: 'Discover', state: 'done' },
    { id: 'review', label: 'Review mapping', state: 'current' },
    { id: 'activate', label: 'Activate', state: 'todo' },
  ],
  readiness: [
    { label: 'Fields mapped', value: '9 of 11' },
    { label: 'Awaiting review', value: '6' },
    { label: 'Low confidence', value: '2' },
    { label: 'Null rate above 5%', value: '1 field' },
  ],
  mappings: [
    { id: 'm1', source_field: 'txn.posted_dt', canonical_field: 'transaction.booked_at', band: 'high', reason: 'Name and type match; values are ISO dates in the sampled range.', samples: ['2026-03-03', '2026-03-04', '2026-03-06'], status: 'proposed' },
    { id: 'm2', source_field: 'txn.amt', canonical_field: 'transaction.amount', band: 'high', reason: 'Decimal, two places, no negatives in the sample.', samples: ['9800.00', '8400.00', '7900.00'], status: 'proposed' },
    { id: 'm3', source_field: 'txn.ccy', canonical_field: 'transaction.currency', band: 'high', reason: 'Three-letter codes, all in the ISO 4217 list.', samples: ['GBP', 'GBP', 'EUR'], status: 'proposed' },
    { id: 'm4', source_field: 'txn.dir_cd', canonical_field: 'transaction.direction', band: 'moderate', reason: 'Two values, C and D. Direction (credit or debit) is assumed from the letters.', samples: ['C', 'D', 'C'], status: 'proposed' },
    { id: 'm5', source_field: 'txn.cpty_ref', canonical_field: 'transaction.counterparty_id', band: 'moderate', reason: 'Joins to 91% of party records. The other 9% are free text.', samples: ['PARTY_0041', 'PARTY_0207', 'free text'], status: 'proposed' },
    { id: 'm6', source_field: 'acct.open_dt', canonical_field: 'account.opened_on', band: 'high', reason: 'ISO dates, none after today.', samples: ['2019-05-17', '2024-11-02'], status: 'approved' },
    { id: 'm7', source_field: 'acct.sts', canonical_field: 'account.status', band: 'low', reason: 'Codes 1 to 4 with no dictionary. Meaning is guessed from counts.', samples: ['1', '1', '3'], status: 'proposed' },
    { id: 'm8', source_field: 'cust.risk_cd', canonical_field: 'customer.risk_rating', band: 'low', reason: 'Codes A to C. The scale direction cannot be told from the data.', samples: ['A', 'C', 'B'], status: 'proposed' },
    { id: 'm9', source_field: 'cust.ref_no', canonical_field: 'customer.id', band: 'high', reason: 'Unique, never null, joins to accounts.', samples: ['CUST_0001', 'CUST_0002'], status: 'approved' },
  ],
};
