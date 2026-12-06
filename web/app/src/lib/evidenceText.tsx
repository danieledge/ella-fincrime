import { Fragment, type ReactNode } from 'react';
import { EvidenceChip, type EvidenceMeta } from '@ella/ui';

// A citation is [EV-...] (triage) or (h_...) (a result handle, as the ask path writes it).
const MARK = /\[(EV-[0-9A-Za-z]{6,64})\]|\((h_[0-9a-z]{4,32})\)/g;

export interface Piece {
  type: 'text' | 'chip' | 'uncited';
  value: string;
}

/**
 * Split streamed text into text and evidence markers. The server writes a citation as [EV-...] after
 * the sentence it supports. A sentence with no marker is flagged "uncited" (docs/ui-ux.md 8.1).
 */
export function splitCited(text: string): Piece[] {
  const out: Piece[] = [];
  // A sentence ends at ". " or the end of the text, keeping any marker that follows the full stop.
  const sentences = text.match(/[^.?!]+(?:[.?!]+(?:\s*(?:\[EV-[0-9A-Za-z]{6,64}\]|\(h_[0-9a-z]{4,32}\)))*|$)\s*/g) ?? [];
  for (const s of sentences) {
    if (s.trim() === '') continue;
    const marks = [...s.matchAll(MARK)];
    let cursor = 0;
    for (const m of marks) {
      const idx = m.index ?? 0;
      const before = s.slice(cursor, idx);
      if (before) out.push({ type: 'text', value: before });
      out.push({ type: 'chip', value: (m[1] ?? m[2]) as string });
      cursor = idx + m[0].length;
    }
    const rest = s.slice(cursor);
    if (rest.trim()) out.push({ type: 'text', value: rest });
    if (marks.length === 0 && s.trim().length > 3) out.push({ type: 'uncited', value: 'uncited' });
  }
  return out;
}

export function CitedText({
  text,
  meta,
  onOpen,
  handleEvidence,
}: {
  text: string;
  /** Result handle to the evidence item behind it, so a "(h_...)" citation can open it. */
  handleEvidence?: Record<string, string>;
  meta: (id: string) => EvidenceMeta;
  onOpen: (id: string) => void;
}): ReactNode {
  const pieces = splitCited(text);
  return (
    <>
      {pieces.map((p, i) => (
        <Fragment key={i}>
          {p.type === 'text' ? p.value : null}
          {p.type === 'chip' ? <EvidenceChip meta={meta(handleEvidence?.[p.value] ?? p.value)} onOpen={onOpen} /> : null}
          {p.type === 'uncited' ? (
            <span className="tag" title="No source is attached to this sentence. It is left out of copy and export.">
              uncited
            </span>
          ) : null}
        </Fragment>
      ))}
    </>
  );
}
