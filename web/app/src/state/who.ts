import { useQuery } from '@tanstack/react-query';
import { useApi } from '../api';
import { useSession } from './session';

/**
 * Who the token belongs to, so a screen can show an action as unavailable to this person and say why.
 * It is only a hint: the server checks the role on every call and its refusal is what counts.
 */
export function useWho() {
  const api = useApi();
  const token = useSession((s) => s.token);
  const mockRole = useSession((s) => s.mockRole);
  const q = useQuery({ queryKey: ['whoami', api.mode, token, mockRole], queryFn: () => api.whoami(), retry: false, staleTime: 60_000 });
  return {
    who: q.data ?? null,
    known: q.isSuccess,
    isAdmin: q.data?.is_admin ?? false,
    isApprover: q.data?.is_approver ?? false,
    subject: q.data?.subject ?? null,
  };
}
