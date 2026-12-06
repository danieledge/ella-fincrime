import { useQuery } from '@tanstack/react-query';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';
import { PrivilegeResult } from './ConnectStep';

export function DiscoverStep({ runId, onNext }: { runId: string; onNext: () => void }) {
  const api = useApi();
  const run = useQuery({
    queryKey: ['disc-run', api.mode, runId],
    queryFn: () => api.discoveryRun(runId),
    retry: false,
    refetchInterval: (q) => (q.state.data && (q.state.data.status === 'queued' || q.state.data.status === 'running') ? 800 : false),
  });
  const r = run.data;
  const p = r?.progress;
  const done = r?.status === 'done';
  return (
    <section aria-labelledby="step-discover" className="panel">
      <div className="panel-h">
        <h2 id="step-discover">3 Discover</h2>
        <span className="small muted mono">{runId}</span>
      </div>
      <div className="panel-b">
        {run.isError ? <Notice role="alert">{errText(run.error)}</Notice> : null}
        {r ? (
          <>
            <p role="status" data-testid="discover-status">
              {r.status === 'done'
                ? 'Discovery finished.'
                : r.status === 'failed'
                  ? `Discovery failed: ${r.error ?? 'no reason given'}`
                  : r.status === 'cancelled'
                    ? 'Discovery was cancelled.'
                    : `Discovery is running${p ? `: ${p.stage.replace(/_/g, ' ')}` : ''}.`}
            </p>
            {r.status === 'done' && r.stats ? (
              <dl className="facts" aria-label="What was read">
                <dt>Requests sent to the source</dt>
                <dd>{r.stats.queries}, all read-only</dd>
                <dt>Rows read</dt>
                <dd>{r.stats.rows_read}</dd>
                <dt>Objects found</dt>
                <dd>{r.stats.objects_visible} of {r.stats.objects}</dd>
                <dt>Fields</dt>
                <dd>{r.stats.fields}, of which {r.stats.mapped} have a proposed mapping</dd>
                <dt>Need you</dt>
                <dd>{r.stats.needs_you}</dd>
              </dl>
            ) : null}
            {r.privilege ? (
              <>
                <h3 className="small" style={{ margin: '8px 0 4px' }}>Read-only check at the time of the run</h3>
                <PrivilegeResult c={r.privilege} />
              </>
            ) : null}
            <p>
              <button type="button" className="btn btn-primary" disabled={!done} onClick={onNext}>
                Next: review mapping
              </button>
            </p>
          </>
        ) : (
          <p role="status">Loading the run…</p>
        )}
      </div>
    </section>
  );
}
