export type Band = 'low' | 'moderate' | 'high';

const BANDS: Band[] = ['low', 'moderate', 'high'];

/** Three bands, shown as filled steps plus the word. */
export function ConfidenceBand({ band, reasons }: { band: Band; reasons?: string[] }) {
  const at = BANDS.indexOf(band);
  return (
    <div>
      <span aria-hidden="true" style={{ display: 'inline-flex', gap: 2, verticalAlign: 'middle', marginRight: 8 }}>
        {BANDS.map((b, i) => (
          <span
            key={b}
            style={{
              width: 14,
              height: 8,
              border: '1px solid var(--accent)',
              background: i <= at ? 'var(--accent)' : 'transparent',
            }}
          />
        ))}
      </span>
      <strong>Confidence: {band}</strong>
      {reasons && reasons.length > 0 ? (
        <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
          {reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
