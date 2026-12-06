import { useState } from 'react';
import { useNavigate, useSearch } from '@tanstack/react-router';
import { useQuery } from '@tanstack/react-query';
import { useApi } from '../api';
import { SourcesNav } from '../components/SourcesNav';
import { ActivateStep } from './mapping/ActivateStep';
import { ConnectStep } from './mapping/ConnectStep';
import { CoverageStep } from './mapping/CoverageStep';
import { DiscoverStep } from './mapping/DiscoverStep';
import { ReviewStep } from './mapping/ReviewStep';
import { ScopeStep } from './mapping/ScopeStep';

const STEPS = ['Connect', 'Scope', 'Discover', 'Review mapping', 'Coverage', 'Activate'] as const;

/** Six steps from a connected source to an active mapping. Each step is a panel, and the list above it says where you are. */
export function MappingReview() {
  const search = useSearch({ strict: false }) as { run?: string; connector?: string };
  const navigate = useNavigate();
  const [step, setStep] = useState(search.run ? 3 : 0);
  const api = useApi();
  const [picked, setConnector] = useState(search.connector ?? '');
  const [runId, setRunId] = useState<string | null>(search.run ?? null);
  // A run knows its own connector, so a link to a run needs no other context.
  const known = useQuery({ queryKey: ['disc-run', api.mode, runId], queryFn: () => api.discoveryRun(runId as string), enabled: Boolean(runId), retry: false });
  const connector = known.data?.connector_id ?? picked;

  const go = (n: number) => setStep(n);
  const setRun = (id: string) => {
    setRunId(id);
    setStep(2);
    void navigate({ to: '/sources/mapping', search: { run: id, connector }, replace: true });
  };

  return (
    <div className="page">
      <div className="page-head">
        <h1>Mapping review</h1>
        <span className="small muted">Machine proposals in blue. Nothing is used until you approve and activate it.</span>
      </div>
      <SourcesNav />
      <ol className="steps" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={i === step ? 'step' : undefined} data-done={i < step ? 'true' : undefined}>
            <button type="button" className="btn btn-quiet" disabled={i > 1 && !runId} onClick={() => go(i)}>
              {i + 1} {s}
            </button>
          </li>
        ))}
      </ol>
      {step === 0 ? <ConnectStep connector={connector} onPick={(id) => { setConnector(id); setRunId(null); }} onNext={() => go(1)} /> : null}
      {step === 1 ? <ScopeStep connector={connector} onRun={setRun} onBack={() => go(0)} /> : null}
      {step === 2 && runId ? <DiscoverStep runId={runId} onNext={() => go(3)} /> : null}
      {step === 3 && runId ? <ReviewStep runId={runId} onNext={() => go(4)} onBack={() => go(2)} /> : null}
      {step === 4 && runId ? <CoverageStep runId={runId} onNext={() => go(5)} onBack={() => go(3)} /> : null}
      {step === 5 ? <ActivateStep connector={connector} onBack={() => go(4)} /> : null}
    </div>
  );
}
