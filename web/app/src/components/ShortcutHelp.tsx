const ROWS: [string, string][] = [
  ['g then a / h / i / e / s / d', 'Go to alerts, ask (home), investigations, explore, sources, governance'],
  ['g then m / k', 'Go to mapping review, knowledge review'],
  ['g then n', 'Go to exploration of a new source'],
  ['j / k, a, e, x', 'Mapping and knowledge review: next or previous row, accept, edit, reject the selected one'],
  ['/', 'Focus the filter or the question box'],
  ['j / k, Enter', 'Next or previous row in a list, open the row'],
  ['r', 'Reveal the assistant view (triage, after your own view is recorded)'],
  ['e', 'Open the evidence list (triage)'],
  ['f, t, g', 'Triage: flows, timeline, network tab. Graph screen: t toggles the list'],
  ['v', 'Triage: switch the open chart to its table and back'],
  ['n', 'Add a note (triage)'],
  ['c', 'Copy the rationale as plain text; the copy is logged (triage)'],
  ['+ / - / f', 'Zoom and fit while the graph has focus'],
  ['Ctrl+Enter', 'Send the question'],
  ['Ctrl+Shift+L', 'Switch light and dark'],
  ['Esc', 'Close a dialog'],
  ['?', 'This list'],
];

export function ShortcutHelp() {
  return (
    <div>
      <p className="small muted">Single keys are off while you type in a field or while a dialog has focus.</p>
      <table className="data" aria-label="Keyboard shortcuts">
        <thead>
          <tr>
            <th scope="col">Keys</th>
            <th scope="col">Action</th>
          </tr>
        </thead>
        <tbody>
          {ROWS.map(([k, v]) => (
            <tr key={k}>
              <td className="mono">{k}</td>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
