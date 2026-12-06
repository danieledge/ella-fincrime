import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import type { ShadowRelease } from '@ella/api-client';
import { Notice } from '@ella/ui';
import { useApi } from '../../api';
import { errText } from '../../lib/errors';
import { useWho } from '../../state/who';
import { ReleaseTag, pct } from '../shadow/parts';

const OPEN = ['live', 'shadow', 'draft'] as const;

/**
 * Step 6. Activation starts a shadow period: the mapping answers a sample of real questions in the
 * background, next to the path people use today, and the two are compared. Going live is a separate
 * act on the release page, by an approver who neither wrote nor reviewed the mapping.
 */
export function ActivateStep({ connector, onBack }: { connector: string; onBack: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const { isAdmin, known } = useWho();
  const versions = useQuery({ queryKey: ['disc-versions', api.mode, connector], queryFn: () => api.discoveryVersions(connector), retry: false });
  const releases = useQuery({ queryKey: ['shadow-releases', api.mode, connector], queryFn: () => api.shadowReleases(connector), retry: false });
  const policy = useQuery({ queryKey: ['shadow-policy', api.mode], queryFn: () => api.shadowPolicy(), retry: false });
  const [rate, setRate] = useState<string>('');
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['disc-versions', api.mode, connector] });
    void qc.invalidateQueries({ queryKey: ['shadow-releases'] });
  };

  const list = versions.data ?? [];
  const rels = releases.data ?? [];
  const openFor = (v: string): ShadowRelease | undefined => OPEN.map((s) => rels.find((r) => r.version === v && r.state === s)).find(Boolean);
  const rateNow = rate === '' ? Math.round((policy.data?.default_sample_rate ?? 0.2) * 100) : Number(rate);
  const rateOk = Number.isFinite(rateNow) && rateNow >= 1 && rateNow <= 100;

  const start = useMutation({
    mutationFn: async (version: string) => {
      const have = openFor(version);
      const draft = have?.state === 'draft' ? have : await api.shadowCreate(connector, version);
      return api.shadowStart(draft.release_id, { sample_rate: rateNow / 100 });
    },
    onSuccess: refresh,
  });
  const direct = useMutation({ mutationFn: (v: string) => api.discoveryActivate(connector, v), onSuccess: refresh });
  const off = useMutation({ mutationFn: () => api.discoveryDeactivate(connector), onSuccess: refresh });
  const started = start.data;
  const res = direct.data;
  const required = policy.data?.required ?? false;

  return (
    <section aria-labelledby="step-act" className="panel">
      <div className="panel-h">
        <h2 id="step-act">6 Activate</h2>
        <span className="small muted">Starting shadow needs the administrator role. Going live needs an approver.</span>
      </div>
      <div className="panel-b">
        <Notice>
          Activating a mapping starts a <strong>shadow period</strong>. ELLA answers a share of real questions with this mapping in the background, next to the path people use now, and compares
          the results. <strong>Nobody sees the shadow answer.</strong> The mapping goes live only when its shadow report passes and an approver who did not write or review it promotes it. ELLA still only reads the source.
        </Notice>
        {versions.isError ? <Notice role="alert">{errText(versions.error)}</Notice> : null}
        {releases.isError ? <Notice role="alert">{errText(releases.error)}</Notice> : null}
        {start.isError ? <Notice role="alert">{errText(start.error)}</Notice> : null}
        {direct.isError ? <Notice role="alert">{errText(direct.error)}</Notice> : null}
        {off.isError ? <Notice role="alert">{errText(off.error)}</Notice> : null}
        {list.length === 0 && versions.data ? <p className="muted">No approved version yet. Approve a mapping on the review step first.</p> : null}

        {list.length > 0 ? (
          <>
            {known && isAdmin ? (
              <p>
                <label className="lbl" htmlFor="shadow-rate" style={{ display: 'inline', marginRight: 6 }}>
                  Share of real questions to compare (percent)
                </label>
                <input id="shadow-rate" className="field" type="number" min={1} max={100} value={rate === '' ? String(rateNow) : rate} onChange={(e) => setRate(e.target.value)} aria-invalid={!rateOk} style={{ width: 70 }} />
                <span className="small muted"> You can change it while shadow runs.</span>
              </p>
            ) : null}
            <table className="data" aria-label="Mapping versions">
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Approved by</th>
                  <th scope="col">Changes</th>
                  <th scope="col">Release</th>
                  <th scope="col">Next</th>
                </tr>
              </thead>
              <tbody>
                {list.map((v) => {
                  const rel = openFor(v.version);
                  return (
                    <tr key={v.version}>
                      <td className="mono">{v.version}</td>
                      <td>{v.approved_by ?? 'not approved'}</td>
                      <td>{v.diff.length}</td>
                      <td>{rel ? <ReleaseTag state={rel.state} skipped={rel.shadow_skipped} /> : <span className="muted">none yet</span>}</td>
                      <td>
                        {rel && rel.state !== 'draft' ? (
                          <Link to="/sources/shadow" search={{ release: rel.release_id }} className="btn">
                            Open {rel.state === 'live' ? 'release' : 'shadow report'}
                          </Link>
                        ) : !known ? null : isAdmin ? (
                          <span style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap' }}>
                            <button type="button" className="btn btn-primary" disabled={start.isPending || !rateOk} onClick={() => start.mutate(v.version)}>
                              Start shadow for {v.version}
                            </button>
                            {!required ? (
                              <button
                                type="button"
                                className="btn btn-quiet"
                                disabled={direct.isPending}
                                onClick={() => direct.mutate(v.version)}
                                title="Binds the mapping to the ask path now, with no comparison first. The release is recorded as having skipped shadow."
                              >
                                Activate {v.version} without shadow
                              </button>
                            ) : null}
                          </span>
                        ) : (
                          <span className="small muted">Administrator only</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        ) : null}

        {started ? (
          <p role="status" data-testid="shadow-started">
            Shadow started for version <span className="mono">{started.version}</span> (release <span className="mono">{started.release_id}</span>) on {pct(started.settings?.sample_rate, 0)} of questions.{' '}
            <Link to="/sources/shadow" search={{ release: started.release_id }}>
              Open the shadow report
            </Link>{' '}
            to follow it. Going live is a separate step there.
          </p>
        ) : null}
        {res ? (
          <p role="status" data-testid="activated">
            Version <span className="mono">{res.version}</span> is active{res.previous ? `, replacing ${res.previous}` : ''}, with no shadow period.{' '}
            {res.ask_bound ? 'Questions now use this mapping.' : `Questions do not use it yet${res.ask_reason ? `: ${res.ask_reason}` : '.'}`}
          </p>
        ) : null}
        {rels.some((r) => r.state === 'live' && r.shadow_skipped) && isAdmin ? (
          <p>
            <button type="button" className="btn" disabled={off.isPending} onClick={() => off.mutate()}>
              Deactivate the live mapping
            </button>
          </p>
        ) : null}

        {rels.length > 0 ? (
          <>
            <h3 className="small" style={{ margin: '12px 0 4px' }}>
              Releases for this source
            </h3>
            <table className="data" aria-label="Releases">
              <thead>
                <tr>
                  <th scope="col">Release</th>
                  <th scope="col">Version</th>
                  <th scope="col">State</th>
                  <th scope="col">Activated by</th>
                  <th scope="col">Promoted by</th>
                </tr>
              </thead>
              <tbody>
                {rels.map((r) => (
                  <tr key={r.release_id}>
                    <td>
                      <Link to="/sources/shadow" search={{ release: r.release_id }} className="mono">
                        {r.release_id}
                      </Link>
                    </td>
                    <td className="mono">{r.version}</td>
                    <td>
                      <ReleaseTag state={r.state} skipped={r.shadow_skipped} />
                    </td>
                    <td>{r.activated_by ?? 'not yet'}</td>
                    <td>{r.promoted_by ?? 'not yet'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : null}
        <p>
          <button type="button" className="btn" onClick={onBack}>
            Back
          </button>
        </p>
      </div>
    </section>
  );
}
