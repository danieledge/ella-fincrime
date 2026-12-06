/** Events on the POST /ask stream. Names and payloads follow schemas/view-spec/README.md. */

export interface Candidate {
  concept_id: string;
  version?: string | number;
  label: string;
  definition_text?: string;
  count?: number;
}

interface Base {
  run_id: string;
  seq: number;
}

export type StreamEvent =
  | (Base & { event: 'run_started'; kind: string; question: string })
  | (Base & { event: 'step_started'; step: string })
  | (Base & { event: 'step_finished'; step: string; ok: boolean })
  | (Base & { event: 'text_delta'; text: string })
  | (Base & { event: 'view_spec'; spec: unknown })
  | (Base & {
      event: 'ambiguity';
      term: string;
      candidates: Candidate[];
      allow_assumption: boolean;
    })
  | (Base & {
      event: 'interrupt';
      interrupt_id: string;
      kind: string;
      prompt: string;
      options?: unknown[];
      preview?: unknown;
    })
  | (Base & {
      event: 'run_finished';
      status: 'done' | 'waiting' | 'refused';
      answer?: unknown;
      handles?: unknown;
      assumptions?: unknown;
      // Not in the README yet. The mock sends these; the UI works without them.
      followups?: string[];
      queries?: { handle?: string; language?: string; text: string }[];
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
