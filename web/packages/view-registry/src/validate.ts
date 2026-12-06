import Ajv2020 from 'ajv/dist/2020.js';
import type { ErrorObject } from 'ajv';
import common from '../../../../schemas/view-spec/common.schema.json';
import envelope from '../../../../schemas/view-spec/envelope.schema.json';
import table from '../../../../schemas/view-spec/table.schema.json';
import statTiles from '../../../../schemas/view-spec/stat-tiles.schema.json';
import timeseries from '../../../../schemas/view-spec/timeseries.schema.json';
import sankey from '../../../../schemas/view-spec/sankey.schema.json';
import graph from '../../../../schemas/view-spec/graph.schema.json';
import distribution from '../../../../schemas/view-spec/distribution.schema.json';
import comparison from '../../../../schemas/view-spec/comparison.schema.json';
import type { Kind, ViewSpec } from './types';

// These are the same files the server validates against (schemas/view-spec/). They are bundled,
// not fetched, so the browser and server cannot drift apart without a rebuild.
const KIND_SCHEMAS: Record<Kind, object> = {
  table,
  'stat-tiles': statTiles,
  timeseries,
  sankey,
  graph,
  distribution,
  comparison,
};

const ajv = new Ajv2020({ allErrors: true, strict: false });
ajv.addFormat('date', /^\d{4}-\d{2}-\d{2}$/);
ajv.addSchema(common);
ajv.addSchema(envelope);
for (const s of Object.values(KIND_SCHEMAS)) ajv.addSchema(s);

export const KINDS = Object.keys(KIND_SCHEMAS) as Kind[];

export type ValidationResult =
  | { ok: true; spec: ViewSpec }
  | { ok: false; kind: string | null; errors: string[] };

function describe(e: ErrorObject): string {
  const where = e.instancePath || '(root)';
  return `${where} ${e.message ?? 'is invalid'}`;
}

/** Validate a spec received from the stream against the schema for its kind. Never throws. */
export function validateSpec(raw: unknown): ValidationResult {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return { ok: false, kind: null, errors: ['spec is not an object'] };
  }
  const kind = (raw as { kind?: unknown }).kind;
  if (typeof kind !== 'string' || !(KINDS as string[]).includes(kind)) {
    return { ok: false, kind: typeof kind === 'string' ? kind : null, errors: [`unknown kind "${String(kind)}"`] };
  }
  const id = (KIND_SCHEMAS[kind as Kind] as { $id: string }).$id;
  const validate = ajv.getSchema(id);
  if (!validate) return { ok: false, kind, errors: ['no schema loaded for this kind'] };
  if (validate(raw)) return { ok: true, spec: raw as ViewSpec };
  return { ok: false, kind, errors: (validate.errors ?? []).slice(0, 8).map(describe) };
}
