import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { FreeTextNotice as Report } from '@ella/stream-client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient } from '@ella/api-client';
import { ApiProvider } from '../api';
import { FreeTextNotice, stripText } from './FreeTextNotice';

function show(report: Report) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ApiProvider client={createMockClient({ delayMs: 0 })}>
        <FreeTextNotice report={report} />
      </ApiProvider>
    </QueryClientProvider>,
  );
}

const base: Report = { state: 'none', qualified: false, gate_reason: 'no redactor qualified', instruction_text: 'scrub', pipeline: null, notices: [] };

describe('FreeTextNotice', () => {
  it('says nothing when no free text was involved', () => {
    const { container } = show(base);
    expect(container).toBeEmptyDOMElement();
  });

  it('says what was withheld, why and what to do', () => {
    show({ ...base, state: 'withheld', notices: [{ code: 'free_text_withheld', source: 'rows.description', chars: 120, occurrences: 2, reason: 'no redactor qualified', replaced: { text: 1 } }] });
    const n = screen.getByTestId('free-text-notice');
    expect(n).toHaveTextContent(/left out of this answer/i);
    expect(n).toHaveTextContent(/redactor has been approved/i);
  });

  it('words the status strip', () => {
    expect(stripText(undefined)).toBe('not reported');
  });
});
