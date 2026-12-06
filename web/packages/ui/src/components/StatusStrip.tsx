export interface StatusStripProps {
  asOf: string;
  modelTier: string;
  masking: string;
  connectors: { healthy: number; total: number } | null;
  mode: 'mock' | 'real';
  onConnectorsClick?: () => void;
}

/** Persistent bottom strip. The read-only marker is always the first item. */
export function StatusStrip(p: StatusStripProps) {
  return (
    <footer className="status-strip" role="contentinfo" aria-label="System status" data-testid="status-strip">
      <span>
        <strong>READ-ONLY · advisory only</strong>
      </span>
      <span>Data as of {p.asOf}</span>
      <span>Model tier {p.modelTier}</span>
      <span>Masking: {p.masking}</span>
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
      <span>{p.mode === 'mock' ? 'Mock data (offline fixtures)' : 'Live API'}</span>
    </footer>
  );
}
