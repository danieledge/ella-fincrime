import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { KnowledgeBatch } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';

function Batch({ b: listed, onChanged }: { b: KnowledgeBatch; onChanged: () => void }) {
  const api = useApi();
  // The list view carries no sample; asking for the sample again returns the frozen one.
  const frozen = useQuery({ queryKey: ['kn-sample', api.mode, listed.id], queryFn: () => api.knowledgeSample(listed.id), enabled: listed.status === 'sampled' && !listed.sample, retry: false });
  const b = listed.sample ? listed : { ...listed, ...(frozen.data ?? {}), status: listed.status };
  const [verdicts, setVerdicts] = useState<Record<string, 'ok' | 'error'>>({});
  const sample = useMutation({ mutationFn: () => api.knowledgeSample(b.id), onSuccess: onChanged });
  const qa = useMutation({
    mutationFn: () => api.knowledgeQa(b.id, Object.entries(verdicts).map(([item_id, verdict]) => ({ item_id, verdict }))),
    onSuccess: onChanged,
  });
  const accept = useMutation({ mutationFn: () => api.knowledgeAcceptBatch(b.id), onSuccess: onChanged });
  const err = sample.error ?? qa.error ?? accept.error;
  const items = b.sample ?? [];
  const complete = items.length > 0 && items.every((i) => verdicts[i.id]);
  return (
    <section className="panel" aria-label={`Batch ${b.type}`} data-testid="batch" style={{ marginBottom: 10 }}>
      <div className="panel-h">
        <h3>{b.type.replace(/_/g, ' ')}, {b.size} items</h3>
        <span className="tag">{b.status}</span>
      </div>
      <div className="panel-b">
        <p className="small">From <span className="mono">{b.source}</span>. These are the same kind of fact read the same way, so they are accepted together after a sample check.</p>
        {err ? <Notice role="alert">{errText(err)}</Notice> : null}
        {b.status === 'open' ? (
          <button type="button" className="btn" disabled={sample.isPending} onClick={() => sample.mutate()}>Draw the QA sample</button>
        ) : null}
        {b.status === 'sampled' ? (
          <>
            <p>
              Check these {items.length} of {b.size}. More than {b.allowed_errors} wrong fails the batch and sends its items back to individual review. Seed{' '}
              <span className="mono">{b.seed}</span>, recorded so the draw can be repeated.
            </p>
            {items.map((i) => (
              <fieldset key={i.id} className="assess">
                <legend>{i.title}</legend>
                <label className="radio-row"><input type="radio" name={`v-${i.id}`} checked={verdicts[i.id] === 'ok'} onChange={() => setVerdicts({ ...verdicts, [i.id]: 'ok' })} /> Correct</label>
                <label className="radio-row"><input type="radio" name={`v-${i.id}`} checked={verdicts[i.id] === 'error'} onChange={() => setVerdicts({ ...verdicts, [i.id]: 'error' })} /> Wrong</label>
              </fieldset>
            ))}
            <button type="button" className="btn btn-primary" disabled={!complete || qa.isPending} onClick={() => qa.mutate()}>Record the check</button>
          </>
        ) : null}
        {b.status === 'passed' ? (
          <button type="button" className="btn btn-primary" disabled={accept.isPending} onClick={() => accept.mutate()}>Accept all {b.size}</button>
        ) : null}
        {b.status === 'failed' ? <p role="status">The sample failed. The items are back in the queue for one-by-one review.</p> : null}
        {b.status === 'accepted' ? <p role="status">All {b.size} accepted.</p> : null}
      </div>
    </section>
  );
}

export function BatchesPanel({ runId, onChanged }: { runId: string; onChanged: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['kn-batches', api.mode, runId], queryFn: () => api.knowledgeBatches(runId), retry: false });
  const changed = () => {
    void qc.invalidateQueries({ queryKey: ['kn-batches', api.mode, runId] });
    onChanged();
  };
  if (q.isError) return <Notice role="alert">{errText(q.error)}</Notice>;
  if (!q.data) return <p role="status">Loading…</p>;
  if (q.data.length === 0) return <p className="muted">Nothing here is routine enough to accept in bulk.</p>;
  return (
    <div>
      <p className="small">Bulk accept is for routine facts only: lineage, code lists and labels read straight from code. Concepts and anything flagged are reviewed one by one.</p>
      {q.data.map((b) => <Batch key={b.id} b={b} onChanged={changed} />)}
    </div>
  );
}
