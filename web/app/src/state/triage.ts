import { create } from 'zustand';

export interface Note {
  text: string;
  at: string;
}

export interface TriageLocal {
  view: string | null;
  reason: string;
  revealed: boolean;
  notes: Note[];
  disagreeWhy: string;
  reviewed: string[];
  independent: boolean;
  saved: boolean;
}

const blank: TriageLocal = {
  view: null,
  reason: '',
  revealed: false,
  notes: [],
  disagreeWhy: '',
  reviewed: [],
  independent: false,
  saved: false,
};

interface Store {
  byAlert: Record<string, TriageLocal>;
  opened: string[];
  get(alertId: string): TriageLocal;
  patch(alertId: string, p: Partial<TriageLocal>): void;
  markOpened(alertId: string): void;
}

/**
 * The analyst's own view, notes and feedback. They live in memory for this session only: the API has no
 * endpoint to store them yet, and the screen says so.
 */
export const useTriage = create<Store>((set, get) => ({
  byAlert: {},
  opened: [],
  get: (id) => get().byAlert[id] ?? blank,
  patch: (id, p) => set((s) => ({ byAlert: { ...s.byAlert, [id]: { ...(s.byAlert[id] ?? blank), ...p } } })),
  markOpened: (id) => set((s) => (s.opened.includes(id) ? s : { opened: [...s.opened, id] })),
}));
