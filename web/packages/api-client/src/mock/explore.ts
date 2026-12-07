/**
 * The offline exploration. It replays a run recorded from the server against the synthetic
 * unmodelled database, with the scripted stand-in model, and keeps the server's role rules for
 * promotion, approval and the hunt.
 */
import type { HandleRows } from '@ella/view-registry';
import type { ExploreApi, ExploreConcept, ExploreEvent, ExploreReplay, ExploreRun, HuntResult } from '../explore';
import { toHandleRows } from '../rows';
import { ApiError } from '../types';
import fixture from './explore-fixture.json';
import { isApprover, isInvestigator, type WhoFn } from './who';

interface Fixture {
  sources: Awaited<ReturnType<ExploreApi['exploreSources']>>;
  useCases: Awaited<ReturnType<ExploreApi['exploreUseCases']>>;
  runs: Record<string, ExploreReplay>;
  handles: Record<string, Parameters<typeof toHandleRows>[1][number]>;
  draft: ExploreConcept;
  hunt: HuntResult;
}

const F = fixture as unknown as Fixture;

export function exploreHandleRows(handle: string): HandleRows | null {
  const page = F.handles[handle];
  return page ? toHandleRows(handle, [page]) : null;
}

export function createMockExplore(who: WhoFn, pause: (signal?: AbortSignal) => Promise<void>): ExploreApi {
  const runs: ExploreReplay[] = [];
  const concepts: ExploreConcept[] = [];
  let n = 0;

  const investigator = () => {
    if (!isInvestigator(who())) throw new ApiError('Your role does not allow this.', 403);
  };
  const own = (runId: string): ExploreReplay => {
    const r = runs.find((x) => x.run.run_id === runId);
    if (!r || !(who().roles.includes('admin') || r.run.owner === who().subject)) throw new ApiError('run not found', 404);
    return r;
  };

  async function* play(r: ExploreReplay, after: number, signal?: AbortSignal): AsyncGenerator<ExploreEvent> {
    for (const e of r.events.filter((x) => x.seq > after)) {
      await pause(signal);
      if (e.event === 'run_finished') r.run.status = e.status;
      yield e;
    }
  }

  return {
    async exploreSources() {
      investigator();
      return F.sources;
    },
    async exploreUseCases() {
      return F.useCases;
    },
    async *exploreStart(input, signal) {
      investigator();
      const recorded = F.runs[input.use_case];
      if (!recorded) throw new ApiError('there is no use case of that name', 404);
      const run_id = `ex-mock${++n}`;
      const run: ExploreRun = { ...recorded.run, run_id, owner: who().subject, status: 'running', question: input.question || recorded.run.question };
      const r = { run, events: recorded.events.map((e) => ({ ...e, run_id }) as ExploreEvent) };
      runs.unshift(r);
      yield* play(r, -1, signal);
    },
    async exploreRuns() {
      investigator();
      return runs.filter((r) => who().roles.includes('admin') || r.run.owner === who().subject).map((r) => ({ ...r.run }));
    },
    async exploreRun(runId) {
      investigator();
      return own(runId);
    },
    async *exploreFollow(runId, after, signal) {
      yield* play(own(runId), after, signal);
    },
    async explorePromote(runId, findingId, scope) {
      investigator();
      const r = own(runId);
      const found = r.events.find((e) => e.event === 'finding' && e.finding.id === findingId);
      if (!found || found.event !== 'finding') throw new ApiError('finding not found', 404);
      const proposed = found.finding.concept_draft as { id: string; label: string; description: string; entity: string; expr: Record<string, unknown> } | null;
      if (!proposed) throw new ApiError('no query behind this finding has a filter on one table that a concept can hold', 409);
      const first = proposed.id === F.draft.id;
      const version = concepts.filter((c) => c.id === proposed.id).length + 1;
      const concept: ExploreConcept = {
        ...F.draft,
        id: proposed.id,
        label: proposed.label,
        description: proposed.description,
        entity: proposed.entity,
        expr: proposed.expr,
        text: first ? F.draft.text : JSON.stringify(proposed.expr),
        preview_rows: first ? F.draft.preview_rows : 0,
        min_count: first ? F.draft.min_count : 1,
        scope,
        version,
        author: who().subject,
        status: 'draft',
        basis: 'draft',
        promoted_from: `explore:${runId}/${findingId}`,
      };
      concepts.push(concept);
      return { ...concept };
    },
    async exploreConcepts() {
      return concepts.filter((c) => c.scope === 'shared' || c.author === who().subject).map((c) => ({ ...c }));
    },
    async exploreDecide(action, conceptId, version) {
      const c = concepts.find((x) => x.id === conceptId && x.version === version && x.scope === 'shared');
      if (!c) throw new ApiError('concept not found', 404);
      if (action === 'submit') {
        investigator();
        if (c.status !== 'draft') throw new ApiError(`only a draft can be submitted (this one is ${c.status})`, 403);
        c.status = 'in_review';
        return { ...c };
      }
      if (!isApprover(who()) && !who().roles.includes('admin')) throw new ApiError('approving needs the approver or admin role', 403);
      if (c.author === who().subject) throw new ApiError('the author cannot approve their own concept', 403);
      if (c.status !== 'in_review') throw new ApiError(`only a concept in review can be approved (this one is ${c.status})`, 403);
      if (action === 'approve') Object.assign(c, { status: 'approved', basis: 'approved', approved_by: who().subject, approved_at: '2026-06-30T09:00:00+00:00' });
      else c.status = 'draft';
      return { ...c };
    },
    async exploreHunt(input) {
      investigator();
      const c = concepts.find((x) => x.id === input.concept_id && (input.version == null || x.version === input.version));
      if (!c) throw new ApiError('concept not found', 404);
      if (c.scope !== 'shared' || c.status !== 'approved') {
        throw new ApiError(`'${c.label}' is ${c.scope} and ${c.status}. A hunt uses approved shared concepts only: another person has to approve it first.`, 409);
      }
      if (c.id !== F.hunt.concept.id) throw new ApiError('The offline fixture only has the result for the first concept.', 409);
      return { ...F.hunt, concept: { ...c } };
    },
  };
}
