/**
 * Exploration of a source nobody has modelled. The views come from the generated API types; the
 * events are free-form on the wire, so their shapes are written here from what the loop emits
 * (packages/ella-explore). The mock replays events recorded from the server
 * (tools/record_explore_fixture.py), which keeps the two in step.
 */
import type { ViewSpec } from '@ella/view-registry';
import type { components } from './generated/schema';

type S = components['schemas'];
export type ExploreSource = S['ExploreSourceView'];
export type ExploreUseCase = S['ExploreUseCaseView'];
export type ExploreRun = S['ExploreRunView'];
export type ExploreConcept = S['ExploreConceptView'];
export type HuntResult = S['HuntResult'];
export type HuntInput = Partial<S['HuntBody']> & { concept_id: string };

export interface ExploreFinding {
  id: string;
  title: string;
  statement: string;
  handles: string[];
  queries: string[];
  confidence: string;
  caveats: string[];
  flags: string[];
  basis: string;
  concept_draft: Record<string, unknown> | null;
}

interface Base {
  run_id: string;
  seq: number;
}

export type ExploreEvent = Base &
  (
    | { event: 'run_started'; task: string; mode: string; tools: string[] }
    | { event: 'assistant_text'; text: string }
    | { event: 'plan'; steps: string }
    | { event: 'schema'; sources: { source: string; objects: { name: string; rows: number | null }[] }[] }
    | { event: 'schema_object'; source: string; object: string; rows: number | null; columns: { name: string; class: string }[] }
    | { event: 'tool_call'; id: string; tool: string; args: Record<string, unknown> }
    | { event: 'tool_result'; id: string; tool: string; status: string; code: string; handle: string; summary: string; model_saw: string }
    | { event: 'query'; query_id: string; handle: string; source: string; text: string; row_count: number; basis: string }
    | { event: 'view'; spec: ViewSpec }
    | { event: 'finding'; finding: ExploreFinding }
    | { event: 'refusal'; tool: string; status: string; code: string; reason: string }
    | { event: 'budget'; used: Record<string, number>; limits: Record<string, number>; max_seconds: number }
    | { event: 'scratchpad'; id: string; kind: string; text: string }
    | { event: 'run_finished'; status: string; detail: string; answer: string; usage: Record<string, number> }
    | { event: 'run_failed'; reason: string }
  );

export interface ExploreStartInput {
  source: string;
  use_case: string;
  question?: string;
}

export interface ExploreReplay {
  run: ExploreRun;
  events: ExploreEvent[];
}

export type ConceptAction = 'submit' | 'approve' | 'request-changes';

export interface ExploreApi {
  exploreSources(): Promise<ExploreSource[]>;
  exploreUseCases(): Promise<ExploreUseCase[]>;
  /** Starts a run and yields its events as they happen. The run carries on if this is aborted. */
  exploreStart(input: ExploreStartInput, signal?: AbortSignal): AsyncGenerator<ExploreEvent>;
  exploreRuns(): Promise<ExploreRun[]>;
  exploreRun(runId: string): Promise<ExploreReplay>;
  /** Events after `after`, then new ones until the run ends. */
  exploreFollow(runId: string, after: number, signal?: AbortSignal): AsyncGenerator<ExploreEvent>;
  explorePromote(runId: string, findingId: string, scope: 'shared' | 'personal'): Promise<ExploreConcept>;
  exploreConcepts(): Promise<ExploreConcept[]>;
  exploreDecide(action: ConceptAction, conceptId: string, version: number): Promise<ExploreConcept>;
  exploreHunt(input: HuntInput): Promise<HuntResult>;
}
