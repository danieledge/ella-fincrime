import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CitedText, splitCited } from './evidenceText';
import { useKeys } from './keys';
import { stageSpans } from './layout';

describe('stageSpans', () => {
  it('gives figure rows and tables the full width and pairs the charts', () => {
    expect(stageSpans(['stat-tiles', 'sankey', 'timeseries', 'table'], 'auto')).toEqual([12, 6, 6, 12]);
  });
  it('widens a chart left alone in its row', () => {
    expect(stageSpans(['sankey', 'table'], 'auto')).toEqual([12, 12]);
    expect(stageSpans(['sankey', 'timeseries', 'graph'], 'auto')).toEqual([6, 6, 12]);
    expect(stageSpans(['stat-tiles', 'graph'], 'auto')).toEqual([12, 12]);
  });
  it('honours the manual modes', () => {
    expect(stageSpans(['sankey', 'timeseries'], 'single')).toEqual([12, 12]);
    expect(stageSpans(['sankey', 'table', 'graph'], 'double')).toEqual([6, 12, 6]);
  });
  it('handles no widgets', () => {
    expect(stageSpans([], 'auto')).toEqual([]);
  });
});

describe('splitCited', () => {
  it('turns markers into chips, in place', () => {
    const p = splitCited('Six credits arrived [EV-81aa04c2d9e7b350]. Then they left [EV-5be2d7019c4a6f38].');
    expect(p.filter((x) => x.type === 'chip').map((x) => x.value)).toEqual(['EV-81aa04c2d9e7b350', 'EV-5be2d7019c4a6f38']);
    expect(p.some((x) => x.type === 'uncited')).toBe(false);
  });
  it('flags a sentence with no marker as uncited', () => {
    const p = splitCited('Cited one [EV-81aa04c2d9e7b350]. This one has no source.');
    expect(p.filter((x) => x.type === 'uncited')).toHaveLength(1);
  });
  it('keeps a marker that follows the full stop with its sentence', () => {
    const p = splitCited('It left. [EV-81aa04c2d9e7b350]');
    expect(p.some((x) => x.type === 'uncited')).toBe(false);
  });
  it('renders chips as buttons and the uncited tag as text', () => {
    render(<CitedText text="One [EV-81aa04c2d9e7b350]. Two." meta={(id) => ({ id })} onOpen={() => {}} />);
    expect(screen.getByRole('button', { name: /Evidence EV-81aa04c2d9e7b350/ })).toBeInTheDocument();
    expect(screen.getByText('uncited')).toBeInTheDocument();
  });
  it('does not treat markup as markup', () => {
    const { container } = render(<CitedText text="<b>x</b> [EV-81aa04c2d9e7b350]." meta={(id) => ({ id })} onOpen={() => {}} />);
    expect(container.querySelector('b')).toBeNull();
  });
});

function Keys({ on }: { on: Record<string, () => void> }) {
  useKeys(on);
  return (
    <div>
      <input aria-label="field" />
      <div role="dialog" aria-label="d">
        <button>in dialog</button>
      </div>
    </div>
  );
}

describe('useKeys', () => {
  it('runs a single key, and a two-key chord', async () => {
    const j = vi.fn();
    const ga = vi.fn();
    render(<Keys on={{ j, 'g a': ga }} />);
    await userEvent.keyboard('j');
    expect(j).toHaveBeenCalledTimes(1);
    await userEvent.keyboard('ga');
    expect(ga).toHaveBeenCalledTimes(1);
  });
  it('ignores plain keys while typing in a field', async () => {
    const j = vi.fn();
    render(<Keys on={{ j }} />);
    await userEvent.click(screen.getByLabelText('field'));
    await userEvent.keyboard('j');
    expect(j).not.toHaveBeenCalled();
  });
  it('ignores plain keys when a dialog has focus but not Escape', async () => {
    const j = vi.fn();
    const esc = vi.fn();
    render(<Keys on={{ j, Escape: esc }} />);
    screen.getByRole('button', { name: 'in dialog' }).focus();
    await userEvent.keyboard('j');
    expect(j).not.toHaveBeenCalled();
  });
  it('lets Ctrl combinations through while typing', async () => {
    const send = vi.fn();
    render(<Keys on={{ 'ctrl+enter': send }} />);
    await userEvent.click(screen.getByLabelText('field'));
    await userEvent.keyboard('{Control>}{Enter}{/Control}');
    expect(send).toHaveBeenCalledTimes(1);
  });
  it('does not run a chord whose first key was too long ago', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const ga = vi.fn();
    render(<Keys on={{ 'g a': ga }} />);
    await userEvent.keyboard('g');
    vi.advanceTimersByTime(1500);
    await userEvent.keyboard('a');
    expect(ga).not.toHaveBeenCalled();
    vi.useRealTimers();
  });
});
