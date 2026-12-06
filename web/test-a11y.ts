import { expect } from 'vitest';
import { axe } from 'jest-axe';

/** Run axe on a rendered element and fail with one readable line per violation. */
export async function expectNoViolations(el: Element): Promise<void> {
  const r = await axe(el);
  const lines = r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join('; ')})`);
  expect(lines).toEqual([]);
}
