import { create } from 'zustand';
import type { EvidenceMeta } from '@ella/ui';

interface EvidenceStore {
  items: Record<string, EvidenceMeta>;
  openId: string | null;
  register(items: EvidenceMeta[]): void;
  open(id: string | null): void;
}

export const useEvidenceStore = create<EvidenceStore>((set) => ({
  items: {},
  openId: null,
  register(items) {
    set((s) => {
      const next = { ...s.items };
      for (const it of items) next[it.id] = { ...next[it.id], ...it };
      return { items: next };
    });
  },
  open(id) {
    set({ openId: id });
  },
}));
