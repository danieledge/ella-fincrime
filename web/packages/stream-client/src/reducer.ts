import type { Candidate, ConceptPin, FreeTextNotice, HandleEvidence, InterruptKind, QuerySummary, StreamEvent } from './types';

export interface StepState {
  step: string;
  status: 'running' | 'ok' | 'failed';
}

export interface AskState {
  runId: string | null;
  question: string;
  status: 'idle' | 'running' | 'waiting' | 'done' | 'refused' | 'error';
  steps: StepState[];
  /** Narrative text, concatenated in arrival order. Names are tokens. */
  text: string;
  /** Specs as received. The app validates each one before rendering. */
  specs: unknown[];
  ambiguity: { term: string; candidates: Candidate[]; allowAssumption: boolean } | null;
  interrupt: {
    id: string;
    kind: InterruptKind;
    term: string;
    prompt: string;
    options: Record<string, unknown>[];
    allowAssumption: boolean;
    preview: Record<string, unknown> | null;
  } | null;
  answer: Record<string, unknown> | null;
  handles: string[];
  assumptions: string[];
  followups: string[];
  queries: QuerySummary[];
  /** Which evidence item stands behind each result handle, so a "(h_...)" citation can open it. */
  evidence: HandleEvidence[];
  /** Defined terms the answer used, with the version that was applied. */
  concepts: ConceptPin[];
  /** What the free-text policy left out or redacted for this answer. */
  freeText: FreeTextNotice | null;
  error: string | null;
  lastSeq: number;
  /** Events dropped because seq was not newer than the last one applied (a replayed frame). */
  duplicates: number;
  /** Set when seq jumped forward. The run is still shown, with a notice. */
  gaps: number;
}

export const initialAskState: AskState = {
  runId: null,
  question: '',
  status: 'idle',
  steps: [],
  text: '',
  specs: [],
  ambiguity: null,
  interrupt: null,
  answer: null,
  handles: [],
  assumptions: [],
  followups: [],
  queries: [],
  evidence: [],
  concepts: [],
  freeText: null,
  error: null,
  lastSeq: -1,
  duplicates: 0,
  gaps: 0,
};

export function startAsk(question: string): AskState {
  return { ...initialAskState, question, status: 'running' };
}

/** Pure reducer. Safe to replay: an event whose seq is not newer than the last applied one is ignored. */
export function reduceEvent(state: AskState, ev: StreamEvent): AskState {
  if (state.runId !== null && ev.run_id !== state.runId) {
    // A frame from another run must never mix into this one.
    return state;
  }
  if (ev.seq <= state.lastSeq) {
    return { ...state, duplicates: state.duplicates + 1 };
  }
  const base: AskState = {
    ...state,
    runId: ev.run_id,
    lastSeq: ev.seq,
    gaps: state.lastSeq >= 0 && ev.seq > state.lastSeq + 1 ? state.gaps + 1 : state.gaps,
  };
  switch (ev.event) {
    case 'run_started':
      return { ...base, status: 'running', question: base.question || ev.question };
    case 'step_started':
      return { ...base, steps: [...base.steps, { step: ev.step, status: 'running' }] };
    case 'step_finished': {
      const steps = [...base.steps];
      for (let i = steps.length - 1; i >= 0; i--) {
        const s = steps[i];
        if (s && s.step === ev.step && s.status === 'running') {
          steps[i] = { step: ev.step, status: ev.ok ? 'ok' : 'failed' };
          return { ...base, steps };
        }
      }
      return { ...base, steps: [...steps, { step: ev.step, status: ev.ok ? 'ok' : 'failed' }] };
    }
    case 'text_delta':
      return { ...base, text: base.text + ev.text };
    case 'view_spec':
      return { ...base, specs: [...base.specs, ev.spec] };
    case 'ambiguity':
      return {
        ...base,
        status: 'waiting',
        ambiguity: { term: ev.term, candidates: ev.candidates, allowAssumption: ev.allow_assumption },
      };
    case 'interrupt':
      return {
        ...base,
        status: 'waiting',
        interrupt: {
          id: ev.interrupt_id,
          kind: ev.kind,
          term: ev.term,
          prompt: ev.prompt,
          options: ev.options,
          allowAssumption: ev.allow_assumption,
          preview: ev.preview,
        },
      };
    case 'run_finished':
      return {
        ...base,
        status: ev.status === 'waiting' ? 'waiting' : ev.status,
        // A finished run has nothing left to answer.
        ambiguity: ev.status === 'waiting' ? base.ambiguity : null,
        interrupt: ev.status === 'waiting' ? base.interrupt : null,
        answer: ev.answer,
        handles: ev.handles,
        assumptions: ev.assumptions,
        followups: ev.followups,
        queries: ev.queries,
        evidence: ev.evidence,
        concepts: ev.concepts,
        freeText: ev.free_text_notice ?? null,
      };
    case 'error':
      return { ...base, status: 'error', error: ev.message };
  }
}

/** After a response to an ambiguity or interrupt, the stream continues; clear the pending prompt. */
export function resume(state: AskState): AskState {
  return { ...state, status: 'running', ambiguity: null, interrupt: null };
}

export function reduceAll(events: StreamEvent[], from: AskState = initialAskState): AskState {
  return events.reduce(reduceEvent, from);
}
