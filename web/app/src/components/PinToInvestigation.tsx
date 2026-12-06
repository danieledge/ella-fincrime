import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import type { InvPin } from '@ella/api-client';
import { Notice, Overlay } from '@ella/ui';
import { useApi } from '../api';

const errText = (e: unknown) => (e instanceof Error ? e.message : 'The request failed.');
const NEW = '__new__';

/** "Add to investigation": pin an evidence record or a view onto a board, or start a new board with it. */
export function PinToInvestigation({ pin, label = 'Add to investigation' }: { pin: InvPin; label?: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState('');
  const [title, setTitle] = useState('');
  const list = useQuery({ queryKey: ['investigations', api.mode], queryFn: () => api.investigations(), enabled: open, retry: false });
  const add = useMutation({
    mutationFn: async () => {
      const id = choice === NEW || (!choice && (list.data?.length ?? 0) === 0) ? (await api.createInvestigation(title.trim())).investigation_id : choice || (list.data?.[0]?.investigation_id as string);
      return api.pin(id, pin);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['investigations'] }),
  });
  const creating = choice === NEW || (list.isSuccess && list.data.length === 0);
  const target = choice || list.data?.[0]?.investigation_id || '';
  const ready = creating ? title.trim().length >= 3 : target !== '';
  return (
    <>
      <button type="button" className="btn btn-quiet" onClick={() => { add.reset(); setOpen(true); }}>{label}</button>
      <Overlay title="Add to investigation" isOpen={open} onClose={() => setOpen(false)}>
        <div style={{ minWidth: 'min(420px, 86vw)' }}>
          {list.isPending ? <p role="status">Loading your investigations…</p> : null}
          {list.isError ? <Notice role="alert">Investigations could not be loaded: {errText(list.error)}</Notice> : null}
          {list.isSuccess ? (
            <>
              {list.data.length > 0 ? (
                <>
                  <label className="lbl" htmlFor="inv-pick">Investigation</label>
                  <select id="inv-pick" className="field" value={choice || target} onChange={(e) => setChoice(e.target.value)}>
                    {list.data.map((i) => <option key={i.investigation_id} value={i.investigation_id}>{i.title}</option>)}
                    <option value={NEW}>A new investigation</option>
                  </select>
                </>
              ) : (
                <p className="small">You have no investigation yet. This starts one.</p>
              )}
              {creating ? (
                <>
                  <label className="lbl" htmlFor="inv-new" style={{ marginTop: 8 }}>Title of the new investigation</label>
                  <input id="inv-new" className="field" style={{ width: '100%' }} value={title} onChange={(e) => setTitle(e.target.value)} />
                </>
              ) : null}
              <p style={{ marginTop: 10 }}>
                <button type="button" className="btn btn-primary" aria-disabled={!ready || add.isPending} onClick={() => ready && add.mutate()}>
                  Add
                </button>
              </p>
            </>
          ) : null}
          {add.isError ? <Notice role="alert">{errText(add.error)}</Notice> : null}
          {add.isSuccess ? (
            <Notice role="status">
              Added to <strong>{add.data.title}</strong>. <Link to="/investigations" search={{ id: add.data.investigation_id }} onClick={() => setOpen(false)}>Open it</Link>
            </Notice>
          ) : null}
        </div>
      </Overlay>
    </>
  );
}
