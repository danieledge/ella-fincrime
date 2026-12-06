import { useQuery } from '@tanstack/react-query';
import type { FreeTextNotice as Report, FreeTextNoticeItem } from '@ella/stream-client';
import { useApi } from '../api';

const KNOWN: Record<string, string> = {
  'alert.narrative': 'the alert narrative',
  question: 'your question',
  note: 'a note',
  notes: 'notes',
  comment: 'a comment',
  narrative: 'a narrative',
};

/** A field name from the policy, in words. Unknown names are shown as they are, quoted. */
export function sourceWords(source: string): string {
  if (KNOWN[source]) return KNOWN[source] as string;
  const last = source.split('.').pop() ?? source;
  if (source.startsWith('rows.')) return `the "${last}" column`;
  return `the "${last.replace(/_/g, ' ')}" field`;
}

function list(items: FreeTextNoticeItem[]): string {
  const names = [...new Set(items.map((i) => sourceWords(i.source)))];
  if (names.length <= 1) return names[0] ?? 'some text';
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/** Short text for the status strip. Says what the policy does now, not what happened in one run. */
export function stripText(gate: { qualified: boolean; reason: string } | null | undefined): string {
  if (!gate) return 'not reported';
  return gate.qualified ? 'redacted by an approved redactor' : 'withheld from the model (no approved redactor)';
}

/**
 * What the free-text policy did to this answer or run: left text out, redacted it, or could not.
 * Nothing renders when the policy did nothing. It names the fields and the reason, never the text.
 */
export function FreeTextNotice({ report }: { report: Report | null | undefined }) {
  const api = useApi();
  const status = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false, staleTime: 30_000 });
  if (!report || report.state === 'none' || report.notices.length === 0) return null;
  const admin = Boolean(status.data?.free_text?.gate);
  const failed = report.notices.filter((n) => n.code === 'free_text_redactor_failed');
  const withheld = report.notices.filter((n) => n.code === 'free_text_withheld');
  const redacted = report.notices.filter((n) => n.code === 'free_text_redacted');
  const replaced = redacted.reduce((a, n) => a + Object.values(n.replaced ?? {}).reduce((x, y) => x + y, 0), 0);

  return (
    <div className="notice free-text-notice" role="group" aria-label="Free text handling" data-testid="free-text-notice" data-state={report.state}>
      <strong>
        {report.state === 'redacted' ? 'Free text was redacted before the model saw it.' : 'Free text was left out of this answer.'}
      </strong>
      {failed.length > 0 ? (
        <p className="small" style={{ margin: '4px 0 0' }}>
          A redaction step failed, so {list(failed)} was not sent to the model. A tool that could not run is treated as one that found
          nothing safe to send.
        </p>
      ) : null}
      {withheld.length > 0 ? (
        <p className="small" style={{ margin: '4px 0 0' }}>
          {list(withheld)} was not sent to the model, because no redactor has been approved for this deployment ({report.gate_reason}). The
          assistant worked from the structured evidence only, so it may have missed what the text says. You can still read the original
          where you have access to it.
        </p>
      ) : null}
      {redacted.length > 0 ? (
        <p className="small" style={{ margin: '4px 0 0' }}>
          {list(redacted)} went through the approved redactor{report.pipeline ? ` (${report.pipeline})` : ''}
          {replaced > 0 ? `, which replaced ${replaced} name${replaced === 1 ? '' : 's'} or identifier${replaced === 1 ? '' : 's'}` : ''}. It was
          measured on synthetic text. A name it does not recognise can still get through, so check the figures against the source.
        </p>
      ) : null}
      <details className="small" style={{ marginTop: 4 }}>
        <summary>{report.state === 'redacted' ? 'What was redacted' : 'How a redactor gets approved'}</summary>
        {report.state === 'redacted' ? (
          <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
            {report.notices.map((n) => (
              <li key={`${n.code}:${n.source}`}>
                {sourceWords(n.source)}: {n.code === 'free_text_redacted' ? 'redacted' : 'left out'}
                {n.occurrences > 1 ? `, ${n.occurrences} times` : ''}, {n.chars} characters
              </li>
            ))}
          </ul>
        ) : admin ? (
          <ol style={{ margin: '4px 0 0', paddingLeft: 18 }}>
            <li>
              Measure a redaction pipeline on a labelled sample of your own text, for example{' '}
              <code className="mono">python -m ella_vault.freetext_eval --qualify qualification.json --pipeline patterns+script+caps</code>.
            </li>
            <li>
              Set <code className="mono">ELLA_FREE_TEXT_PIPELINE</code> to the pipeline name and <code className="mono">ELLA_FREE_TEXT_QUALIFICATION</code>{' '}
              to the path of that file, then restart the API.
            </li>
            <li>
              The gate opens only if name recall on the held-out split clears the threshold (the 95 percent lower bound against 0.95 by
              default). The status strip then reads &quot;redacted by an approved redactor&quot;.
            </li>
          </ol>
        ) : (
          <p style={{ margin: '4px 0 0' }}>
            An administrator measures a redactor on a labelled sample and points the API at the result. Ask your administrator if this text
            matters for the work.
          </p>
        )}
      </details>
    </div>
  );
}
