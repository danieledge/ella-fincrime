import { create } from 'zustand';
import { initialMockRole, type MockRole } from '../config';

const TOKEN_KEY = 'ella.token';

function readToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

interface Session {
  token: string | null;
  setToken(t: string | null): void;
  theme: 'light' | 'dark';
  toggleTheme(): void;
  density: 'comfortable' | 'compact';
  toggleDensity(): void;
  /** Offline mock only: which person the fixtures act as. Real mode asks the server who the token belongs to. */
  mockRole: MockRole;
  setMockRole(r: MockRole): void;
}

/**
 * The bearer token lives in sessionStorage so a reload keeps you signed in and closing the tab does not.
 * It is typed into the sign-in field. Rows and rehydrated values are never stored (docs/ui-ux.md 8.2).
 */
export const useSession = create<Session>((set, get) => ({
  token: readToken(),
  setToken(t) {
    try {
      if (t) sessionStorage.setItem(TOKEN_KEY, t);
      else sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      /* storage blocked: keep it in memory only */
    }
    set({ token: t });
  },
  mockRole: initialMockRole(),
  setMockRole(r) {
    set({ mockRole: r });
  },
  theme: 'light',
  toggleTheme() {
    const theme = get().theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = theme;
    set({ theme });
  },
  density: 'comfortable',
  toggleDensity() {
    const density = get().density === 'comfortable' ? 'compact' : 'comfortable';
    document.documentElement.dataset.density = density;
    set({ density });
  },
}));
