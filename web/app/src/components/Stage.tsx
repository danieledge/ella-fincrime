import { stageSpans } from '../lib/layout';
import { resolveSpec } from '@ella/view-registry';
import { useAsk, type LayoutMode, type Turn } from '../state/ask';
import { WidgetFrame } from './WidgetFrame';

export interface StageItem {
  key: string;
  raw: unknown;
  turn: Turn;
}

/** Specs for the stage: everything in the selected answer plus anything pinned from earlier answers. */
export function stageItems(turns: Turn[], pinned: string[], selected: string | null): StageItem[] {
  const out: StageItem[] = [];
  const seen = new Set<string>();
  const add = (t: Turn, i: number) => {
    const key = `${t.id}:${i}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ key, raw: t.state.specs[i], turn: t });
  };
  for (const t of turns) t.state.specs.forEach((_, i) => pinned.includes(`${t.id}:${i}`) && t.id !== selected && add(t, i));
  const cur = turns.find((t) => t.id === selected);
  if (cur) cur.state.specs.forEach((_, i) => add(cur, i));
  return out;
}

export function Stage() {
  const { turns, pinned, selected, layout, setLayout, togglePin } = useAsk();
  const items = stageItems(turns, pinned, selected);
  const kinds = items.map((i) => resolveSpec(i.raw).spec?.kind ?? 'table');
  const spans = stageSpans(kinds, layout);
  return (
    <section aria-label="Stage" className="stage">
      <div className="stage-bar">
        <h2>Stage</h2>
        <label className="small">
          Layout{' '}
          <select className="field" value={layout} onChange={(e) => setLayout(e.target.value as LayoutMode)}>
            <option value="auto">Auto</option>
            <option value="single">One column</option>
            <option value="double">Two columns</option>
          </select>
        </label>
        <span className="small muted">{items.length} widgets, {pinned.length} pinned</span>
      </div>
      {items.length === 0 ? (
        <p className="muted" style={{ padding: 16 }}>
          Widgets from the answer appear here. Pin one to keep it while you ask the next question.
        </p>
      ) : (
        <div className="stage-grid">
          {items.map((it, i) => (
            <div key={it.key} style={{ gridColumn: `span ${spans[i]}` }} data-span={spans[i]}>
              <WidgetFrame
                raw={it.raw}
                pinned={pinned.includes(it.key)}
                onPin={() => togglePin(it.key)}
                provenance={{ queries: it.turn.state.queries }}
              />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
