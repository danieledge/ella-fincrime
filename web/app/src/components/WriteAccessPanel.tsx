import { useId, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { SourceStatus } from '@ella/api-client';
import { Glyph, Notice } from '@ella/ui';
import { useApi } from '../api';
import { errText } from '../lib/errors';
import { useWho } from '../state/who';

const day = (iso?: string | null) => (iso ? iso.slice(0, 10) : '');
const short = (fp?: string | null) => (fp ? fp.slice(0, 8) : 'not reported');

/** What ELLA does and does not do about a write privilege. Plain statements, the same wherever the panel shows. */
export const DOES = [
  'Checks every request as read-only in the request layer, right before it leaves ELLA. That covers statements, query bodies, HTTP calls and tool calls.',
  'Blocks anything that is not a read and writes each refused attempt to the audit log.',
  'Asks the source for read-only intent where the engine supports it.',
  'Checks the account again on a schedule and whenever it reconnects.',
  'Keeps this warning on screen, in the status strip, for as long as it is true.',
] as const;

export const DOES_NOT = [
  'Use a write privilege. ELLA has no write function to call.',
  'Change or remove a privilege on the source. Fix the account there, then revoke the acknowledgement here.',
  'Hide the warning once it is acknowledged.',
  'Carry an acknowledgement over a change. A new or different write privilege voids it, and so does its expiry.',
] as const;

/**
 * The write-access warning for one source. It lists what was found (names masked), says what ELLA will and
 * will not do about it, and lets an administrator acknowledge it for a stated reason and a number of days, or
 * revoke an acknowledgement. Everyone else sees the same state and the record but no controls.
 */
export function WriteAccessPanel({ c }: { c: SourceStatus }) {
  const api = useApi();
  const qc = useQueryClient();
  const { who, isAdmin, known } = useWho();
  const id = useId();
  const [reveal, setReveal] = useState(false);
  const [reason, setReason] = useState('');
  const [days, setDays] = useState<string>('');
  const [read, setRead] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [why, setWhy] = useState('');
  const done = useRef<HTMLParagraphElement>(null);
  const [said, setSaid] = useState('');

  const blocked = c.state === 'blocked';
  const grants = c.grants ?? [];
  const full = c.privileges ?? [];
  const defDays = who?.ack_default_days ?? 90;
  const maxDays = who?.ack_max_days ?? 365;
  const nDays = days === '' ? defDays : Number(days);
  const daysOk = Number.isInteger(nDays) && nDays >= 1 && nDays <= maxDays;
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['status'] });
    void qc.invalidateQueries({ queryKey: ['governance'] });
  };

  const ack = useMutation({
    mutationFn: () => api.acknowledgePrivilege(c.id, { reason: reason.trim(), privileges: full, ttl_days: nDays }),
    onSuccess: (r) => {
      setReason('');
      setRead(false);
      setSaid(`Write access on ${c.id} acknowledged until ${day(r.expires_at)}. The warning stays on screen.`);
      refresh();
      requestAnimationFrame(() => done.current?.focus());
    },
  });
  const revoke = useMutation({
    mutationFn: () => api.revokePrivilege(c.id, why.trim()),
    onSuccess: () => {
      setWhy('');
      setRevoking(false);
      setSaid(`The acknowledgement for ${c.id} is revoked. The source is blocked until an administrator acknowledges the finding again.`);
      refresh();
      requestAnimationFrame(() => done.current?.focus());
    },
  });

  return (
    <section className="panel write-panel" aria-labelledby={`${id}-h`} data-testid="write-access-panel" data-source={c.id} data-state={c.state}>
      <div className="panel-h">
        <h2 id={`${id}-h`}>
          Write access on <span className="mono">{c.id}</span>
        </h2>
        <span className="tag" data-testid="write-state">
          <Glyph name={blocked ? 'cross' : 'diamond'} />
          {blocked ? 'Blocked until acknowledged' : 'Acknowledged'}
        </span>
      </div>
      <div className="panel-b">
        <p ref={done} tabIndex={-1} role="status" className="small" data-testid="write-said">
          {said}
        </p>
        <Notice role={blocked ? 'alert' : 'status'}>
          <strong>{blocked ? 'ELLA reads nothing from this source.' : 'ELLA reads this source, with the warning on.'}</strong>{' '}
          {blocked
            ? 'The account it connects with can write. An administrator has to acknowledge that, with a reason and an expiry, before any question can use this source.'
            : 'The account it connects with can write. An administrator acknowledged that. ELLA still only reads.'}
        </Notice>

        <h3 className="small" style={{ margin: '10px 0 4px' }}>
          Write privileges found ({c.grant_count})
        </h3>
        {isAdmin && grants.length > 0 ? (
          <>
            <table className="data" aria-label={`Write privileges found on ${c.id}`}>
              <thead>
                <tr>
                  <th scope="col">Privilege</th>
                  <th scope="col">On</th>
                </tr>
              </thead>
              <tbody>
                {grants.map((g, i) => (
                  <tr key={`${g.privilege}-${g.object}-${i}`}>
                    <td className="mono">{g.privilege}</td>
                    <td className="mono" data-testid="grant-object">
                      {reveal ? (full[i]?.split(' on ')[1] ?? '') : g.object || 'not named by the source'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">
              Object names are masked. <button type="button" className="btn btn-quiet" aria-pressed={reveal} onClick={() => setReveal(!reveal)}>{reveal ? 'Mask names' : 'Show full names'}</button>
            </p>
          </>
        ) : (
          <p className="small" data-testid="grant-count-only">
            {c.grant_count} write {c.grant_count === 1 ? 'privilege was' : 'privileges were'} found. Their names are shown to administrators only.
          </p>
        )}

        <div className="two-col">
          <div>
            <h3 className="small">What ELLA does</h3>
            <ul className="plain-list" data-testid="write-does">
              {DOES.map((t) => (
                <li key={t}>
                  <Glyph name="check" /> {t}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="small">What ELLA does not do</h3>
            <ul className="plain-list" data-testid="write-does-not">
              {DOES_NOT.map((t) => (
                <li key={t}>
                  <Glyph name="cross" /> {t}
                </li>
              ))}
            </ul>
          </div>
        </div>

        {!blocked ? (
          <dl className="facts" data-testid="ack-record" aria-label={`Acknowledgement for ${c.id}`}>
            <dt>Acknowledged by</dt>
            <dd>{c.acknowledged_by ?? 'not reported'}</dd>
            <dt>On</dt>
            <dd>{day(c.acknowledged_at) || 'not reported'}</dd>
            <dt>Expires</dt>
            <dd>{day(c.expires_at) || 'not reported'}</dd>
            <dt>Reason</dt>
            <dd>{isAdmin ? (c.reason ?? 'not recorded') : 'Shown to administrators.'}</dd>
            <dt>Bound to</dt>
            <dd>
              these {c.grant_count} privileges, fingerprint <span className="mono">{short(c.fingerprint)}</span>. A change to the set voids it.
            </dd>
          </dl>
        ) : null}

        {!known ? (
          <p className="small muted">Checking your role.</p>
        ) : !isAdmin ? (
          <Notice>
            <strong>Only an administrator can acknowledge or revoke.</strong> You can see the state and the record. To change it, ask an administrator.
          </Notice>
        ) : blocked ? (
          <form
            aria-label={`Acknowledge write access on ${c.id}`}
            onSubmit={(e) => {
              e.preventDefault();
              if (read && reason.trim().length >= 3 && daysOk) ack.mutate();
            }}
          >
            <label className="lbl" htmlFor={`${id}-reason`}>
              Reason
            </label>
            <textarea id={`${id}-reason`} className="field" value={reason} onChange={(e) => setReason(e.target.value)} aria-describedby={`${id}-reason-help`} required minLength={3} maxLength={500} />
            <p id={`${id}-reason-help`} className="small muted">
              Why may this account stay as it is, and who is fixing it? This is written to the audit log with your name.
            </p>
            <label className="lbl" htmlFor={`${id}-days`}>
              Expires after (days)
            </label>
            <input id={`${id}-days`} className="field" type="number" min={1} max={maxDays} value={days === '' ? String(defDays) : days} onChange={(e) => setDays(e.target.value)} aria-invalid={!daysOk} style={{ width: 90 }} />
            <span className="small muted"> Default {defDays}, at most {maxDays}.</span>
            <label className="radio-row" style={{ marginTop: 8 }}>
              <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} />
              <span>
                I have read the list above. This covers exactly these {c.grant_count} privileges (fingerprint <span className="mono">{short(c.fingerprint)}</span>).
              </span>
            </label>
            {ack.isError ? <Notice role="alert">{errText(ack.error)}</Notice> : null}
            <p>
              <button type="submit" className="btn btn-primary" disabled={!read || reason.trim().length < 3 || !daysOk || ack.isPending}>
                Acknowledge write access
              </button>
            </p>
          </form>
        ) : revoking ? (
          <form
            aria-label={`Revoke the acknowledgement on ${c.id}`}
            onSubmit={(e) => {
              e.preventDefault();
              if (why.trim().length >= 3) revoke.mutate();
            }}
          >
            <label className="lbl" htmlFor={`${id}-why`}>
              Reason for revoking
            </label>
            <textarea id={`${id}-why`} className="field" value={why} onChange={(e) => setWhy(e.target.value)} required minLength={3} maxLength={500} />
            <p className="small muted">The source is blocked again at once. Questions that need it stop until it is acknowledged.</p>
            {revoke.isError ? <Notice role="alert">{errText(revoke.error)}</Notice> : null}
            <p style={{ display: 'flex', gap: 8 }}>
              <button type="submit" className="btn btn-primary" disabled={why.trim().length < 3 || revoke.isPending}>
                Revoke acknowledgement
              </button>
              <button type="button" className="btn" onClick={() => setRevoking(false)}>
                Cancel
              </button>
            </p>
          </form>
        ) : (
          <p>
            <button type="button" className="btn" onClick={() => setRevoking(true)}>
              Revoke acknowledgement
            </button>
          </p>
        )}
      </div>
    </section>
  );
}
