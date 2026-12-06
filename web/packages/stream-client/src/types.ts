/** Events on the POST /ask stream. Names and payloads follow schemas/view-spec/README.md. */

/** One meaning of an ambiguous term. `id` is what to send back as the choice. */
export interface Candidate {
  id: string;
  concept_id: string;
  version: number;
  scope: 'personal' | 'shared';
  status: string;
  label: string;
  definition_text: string;
  basis: string;
  count: number | null;
}

interface Base {
  run_id: string;
  seq: number;
}

export interface QuerySummary {
  handle: string | null;
  label: string;
  language: 'sql';
  text: string;
}

export interface HandleEvidence {
  handle: string;
  evidence_id: string;
  row_count: number;
}

export interface ConceptPin {
  concept_id: string;
  scope: string;
  version: number;
}

/** One field the free-text policy dealt with. Codes and field names only; never the text. */
export type FreeTextNoticeItem = {
  code: 'free_text_withheld' | 'free_text_redacted' | 'free_text_redactor_failed';
  source: string;
  chars: number;
  occurrences: number;
  reason: string;
  replaced: { [kind: string]: number } | null;
};

/** What the free-text policy did in one run (docs/adr/0040, 0080). */
export type FreeTextNotice = {
  state: 'none' | 'redacted' | 'withheld' | 'redactor_failed';
  qualified: boolean;
  gate_reason: string;
  instruction_text: 'scrub' | 'gate';
  pipeline: string | null;
  notices: FreeTextNoticeItem[];
};

export type InterruptKind = 'choose_concept' | 'confirm_concept' | 'define_concept';

export type StreamEvent =
  | (Base & { event: 'run_started'; kind: string; question: string })
  | (Base & { event: 'step_started'; step: string })
  | (Base & { event: 'step_finished'; step: string; ok: boolean })
  | (Base & { event: 'text_delta'; text: string })
  | (Base & { event: 'view_spec'; spec: Record<string, unknown> })
  | (Base & {
      event: 'ambiguity';
      term: string;
      candidates: Candidate[];
      allow_assumption: boolean;
    })
  | (Base & {
      event: 'interrupt';
      interrupt_id: string;
      kind: InterruptKind;
      prompt: string;
      term: string;
      reason: string;
      options: Record<string, unknown>[];
      allow_assumption: boolean;
      preview: Record<string, unknown> | null;
    })
  | (Base & {
      event: 'run_finished';
      status: 'done' | 'waiting' | 'refused';
      answer: Record<string, unknown> | null;
      handles: string[];
      assumptions: string[];
      assumption: boolean;
      followups: string[];
      queries: QuerySummary[];
      evidence: HandleEvidence[];
      concepts: ConceptPin[];
      free_text_notice: FreeTextNotice | null;
    })
  | (Base & { event: 'error'; message: string });

export type EventName = StreamEvent['event'];

export const EVENT_NAMES: readonly EventName[] = [
  'run_started',
  'step_started',
  'step_finished',
  'text_delta',
  'view_spec',
  'ambiguity',
  'interrupt',
  'run_finished',
  'error',
];

export interface SseFrame {
  event: string;
  data: string;
  id?: string;
}
