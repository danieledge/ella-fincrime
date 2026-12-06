import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';

export function ActivateStep({ connector, onBack }: { connector: string; onBack: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const versions = useQuery({ queryKey: ['disc-versions', api.mode, connector], queryFn: () => api.discoveryVersions(connector), retry: false });
  const activate = useMutation({
    mutationFn: (v: string) => api.discoveryActivate(connector, v),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['disc-versions', api.mode, connector] }),
  });
  const off = useMutation({
    mutationFn: () => api.discoveryDeactivate(connector),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['disc-versions', api.mode, connector] }),
  });
  const list = versions.data ?? [];
  const active = list.find((v) => v.state === 'active');
  const res = activate.data;
  return (
    <section aria-labelledby="step-act" className="panel">
      <div className="panel-h">
        <h2 id="step-act">6 Activate</h2>
        <span className="small muted">Needs the administrator role.</span>
      </div>
      <div className="panel-b">
        <Notice>
          Activating binds this version to the connector. ELLA still only reads the source. A separate shadow period, where results are compared with the
          existing system before anyone relies on them, is not built into the service yet. Run that comparison by hand and treat the first weeks as shadow use.
        </Notice>
        {versions.isError ? <Notice role="alert">{errText(versions.error)}</Notice> : null}
        {activate.isError ? <Notice role="alert">{errText(activate.error)}</Notice> : null}
        {off.isError ? <Notice role="alert">{errText(off.error)}</Notice> : null}
        {list.length === 0 && versions.data ? <p className="muted">No approved version yet. Approve a mapping on the review step first.</p> : null}
        {list.length > 0 ? (
          <table className="data" aria-label="Mapping versions">
            <thead><tr><th scope="col">Version</th><th scope="col">State</th><th scope="col">Approved by</th><th scope="col">Changes</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.version}>
                  <td className="mono">{v.version}</td>
                  <td>{v.state}</td>
                  <td>{v.approved_by ?? 'not approved'}</td>
                  <td>{v.diff.length}</td>
                  <td>
                    {v.state === 'active' ? (
                      <button type="button" className="btn" disabled={off.isPending} onClick={() => off.mutate()}>Deactivate</button>
                    ) : (
                      <button type="button" className="btn btn-primary" disabled={activate.isPending} onClick={() => activate.mutate(v.version)}>Activate {v.version}</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        {res ? (
          <p role="status" data-testid="activated">
            Version <span className="mono">{res.version}</span> is active{res.previous ? `, replacing ${res.previous}` : ''}.{' '}
            {res.ask_bound ? 'Questions now use this mapping.' : `Questions do not use it yet${res.ask_reason ? `: ${res.ask_reason}` : '.'}`}
          </p>
        ) : null}
        {active && !res ? <p role="status">Version <span className="mono">{active.version}</span> is active.</p> : null}
        <p><button type="button" className="btn" onClick={onBack}>Back</button></p>
      </div>
    </section>
  );
}
