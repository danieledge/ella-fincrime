import { useEffect, useRef } from 'react';

export type KeyHandler = (e: KeyboardEvent) => void;

let lastKey: { key: string; at: number } | null = null;

function isTyping(t: EventTarget | null): boolean {
  if (!(t instanceof HTMLElement)) return false;
  return t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName);
}

const lower = (b: Record<string, KeyHandler>) => Object.fromEntries(Object.entries(b).map(([k, v]) => [k.toLowerCase(), v]));

/** Lower-case key names: "j", "enter", "ctrl+k", "ctrl+shift+m", "?". Bindings are matched without regard to case. */
export function keyName(e: KeyboardEvent): string {
  const parts: string[] = [];
  if (e.ctrlKey || e.metaKey) parts.push('ctrl');
  if (e.altKey) parts.push('alt');
  const k = e.key.toLowerCase();
  // Shift is part of the character for "?" and "+"; name it only beside a modifier or a named key.
  if (e.shiftKey && (parts.length > 0 || e.key.length > 1)) parts.push('shift');
  parts.push(k);
  return parts.join('+');
}

/**
 * Keyboard shortcuts. Plain keys ("j", "g a") are ignored while typing in a field or while a dialog has focus,
 * so they never swallow text (WCAG 2.1.4). Combinations with ctrl and the Escape key always work.
 * "g a" is a two-key chord: g, then a within one second.
 */
export function useKeys(bindings: Record<string, KeyHandler>, enabled = true): void {
  const ref = useRef(bindings);
  useEffect(() => {
    ref.current = bindings;
  });
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.repeat) return;
      const name = keyName(e);
      const plain = !name.includes('+') || name === 'shift+?' || name === '+';
      const typing = isTyping(e.target);
      const inDialog = e.target instanceof HTMLElement && e.target.closest('[role="dialog"], dialog') !== null;
      // Enter, Space and the arrows already do something on a control, so they are left alone there.
      const onControl =
        ['enter', ' ', 'arrowup', 'arrowdown'].includes(name) &&
        e.target instanceof HTMLElement &&
        e.target.closest('a,button,summary,[role="button"],[role="tab"],[role="radio"],[role="checkbox"],[role="option"]') !== null;
      const guarded = plain && name !== 'escape' && (typing || inDialog || onControl);
      const now = Date.now();
      const chord = lastKey && now - lastKey.at < 1000 ? `${lastKey.key} ${name}` : null;
      const b = lower(ref.current);
      let handler: KeyHandler | undefined;
      let usedChord = false;
      if (!guarded && chord && b[chord]) {
        handler = b[chord];
        usedChord = true;
      } else if (!guarded) {
        handler = b[name];
      }
      if (handler) {
        e.preventDefault();
        handler(e);
        lastKey = usedChord ? null : plain && !guarded ? { key: name, at: now } : null;
        return;
      }
      lastKey = plain && !guarded ? { key: name, at: now } : null;
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [enabled]);
}
