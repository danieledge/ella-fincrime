import { useState } from 'react';
import { config } from '../config';
import { useSession } from '../state/session';

export function SignIn({ onDone }: { onDone: () => void }) {
  const { token, setToken } = useSession();
  const [value, setValue] = useState('');
  if (config.mode === 'mock') {
    return <p>Mock mode runs on fixed fixtures and needs no token. Set VITE_ELLA_API_MODE=real to use the API.</p>;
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
