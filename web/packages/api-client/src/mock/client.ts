import type { StreamEvent } from '@ella/stream-client';
import { ApiError, type ApiClient, type Connector, type RespondBody } from '../types';
import { ALERTS, mockTriage } from './alerts';
import { EV, mockHandleRows } from './data';
import { DISCOVERY } from './discovery';
import {
  specComparison,
  specDistribution,
  specGraph,
  specSankey,
  specShared,
  specStats,
  specTimeseries,
  specTransactions,
} from './specs';

export interface MockOptions {
  /** Pause between stream events, in milliseconds. 0 in tests. */
  delayMs?: number;
}

type Body = Record<string, unknown>;

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'));
    const t = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => {
      clearTimeout(t);
      reject(new DOMException('aborted', 'AbortError'));
    });
  });

/** Builds numbered events for one run so the stream looks like the real one. */
class Run {
  private seq: number;
  constructor(
    readonly id: string,
    startSeq = 0,
  ) {
    this.seq = startSeq;
  }
  ev(event: StreamEvent['event'], body: Body): StreamEvent {
    return { event, run_id: this.id, seq: this.seq++, ...body } as unknown as StreamEvent;
  }
}

const QUERIES = [
  { handle: 'h_flow01', language: 'SQL', text: "SELECT counterparty_from, counterparty_to, SUM(amount_base) AS amount_base\nFROM transactions\nWHERE account_id = 'ACCT_A' AND booked_at BETWEEN '2026-03-01' AND '2026-03-14'\nGROUP BY 1, 2" },
  { handle: 'h_daily01', language: 'SQL', text: "SELECT booked_at::date AS day, SUM(CASE WHEN direction = 'CR' THEN amount_base END) AS credits,\n       SUM(CASE WHEN direction = 'DR' THEN amount_base END) AS debits\nFROM transactions\nWHERE account_id = 'ACCT_A' GROUP BY 1 ORDER BY 1" },
];

function scenario(question: string, run: Run, resumed = false): StreamEvent[] {
  const q = question.toLowerCase();
  const out: StreamEvent[] = resumed ? [] : [run.ev('run_started', { kind: 'ask', question })];
  const step = (name: string) => out.push(run.ev('step_started', { step: name }), run.ev('step_finished', { step: name, ok: true }));

  if (/network|shares|share |address|device|link/.test(q)) {
    step('resolve_entities');
    step('traverse');
    out.push(
      run.ev('text_delta', { text: `PERSON_001 shares ADDR_003 with PERSON_007 [${EV.address}]. ` }),
      run.ev('text_delta', { text: `ACCT_F, ACCT_K and ACCT_B all log in from DEV_009 [${EV.device}]. ` }),
      run.ev('text_delta', { text: `ACCT_F and ACCT_K received 45,300 from ACCT_A in the window [${EV.flows}]. ` }),
      run.ev('view_spec', { spec: specGraph() }),
      run.ev('view_spec', { spec: specShared() }),
    );
    out.push(
      run.ev('run_finished', {
        status: 'done',
        answer: 'PERSON_001 and PERSON_007 share an address, and three accounts share one device.',
        handles: { h_net1n: { rowCount: 14 }, h_net1e: { rowCount: 18 }, h_net1t: { rowCount: 4 } },
        assumptions: ['Two hops from PERSON_001, all relationship types.'],
        followups: ['List the shared devices', 'Compare PERSON_001 and PERSON_007', 'Show the flows into ACCT_A'],
        queries: [{ handle: 'h_net1n', language: 'graph', text: 'MATCH (s:Person {id: "PERSON_001"})-[*1..2]-(n) RETURN n' }],
      }),
    );
    return out;
  }

  if (/compare|peer|distribution|turnover|segment/.test(q)) {
    step('resolve_entities');
    step('compare_to_baseline');
    out.push(
      run.ev('text_delta', { text: `ACCT_A received 48,200 in March, well above the segment [${EV.daily}]. ` }),
      run.ev('text_delta', { text: `PERSON_001 has a higher risk rating and an older KYC refresh than PERSON_007 [${EV.kyc}]. ` }),
      run.ev('view_spec', { spec: specDistribution() }),
      run.ev('view_spec', { spec: specComparison() }),
      run.ev('run_finished', {
        status: 'done',
        answer: 'ACCT_A is far above its segment and the peer group.',
        handles: { h_dist01: { rowCount: 37 }, h_dist02: { rowCount: 120 } },
        assumptions: ['Segment means accounts with the same customer segment code.', 'Peers are all personal and business accounts, March only.'],
        followups: ['Show the flows through ACCT_A', 'Who else shares an address with PERSON_001?'],
        queries: [{ handle: 'h_dist01', language: 'SQL', text: "SELECT account, SUM(amount_base) AS monthly_credits\nFROM transactions WHERE direction = 'CR' AND booked_at >= '2026-03-01' GROUP BY 1" }],
      }),
    );
    return out;
  }

  // Default: flows through the subject account.
  step('resolve_entities');
  step('search_transactions');
  step('choose_views');
  out.push(
    run.ev('text_delta', { text: `ACCT_A received six credits totalling 48,200 between 3 and 12 March [${EV.daily}]. ` }),
    run.ev('text_delta', { text: `94% of that left within 24 hours, to ACCT_F and ACCT_K [${EV.flows}]. ` }),
    run.ev('text_delta', { text: `The same account moved 6,100 in the 14 days before [${EV.daily}]. ` }),
    run.ev('view_spec', { spec: specStats() }),
    run.ev('view_spec', { spec: specSankey() }),
    run.ev('view_spec', { spec: specTimeseries() }),
    run.ev('view_spec', { spec: specTransactions() }),
    run.ev('run_finished', {
      status: 'done',
      answer: 'ACCT_A passed on 94% of its credits within a day.',
      handles: { h_flow01: { rowCount: 13 }, h_daily01: { rowCount: 14 }, h_tx01: { rowCount: 12 } },
      assumptions: ['Window is 1 to 14 March 2026, the alert window.', 'Amounts are in the base currency.'],
      followups: ['Who else shares an address with PERSON_001?', 'Compare ACCT_A with its peer group', 'Show only credits above 9,000'],
      queries: QUERIES,
    }),
  );
  return out;
}

