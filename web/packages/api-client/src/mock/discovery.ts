import type { MappingReview } from '../types';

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
