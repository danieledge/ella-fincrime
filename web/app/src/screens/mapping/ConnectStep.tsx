import { useQuery } from '@tanstack/react-query';
import { Glyph, Notice } from '@ella/ui';
import { useApi } from '../../api';
import { WriteAccessPanel } from '../../components/WriteAccessPanel';
import { errText } from '../../lib/errors';

/** What the read-only check found, in words. Used here and on the discover step. */
export interface PrivilegeInfo {
  state: string;
  write_access: boolean;
  verified?: boolean | null;
  banner?: string | null;
  acknowledged_by?: string | null;
  acknowledged_at?: string | null;
  expires_at?: string | null;
  privileges?: string[] | null;
}

export function PrivilegeResult({ c }: { c: PrivilegeInfo }) {
  const blocked = c.state === 'blocked';
  return (
    <div role="group" aria-label="Read-only check" data-testid="privilege-result">
      <ul className="checklist">
        <li>
          <Glyph name={c.verified ? 'check' : 'dash'} /> {c.verified ? 'Account checked against the source' : 'Account could not be fully checked; an owner attestation is needed'}
        </li>
        <li>
          <Glyph name={c.write_access ? 'cross' : 'check'} />{' '}
          {c.write_access ? 'The account can write to this source' : 'No write, admin or scripting privileges found'}
        </li>
      </ul>
      {c.write_access ? (
        <Notice role={blocked ? 'alert' : 'status'}>
          <strong>{blocked ? 'Blocked.' : 'Write access acknowledged.'}</strong>{' '}
          {blocked
            ? 'ELLA reads nothing from this source until an administrator has acknowledged the finding, with a reason and an expiry.'
            : `Acknowledged by ${c.acknowledged_by ?? 'an administrator'}${c.acknowledged_at ? ` on ${c.acknowledged_at.slice(0, 10)}` : ''}${c.expires_at ? `, until ${c.expires_at.slice(0, 10)}` : ''}. ELLA still only reads. The warning stays on screen for as long as it is true.`}{' '}
          {c.banner}
          {c.privileges?.length ? (
            <>
              {' '}
              Privileges found: <span className="mono">{c.privileges.join(', ')}</span>.
            </>
          ) : null}
        </Notice>
      ) : null}
    </div>
  );
}

export function ConnectStep({ connector, onPick, onNext }: { connector: string; onPick: (id: string) => void; onNext: () => void }) {
  const api = useApi();
  const status = useQuery({ queryKey: ['status', api.mode], queryFn: () => api.status(), retry: false });
  const list = status.data?.connectors ?? [];
  const chosen = list.find((c) => c.id === connector);

  return (
    <section aria-labelledby="step-connect" className="panel">
      <div className="panel-h">
        <h2 id="step-connect">1 Connect</h2>
        <span className="small muted">Credentials are never typed here. A connector is set up by an administrator with a secret reference.</span>
      </div>
      <div className="panel-b">
        {status.isError ? <Notice role="alert">{errText(status.error)}</Notice> : null}
        <fieldset className="assess">
          <legend>Source to examine</legend>
          {list.map((c) => (
            <label key={c.id} className="radio-row">
              <input type="radio" name="connector" value={c.id} checked={connector === c.id} onChange={() => onPick(c.id)} />
              <span>
                <span className="mono">{c.id}</span> <span className="small muted">{c.connector_class}, {c.datasets.length} datasets</span>
                {c.state === 'blocked' ? <span className="tag" style={{ marginLeft: 6 }}>Blocked</span> : null}
              </span>
            </label>
          ))}
          {status.data && list.length === 0 ? <p className="small muted">No source is connected.</p> : null}
        </fieldset>
        {chosen ? (
          <>
            <h3 className="small" style={{ margin: '8px 0 4px' }}>Read-only check for {chosen.id}</h3>
            <PrivilegeResult c={chosen} />
            {chosen.write_access ? <WriteAccessPanel c={chosen} /> : null}
          </>
        ) : (
          <p className="small muted">Choose a source to see what the read-only check found.</p>
        )}
        <p>
          <button type="button" className="btn btn-primary" disabled={!chosen || chosen.state === 'blocked'} onClick={onNext}>
            Next: scope
          </button>
        </p>
      </div>
    </section>
  );
}
