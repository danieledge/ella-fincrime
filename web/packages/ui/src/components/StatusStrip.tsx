export interface StatusStripProps {
  asOf: string;
  modelTier: string;
  masking: string;
  /** What the free-text policy does now: withheld from the model, or redacted by an approved redactor. */
  freeText?: string;
  connectors: { healthy: number; total: number } | null;
  mode: 'mock' | 'real';
  /** Sources whose account can write. Each stays on screen for as long as it is true. */
  writeWarnings?: { id: string; state: string; banner: string; /** Date the acknowledgement runs out. */ until?: string | null }[];
  onConnectorsClick?: () => void;
  /** Opens the write-access panel for one source. */
  onWarningClick?: (id: string) => void;
}

/** Persistent bottom strip. The read-only marker is always the first item. */
export function StatusStrip(p: StatusStripProps) {
  return (
    <footer className="status-strip" role="contentinfo" aria-label="System status" data-testid="status-strip">
      <span>
        <strong>READ-ONLY · advisory only</strong>
      </span>
      <span>Data as of {p.asOf}</span>
      <span>Model: {p.modelTier}</span>
      <span>Masking: {p.masking}</span>
      {p.freeText ? <span data-testid="free-text-strip">Free text: {p.freeText}</span> : null}
      <span>
        Connectors:{' '}
        {p.connectors ? (
          <button type="button" className="btn btn-quiet" style={{ minHeight: 22, padding: '0 4px' }} onClick={p.onConnectorsClick}>
            {p.connectors.healthy} of {p.connectors.total} healthy
          </button>
        ) : (
          'not reported'
        )}
      </span>
      {(p.writeWarnings ?? []).map((w) => (
        <span key={w.id} data-testid="write-warning" data-state={w.state} className="strip-warn">
          <strong>Write access on {w.id}</strong>: {w.state === 'blocked' ? 'blocked' : 'acknowledged by an administrator'}. {w.banner}
          {w.until && w.state !== 'blocked' ? ` Expires ${w.until}.` : ''}
          {p.onWarningClick ? (
            <>
              {' '}
              <button type="button" className="btn btn-quiet" style={{ minHeight: 22, padding: '0 4px' }} onClick={() => p.onWarningClick?.(w.id)} aria-label={`Review write access on ${w.id}`}>
                Review
              </button>
            </>
          ) : null}
        </span>
      ))}
      <span>{p.mode === 'mock' ? 'Mock data (offline fixtures)' : 'Live API'}</span>
    </footer>
  );
}
