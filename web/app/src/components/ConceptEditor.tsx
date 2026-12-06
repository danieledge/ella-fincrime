import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import type { ConceptDraft } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { useApi } from '../api';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');
const ENTITIES = ['customers', 'accounts', 'transactions'];
const OPS = [
  { id: 'in', label: 'is one of' },
  { id: 'eq', label: 'is' },
  { id: 'ne', label: 'is not' },
  { id: 'gte', label: 'is at least' },
  { id: 'lte', label: 'is at most' },
];

const slug = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40) || 'my_term';
const scalar = (v: string): string | number => (v.trim() !== '' && !Number.isNaN(Number(v)) ? Number(v) : v.trim());

/** The form's three condition fields, read back from a definition that has one simple condition. */
function readExpr(expr: Record<string, unknown> | undefined): { op: string; field: string; value: string } {
  const [op, body] = Object.entries(expr ?? {})[0] ?? ['in', {}];
  const b = body as { field?: string; value?: unknown; values?: unknown[] };
  return { op, field: b.field ?? '', value: b.values ? b.values.join(', ') : b.value === undefined ? '' : String(b.value) };
}

function buildExpr(op: string, field: string, value: string): Record<string, unknown> {
  if (op === 'in') return { in: { field, values: value.split(',').map((x) => scalar(x)).filter((x) => x !== '') } };
  return { [op]: { field, value: scalar(value) } };
}

/** Whether a definition has the one-condition shape this form can show. Anything else is kept as it is and not edited here. */
export function isSimple(expr: Record<string, unknown> | undefined): boolean {
  const keys = Object.keys(expr ?? {});
  return keys.length === 1 && OPS.some((o) => o.id === keys[0]);
}

/**
 * A small form for a definition: a name, what else it is called, the kind of record and one condition. The server
 * checks it, counts what it would select and compiles it. Nothing is shared by this form: a definition saved here is
 * a personal draft, usable at once and labelled as a draft. Sharing needs an approver.
 */
