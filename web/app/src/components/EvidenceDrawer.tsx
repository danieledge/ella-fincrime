import { Overlay } from '@ella/ui';
import { useEvidenceStore } from '../state/evidence';

export function EvidenceDrawer() {
  const { openId, items, open } = useEvidenceStore();
  const m = openId ? (items[openId] ?? { id: openId }) : null;
  return (
    <Overlay title={m ? `Evidence ${m.id}` : 'Evidence'} isOpen={m !== null} onClose={() => open(null)} side="right">
      {m ? (
        <div>
          <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '4px 14px' }}>
            <dt className="muted">Source system</dt>
            <dd style={{ margin: 0 }}>{m.connector ?? 'not reported'}</dd>
            <dt className="muted">Query</dt>
            <dd style={{ margin: 0 }} className="mono">{m.tool ?? 'not reported'}</dd>
            <dt className="muted">Rows</dt>
            <dd style={{ margin: 0 }}>{m.rowCount ?? 'not reported'}</dd>
            <dt className="muted">Retrieved</dt>
            <dd style={{ margin: 0 }}>{m.retrievedAt ?? 'not reported'}</dd>
            <dt className="muted">Content hash</dt>
            <dd style={{ margin: 0, wordBreak: 'break-all' }} className="mono">{m.hash ?? 'not reported'}</dd>
          </dl>
          <p className="notice">
            The record itself is not shown here yet. The API has no endpoint that returns an evidence snapshot, so this
            drawer shows the details of the retrieval only.
          </p>
        </div>
      ) : null}
    </Overlay>
  );
}