function ambiguity(question: string, run: Run): StreamEvent[] {
  return [
    run.ev('run_started', { kind: 'ask', question }),
    run.ev('step_started', { step: 'resolve_concepts' }),
    run.ev('ambiguity', {
      term: 'high-risk',
      allow_assumption: true,
      candidates: [
        { concept_id: 'high_risk_customer', version: 2, label: 'High-risk customer', definition_text: 'Customers whose source risk rating is High.', count: 41 },
        { concept_id: 'high_risk_jurisdiction', version: 1, label: 'High-risk jurisdiction', definition_text: 'Counterparties in a country on the high-risk list.', count: 17 },
      ],
    }),
    run.ev('run_finished', { status: 'waiting' }),
  ];
}

const CONNECTORS: Connector[] = [
  { id: 'payments-store', state: 'ok', write_access: false, verified: true, banner: null, acknowledged_by: null },
  { id: 'tm-alert-feed', state: 'ok', write_access: false, verified: true, banner: null, acknowledged_by: null },
  { id: 'kyc-store', state: 'ok', write_access: false, verified: true, banner: null, acknowledged_by: null },
  { id: 'screening-index', state: 'degraded', write_access: false, verified: true, banner: 'Slow responses. Some lookups time out.', acknowledged_by: null },
];

export function createMockClient(opts: MockOptions = {}): ApiClient {
  const delay = opts.delayMs ?? 120;
  let n = 0;
  const pending = new Map<string, { question: string; nextSeq: number }>(); // runs waiting on a reply

  async function* play(events: StreamEvent[], signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    for (const e of events) {
      if (delay > 0) await sleep(e.event === 'text_delta' || e.event === 'view_spec' ? delay * 2 : delay, signal);
      else if (signal?.aborted) throw new DOMException('aborted', 'AbortError');
      yield e;
    }
  }

  return {
    mode: 'mock',
    ask(question, signal) {
      const run = new Run(`run_mock_${String(++n).padStart(3, '0')}`);
      if (/high[- ]risk/i.test(question)) {
        const events = ambiguity(question, run);
        pending.set(run.id, { question, nextSeq: events.length });
        return play(events, signal);
      }
      return play(scenario(question, run), signal);
    },
    respond(runId: string, body: RespondBody, signal) {
      const p = pending.get(runId);
      if (!p) {
        return play([{ event: 'error', run_id: runId, seq: 0, message: 'This run is not waiting for a reply.' } as StreamEvent], signal);
      }
      pending.delete(runId);
      // The same run carries on: sequence numbers continue after the paused part.
      const run = new Run(runId, p.nextSeq);
      const label = body.choice === 'high_risk_jurisdiction' ? 'High-risk jurisdiction' : 'High-risk customer';
      const events = [
        run.ev('text_delta', { text: `Using "${label}" as the meaning of high-risk. ` }),
        ...scenario('flows through ACCT_A', run, true),
      ];
      return play(events, signal);
    },
    async rows(handle, o) {
      if (delay > 0) await sleep(Math.min(delay, 80), o?.signal);
      const r = mockHandleRows(handle, o?.limit);
      if (!r) throw new ApiError(`Handle ${handle} was not found.`, 404);
      return r;
    },
    async alerts() {
      return ALERTS;
    },
    async triage(alertId) {
      const t = mockTriage(alertId);
      if (!t) throw new ApiError('Alert not found.', 404);
      return t;
    },
    async triageViews(alertId) {
      const a = ALERTS.find((x) => x.alert_id === alertId);
      if (!a) return [];
      return [
        { ...specSankey(a.account_id), id: `vs_flow${alertId.slice(-4)}` },
        { ...specTimeseries(a.account_id), id: `vs_ts${alertId.slice(-4)}` },
        { ...specGraph(), id: `vs_net${alertId.slice(-4)}` },
        { ...specTransactions(a.account_id), id: `vs_tx${alertId.slice(-4)}` },
      ];
    },
    async connectors() {
      return CONNECTORS;
    },
    async discovery() {
      return DISCOVERY;
    },
  };
}