export function ConceptEditor({
  term,
  initial,
  submitLabel,
  busy,
  onSubmit,
  onCancel,
}: {
  term: string;
  initial?: ConceptDraft;
  submitLabel: string;
  busy?: boolean;
  onSubmit: (d: ConceptDraft) => void;
  onCancel?: () => void;
}) {
  const api = useApi();
  const start = readExpr(initial?.expr);
  const [label, setLabel] = useState(initial?.label ?? term);
  const [syn, setSyn] = useState((initial?.synonyms ?? []).join(', '));
  const [entity, setEntity] = useState(initial?.entity ?? 'customers');
  const [desc, setDesc] = useState(initial?.description ?? '');
  const [op, setOp] = useState(start.op);
  const [field, setField] = useState(start.field);
  const [value, setValue] = useState(start.value);
  const fields = useQuery({ queryKey: ['fields', api.mode], queryFn: () => api.fieldsByEntity(), retry: false, staleTime: Infinity });
  const known = fields.data?.[entity] ?? [];
  const draft = (): ConceptDraft => ({
    id: initial?.id ?? slug(label),
    entity,
    label: label.trim(),
    synonyms: syn.split(',').map((x) => x.trim()).filter(Boolean),
    description: desc.trim(),
    expr: buildExpr(op, field.trim(), value),
  });
  const complete = label.trim() !== '' && field.trim() !== '' && value.trim() !== '';
  const preview = useMutation({ mutationFn: () => api.previewConcept(draft()) });
  const dl = `fields-${entity}`;
  return (
    <form
      className="concept-editor"
      aria-label={`Definition of ${term}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (complete && !busy) onSubmit(draft());
      }}
    >
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 8 }}>
        <div>
          <label className="lbl" htmlFor="cd-label">Name</label>
          <input id="cd-label" className="field" style={{ width: '100%' }} value={label} onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div>
          <label className="lbl" htmlFor="cd-syn">Also called (commas)</label>
          <input id="cd-syn" className="field" style={{ width: '100%' }} value={syn} onChange={(e) => setSyn(e.target.value)} />
        </div>
        <div>
          <label className="lbl" htmlFor="cd-entity">Applies to</label>
          <select id="cd-entity" className="field" style={{ width: '100%' }} value={entity} onChange={(e) => setEntity(e.target.value)}>
            {ENTITIES.map((x) => <option key={x}>{x}</option>)}
          </select>
        </div>
      </div>
      <fieldset style={{ border: 0, padding: 0, margin: '8px 0 0' }}>
        <legend className="small" style={{ fontWeight: 600 }}>It means a record where</legend>
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(140px, 1fr) auto minmax(140px, 1fr)', gap: 8, alignItems: 'end' }}>
          <div>
            <label className="lbl" htmlFor="cd-field">Field</label>
            <input id="cd-field" className="field" style={{ width: '100%' }} list={dl} value={field} onChange={(e) => setField(e.target.value)} />
            <datalist id={dl}>{known.map((f) => <option key={f} value={f} />)}</datalist>
          </div>
          <div>
            <label className="lbl" htmlFor="cd-op">Condition</label>
            <select id="cd-op" className="field" value={op} onChange={(e) => setOp(e.target.value)}>
              {OPS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          </div>
          <div>
            <label className="lbl" htmlFor="cd-value">{op === 'in' ? 'Values (commas)' : 'Value'}</label>
            <input id="cd-value" className="field" style={{ width: '100%' }} value={value} onChange={(e) => setValue(e.target.value)} />
          </div>
        </div>
      </fieldset>
      <label className="lbl" htmlFor="cd-desc" style={{ marginTop: 8 }}>What it means, in a sentence</label>
      <input id="cd-desc" className="field" style={{ width: '100%' }} value={desc} onChange={(e) => setDesc(e.target.value)} />
      <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
        <button type="button" className="btn" aria-disabled={!complete || preview.isPending} onClick={() => complete && preview.mutate()}>Preview the count</button>
        <button type="submit" className="btn btn-primary" aria-disabled={!complete || busy}>{submitLabel}</button>
        {onCancel ? <button type="button" className="btn btn-quiet" onClick={onCancel}>Back</button> : null}
      </div>
      {preview.data ? (
        <p className="small" role="status" data-testid="concept-preview">
          It would select {preview.data.count} {entity}: {preview.data.text}.
        </p>
      ) : null}
      {preview.isError ? <Notice role="alert">{errText(preview.error)}</Notice> : null}
      <p className="small muted" style={{ marginBottom: 0 }}>
        Saving makes a personal draft. You can use it straight away, and answers that rely on it say so. Sharing it with others needs an approver.
      </p>
    </form>
  );
}

/** Ask for a kept personal draft to be shared. It goes to review; an approver other than you has to approve it. */
export function ShareDraft({ id, version }: { id: string; version: number }) {
  const api = useApi();
  const [owner, setOwner] = useState('');
  const m = useMutation({ mutationFn: () => api.submitForSharing(id, version, owner.trim()) });
  if (m.isSuccess) {
    return <Notice role="status">Submitted for review as a shared draft ({m.data.status.replace('_', ' ')}). It stays your personal draft until an approver, not you, approves it.</Notice>;
  }
  return (
    <div style={{ marginTop: 8 }}>
      <label className="lbl" htmlFor="cd-owner">Ask for it to be shared. Owning group</label>
      <div style={{ display: 'flex', gap: 6 }}>
        <input id="cd-owner" className="field" placeholder="group:segment-data-owners" value={owner} onChange={(e) => setOwner(e.target.value)} />
        <button type="button" className="btn" aria-disabled={owner.trim() === '' || m.isPending} onClick={() => owner.trim() && m.mutate()}>Submit for approval</button>
      </div>
      {m.isError ? <Notice role="alert">{errText(m.error)}</Notice> : null}
    </div>
  );
}
