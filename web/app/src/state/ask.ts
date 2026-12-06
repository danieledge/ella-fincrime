import { create } from 'zustand';
import { reduceEvent, resume, startAsk, type AskState, type StreamEvent } from '@ella/stream-client';
import type { ApiClient } from '@ella/api-client';

export interface Turn {
  id: string;
  question: string;
  state: AskState;
}

export type LayoutMode = 'auto' | 'single' | 'double';

interface AskStore {
  turns: Turn[];
  /** Widget keys ("turnId:index") the analyst pinned. Pinned widgets stay on the stage across questions. */
  pinned: string[];
  layout: LayoutMode;
  stage: boolean;
  selected: string | null;
  setLayout(l: LayoutMode): void;
  setStage(on: boolean): void;
  select(turnId: string): void;
  togglePin(key: string): void;
  ask(api: ApiClient, question: string): Promise<void>;
  respond(api: ApiClient, turnId: string, choice: string, definition?: Record<string, unknown>): Promise<void>;
  stop(): void;
}

let controller: AbortController | null = null;
let counter = 0;

export const useAsk = create<AskStore>((set, get) => {
  const patch = (id: string, fn: (s: AskState) => AskState) =>
    set((st) => ({ turns: st.turns.map((t) => (t.id === id ? { ...t, state: fn(t.state) } : t)) }));

  async function pump(turnId: string, stream: AsyncGenerator<StreamEvent>) {
    try {
      for await (const ev of stream) patch(turnId, (s) => reduceEvent(s, ev));
    } catch (err) {
      if ((err as { name?: string }).name === 'AbortError') {
        patch(turnId, (s) => ({ ...s, status: 'error', error: 'Stopped.' }));
      } else {
        patch(turnId, (s) => ({ ...s, status: 'error', error: err instanceof Error ? err.message : 'The request failed.' }));
      }
    }
  }

  return {
    turns: [],
    pinned: [],
    layout: 'auto',
    stage: false,
    selected: null,
    setLayout: (layout) => set({ layout }),
    setStage: (stage) => set({ stage }),
    select: (selected) => set({ selected }),
    togglePin: (key) => set((s) => ({ pinned: s.pinned.includes(key) ? s.pinned.filter((k) => k !== key) : [...s.pinned, key] })),
    async ask(api, question) {
      const q = question.trim();
      if (!q) return;
      controller?.abort();
      controller = new AbortController();
      const id = `t${++counter}`;
      set((s) => ({ turns: [...s.turns, { id, question: q, state: startAsk(q) }], selected: id }));
      // A follow-up refers to the latest finished answer, so "those" and "as a graph" have something to point at.
      const prev = [...get().turns].reverse().find((t) => t.id !== id && t.state.status === 'done' && t.state.runId);
      await pump(id, api.ask(q, { previousRunId: prev?.state.runId ?? null, signal: controller.signal }));
    },
    async respond(api, turnId, choice, definition) {
      const turn = get().turns.find((t) => t.id === turnId);
      if (!turn?.state.runId) return;
      const interruptId = turn.state.interrupt?.id;
      patch(turnId, resume);
      controller = new AbortController();
      await pump(turnId, api.respond(turn.state.runId, { interrupt_id: interruptId, choice, ...(definition ? { definition } : {}) }, controller.signal));
    },
    stop() {
      controller?.abort();
    },
  };
});

export const resetAskForTests = () => {
  controller = null;
  counter = 0;
  useAsk.setState({ turns: [], pinned: [], layout: 'auto', stage: false, selected: null });
};
