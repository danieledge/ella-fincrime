import { create } from 'zustand';

/** What the analyst has typed but not yet submitted. Once submitted it lives on the server. */
export interface TriageDraft {
  view: string | null;
  reason: string;
  disagreeWhy: string;
  reviewed: string[];
  independent: boolean;
}

const blank: TriageDraft = { view: null, reason: '', disagreeWhy: '', reviewed: [], independent: false };

interface Store {
  drafts: Record<string, TriageDraft>;
  /** Alerts this session has seen a finished assistant run for. */
  opened: string[];
  get(alertId: string): TriageDraft;
  patch(alertId: string, p: Partial<TriageDraft>): void;
  markOpened(alertId: string): void;
}

export const useTriage = create<Store>((set, get) => ({
  drafts: {},
  opened: [],
  get: (id) => get().drafts[id] ?? blank,
  patch: (id, p) => set((s) => ({ drafts: { ...s.drafts, [id]: { ...(s.drafts[id] ?? blank), ...p } } })),
  markOpened: (id) => set((s) => (s.opened.includes(id) ? s : { opened: [...s.opened, id] })),
}));
