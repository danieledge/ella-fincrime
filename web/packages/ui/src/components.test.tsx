import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expectNoViolations } from '../../../test-a11y';
import { ConfidenceBand, DISPOSITION_ORDER, DispositionTag, EvidenceChip, HumanInk, MachineInk, StatusStrip, chipLabel, chipName } from './index';

describe('EvidenceChip', () => {
  it('is a button named with the source and time, and calls onOpen with the id', async () => {
    const onOpen = vi.fn();
    render(<EvidenceChip meta={{ id: 'EV-81aa04c2d9e7b350', tool: 'transactions.search', kind: 'query', retrievedAt: '10:42' }} onOpen={onOpen} />);
    const b = screen.getByRole('button', { name: 'Evidence EV-81aa04c2d9e7b350, query from transactions.search, retrieved 10:42' });
    await userEvent.click(b);
    expect(onOpen).toHaveBeenCalledWith('EV-81aa04c2d9e7b350');
  });
  it('can be activated from the keyboard', async () => {
    const onOpen = vi.fn();
    render(<EvidenceChip meta={{ id: 'EV-0123456789abcdef' }} onOpen={onOpen} />);
    await userEvent.tab();
    await userEvent.keyboard('{Enter}');
    expect(onOpen).toHaveBeenCalledTimes(1);
  });
  it('names the weak, stale and restricted states in words', () => {
    expect(chipName({ id: 'EV-1', state: 'weak' })).toContain('weak support');
    expect(chipName({ id: 'EV-1', state: 'stale' })).toContain('source changed since capture');
    expect(chipName({ id: 'EV-1', state: 'restricted' })).toContain('access restricted');
  });
  it('shows the whole id, so the visible text is part of the accessible name', () => {
    expect(chipLabel('EV-81aa04c2d9e7b350')).toBe('EV-81aa04c2d9e7b350');
  });
});

describe('inks', () => {
  it('marks machine ink with an AI DRAFT label, not colour alone', () => {
    const { container } = render(<MachineInk>Text</MachineInk>);
    expect(screen.getByText('AI DRAFT')).toBeInTheDocument();
    expect(container.querySelector('[data-ink="machine"]')).not.toBeNull();
  });
  it('marks human ink with the author and time', () => {
    render(<HumanInk by="You" at="10:42">My note</HumanInk>);
    expect(screen.getByText('You · 10:42')).toBeInTheDocument();
  });
});

describe('DispositionTag', () => {
  it('gives each disposition a label and a glyph and no colour class', () => {
    for (const d of DISPOSITION_ORDER) {
      const { container, unmount } = render(<DispositionTag value={d} />);
      expect(container.querySelector('svg')).not.toBeNull();
      expect(container.textContent?.length).toBeGreaterThan(3);
      expect(container.innerHTML).not.toMatch(/green|red/i);
      unmount();
    }
  });
});

describe('StatusStrip', () => {
  it('always states read-only and advisory, and the data time, tier, masking and connector health', () => {
    render(<StatusStrip asOf="2026-03-14 10:42" modelTier="scripted test model" masking="on" connectors={{ healthy: 3, total: 4 }} mode="mock" />);
    const strip = screen.getByRole('contentinfo', { name: 'System status' });
    expect(strip).toHaveTextContent('READ-ONLY · advisory only');
    expect(strip).toHaveTextContent('Data as of 2026-03-14 10:42');
    expect(strip).toHaveTextContent('Model: scripted test model');
    expect(strip).toHaveTextContent('Masking: on');
    expect(strip).toHaveTextContent('3 of 4 healthy');
  });
  it('keeps an acknowledged write-access warning on screen', () => {
    render(
      <StatusStrip asOf="x" modelTier="m" masking="on" connectors={{ healthy: 1, total: 1 }} mode="real" writeWarnings={[{ id: 'sql-warehouse', state: 'acknowledged', banner: 'reviewed' }]} />,
    );
    expect(screen.getByTestId('write-warning')).toHaveTextContent('Write access on sql-warehouse: acknowledged by an administrator');
  });
  it('says when connector health is not reported', () => {
    render(<StatusStrip asOf="x" modelTier="scripted test model" masking="on" connectors={null} mode="real" />);
    expect(screen.getByText(/not reported/)).toBeInTheDocument();
  });
});

describe('accessibility', () => {
  it('has no axe violations', async () => {
    const { container } = render(
      <div>
      <main>
        <MachineInk>
          Answer <EvidenceChip meta={{ id: 'EV-0123456789abcdef' }} />
        </MachineInk>
        <DispositionTag value="ESCALATE" />
        <ConfidenceBand band="moderate" reasons={['one']} />
      </main>
      <StatusStrip asOf="x" modelTier="scripted test model" masking="on" connectors={{ healthy: 1, total: 1 }} mode="mock" />
      </div>,
    );
    await expectNoViolations(container);
  });
});
