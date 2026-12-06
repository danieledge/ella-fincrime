import { useQuery } from '@tanstack/react-query';
import { EvidenceChip, Notice, TabSet, type TabDef } from '@ella/ui';
import { SpecView, resolveSpec, useEvidence } from '@ella/view-registry';
import type { Workspace } from '@ella/api-client';
import { useApi } from '../api';

export type EvidenceTab = 'flows' | 'timeline' | 'network' | 'records' | 'documents';

/** What the Records tab lists besides the payments: every evidence item the run stored. */
function EvidenceTable({ w }: { w: Workspace }) {
  const ev = useEvidence();
  return (
    <table className="data" aria-label="Evidence items">
      <thead>
        <tr>
          <th scope="col">Evidence</th>
          <th scope="col">Query</th>
          <th scope="col" className="num">Rows</th>
        </tr>
      </thead>
      <tbody>
        {w.evidence.map((e) => (
          <tr key={e.evidence_id}>
            <td><EvidenceChip meta={ev.meta(e.evidence_id)} onOpen={ev.open} /></td>
            <td className="mono">{e.tool}</td>
            <td className="num">{e.row_count}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * The evidence tabs of the triage screen. The server composes each view as a view spec over result handles
 * from the evidence the run stored, and the registry draws it, with the table twin the registry gives every
 * chart. Documents is a placeholder: no document source is connected, and the tab says so.
 */
export function TriageViews({ w, tab, onTab }: { w: Workspace; tab: EvidenceTab; onTab: (t: EvidenceTab) => void }) {
  const api = useApi();
  const alertId = w.alert.alert_id;
  const runId = w.run?.run_id ?? null;
  const q = useQuery({ queryKey: ['views', api.mode, alertId, runId], queryFn: () => api.views(alertId), enabled: runId !== null, retry: false, staleTime: 60_000 });

  const slot = (id: string) => q.data?.views.find((v) => v.id === id);
  const view = (id: string): React.ReactNode => {
    if (q.isPending) return <p className="muted small" role="status">Building the view from the stored evidence…</p>;
    if (q.isError) return <Notice role="alert">The views could not be built: {q.error instanceof Error ? q.error.message : 'unknown error'}. The evidence list in the Records tab is still available.</Notice>;
    const s = slot(id);
    if (!s || !s.spec) return <Notice>{s?.empty_reason ?? 'Nothing to show for this tab.'}</Notice>;
    return <SpecView raw={s.spec} />;
  };

  const tabs: TabDef[] = [
    { id: 'flows', label: 'Flows', content: view('flows') },
    { id: 'timeline', label: 'Timeline', content: view('timeline') },
    { id: 'network', label: 'Network', content: view('network') },
    {
      id: 'records',
      label: 'Records',
      content: (
        <div>
          {view('records')}
          <h3 className="small" style={{ margin: '12px 0 4px' }}>Evidence items</h3>
          <EvidenceTable w={w} />
        </div>
      ),
    },
    {
      id: 'documents',
      label: 'Documents',
      content: (
        <Notice>
          <strong>Not connected.</strong> {q.data?.documents.note ?? 'No document source is connected. Nothing is shown in its place.'}
        </Notice>
      ),
    },
  ];
  const spec = q.data?.views.find((v) => v.id === tab)?.spec;
  const kind = spec ? resolveSpec(spec).spec?.kind : null;
  return (
    <div data-testid="evidence-tabs" data-tab-kind={kind ?? ''}>
      <TabSet tabs={tabs} selected={tab} onSelect={(t) => onTab(t as EvidenceTab)} label="Evidence views" />
      <p className="small muted" style={{ marginTop: 6 }}>
        Keys: <kbd>f</kbd> flows, <kbd>t</kbd> timeline, <kbd>g</kbd> network, <kbd>v</kbd> chart or table.
      </p>
    </div>
  );
}
