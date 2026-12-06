import { useQuery } from '@tanstack/react-query';
import type { CoverageItem } from '@ella/api-client';
import { Glyph, Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';
import { downloadText } from '../../lib/download';
import { useState } from 'react';

const WORD = { supported: 'Supported', degraded: 'Degraded', not_supported: 'Not supported' } as const;
const GLYPH = { supported: 'check', degraded: 'diamond', not_supported: 'cross' } as const;
const KIND = { indicator: 'Indicator', typology: 'Typology', question: 'Question' } as const;

function Row({ i }: { i: CoverageItem }) {
  return (
    <tr>
      <td>{KIND[i.kind]}</td>
      <td>{i.label}</td>
      <td><span className="tag"><Glyph name={GLYPH[i.status]} />{WORD[i.status]}</span></td>
      <td className="small">{i.reasons.length ? i.reasons.join('; ') : 'Every field it needs is mapped.'}</td>
    </tr>
  );
}

export function CoverageStep({ runId, onNext, onBack }: { runId: string; onNext: () => void; onBack: () => void }) {
  const api = useApi();
  const cov = useQuery({ queryKey: ['disc-cov', api.mode, runId], queryFn: () => api.discoveryCoverage(runId), retry: false });
  const [err, setErr] = useState<string | null>(null);
  const get = async (kind: 'dictionary' | 'dq') => {
    try {
      setErr(null);
      downloadText(`${runId}-${kind === 'dq' ? 'data-quality' : 'data-dictionary'}.csv`, await api.discoveryReport(runId, kind));
    } catch (e) {
      setErr(errText(e));
    }
  };
  const items = cov.data?.items ?? [];
  const n = (s: CoverageItem['status']) => items.filter((i) => i.status === s).length;
  return (
    <section aria-labelledby="step-cov" className="panel">
      <div className="panel-h">
        <h2 id="step-cov">5 Coverage</h2>
        <span className="small muted">What this mapping lets ELLA do, and what it cannot do yet. Computed from the accepted mappings only.</span>
      </div>
      <div className="panel-b">
        {cov.isError ? <Notice role="alert">{errText(cov.error)}</Notice> : null}
        {err ? <Notice role="alert">{err}</Notice> : null}
        {cov.data ? (
          <>
            <p role="status" data-testid="coverage-summary">
              {n('supported')} supported, {n('degraded')} degraded, {n('not_supported')} not supported. Basis: {cov.data.basis} mapping.
            </p>
            <table className="data" aria-label="Coverage preview">
              <thead><tr><th scope="col">Kind</th><th scope="col">What</th><th scope="col">Status</th><th scope="col">Why</th></tr></thead>
              <tbody>{items.map((i) => <Row key={i.id} i={i} />)}</tbody>
            </table>
          </>
        ) : null}
        <h3 className="small" style={{ margin: '12px 0 4px' }}>Reports</h3>
        <p style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn" onClick={() => void get('dictionary')}>Download data dictionary (CSV)</button>
          <button type="button" className="btn" onClick={() => void get('dq')}>Download data-quality report (CSV)</button>
        </p>
        <p style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn" onClick={onBack}>Back</button>
          <button type="button" className="btn btn-primary" onClick={onNext}>Next: activate</button>
        </p>
      </div>
    </section>
  );
}
