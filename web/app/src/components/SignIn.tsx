import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { MOCK_ROLES, MOCK_WHO } from '@ella/api-client';
import { config } from '../config';
import { useSession } from '../state/session';

export function SignIn({ onDone }: { onDone: () => void }) {
  const { token, setToken, mockRole, setMockRole } = useSession();
  const qc = useQueryClient();
  const [value, setValue] = useState('');
  if (config.mode === 'mock') {
    return (
      <div>
        <p>Mock mode runs on fixed fixtures and needs no token. Set VITE_ELLA_API_MODE=real to use the API.</p>
        <fieldset className="assess">
          <legend>Act as</legend>
          {MOCK_ROLES.map((r) => (
            <label key={r} className="radio-row">
              <input
                type="radio"
                name="mock-role"
                value={r}
                checked={mockRole === r}
                onChange={() => {
                  setMockRole(r);
                  void qc.invalidateQueries();
                }}
              />
              <span>
                {r} <span className="small muted">({MOCK_WHO[r].subject})</span>
              </span>
            </label>
          ))}
        </fieldset>
        <p className="small muted">The fixtures follow the server's role rules, so each screen can be tried as each person.</p>
      </div>
    );
  }
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setToken(value.trim() || null);
        setValue('');
        onDone();
      }}
    >
      <p className="small muted">
        Paste a bearer token for the API. It is kept in this tab's session storage and sent as an Authorization
        header. It is not written to any file.
      </p>
      <label className="lbl" htmlFor="api-token">
        API token
      </label>
      <input id="api-token" className="field" type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} style={{ width: '100%' }} />
      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <button type="submit" className="btn btn-primary">
          Save token
        </button>
        {token ? (
          <button
            type="button"
            className="btn"
            onClick={() => {
              setToken(null);
              onDone();
            }}
          >
            Sign out
          </button>
        ) : null}
      </div>
    </form>
  );
}
