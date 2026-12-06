export function PlainTable({ columns, rows, label }: { columns: string[]; rows: string[][]; label?: string }) {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrolling region must be keyboard reachable (axe scrollable-region-focusable)
    <div role="group" tabIndex={0} aria-label={label ? `${label}, scrollable` : 'Table, scrollable'} style={{ overflowX: 'auto', maxHeight: 360, overflowY: 'auto' }}>
      <table className="data" aria-label={label}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c} scope="col">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((cell, j) => (
                <td key={j} className={/^[\d£,.%\- ]+$/.test(cell) && cell !== '' ? 'num' : undefined}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
