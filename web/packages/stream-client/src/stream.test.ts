import { describe, expect, it } from 'vitest';
import { SseParser, decodeFrame, readEvents } from './parser';
import { initialAskState, reduceAll, reduceEvent, resume, startAsk } from './reducer';
import type { StreamEvent } from './types';

const ev = (seq: number, event: string, body: object = {}, run = 'run_1') =>
  ({ event, run_id: run, seq, ...body }) as unknown as StreamEvent;

describe('SseParser', () => {
  it('parses frames split at arbitrary points', () => {
    const p = new SseParser();
    const text = 'event: text_delta\ndata: {"run_id":"r","seq":1,"text":"hi"}\n\nevent: error\ndata: {"run_id":"r","seq":2,"message":"x"}\n\n';
    const frames = [];
    for (const ch of text) frames.push(...p.push(ch)); // one character at a time
    expect(frames.map((f) => f.event)).toEqual(['text_delta', 'error']);
  });

  it('handles CRLF, including a CR and LF split across chunks', () => {
    const p = new SseParser();
    const a = p.push('event: step_started\r\ndata: {"run_id":"r","seq":0,"step":"a"}\r');
    const b = p.push('\n\r\n');
    expect([...a, ...b]).toHaveLength(1);
    expect(b[0]?.event).toBe('step_started');
  });

  it('joins multi-line data and skips comments', () => {
    const p = new SseParser();
    const [f] = p.push(': keep-alive\nevent: view_spec\ndata: {"a":\ndata: 1}\n\n');
    expect(f?.data).toBe('{"a":\n1}');
  });

  it('delivers a last frame that has no blank line after it', () => {
    const p = new SseParser();
    expect(p.push('event: error\ndata: {"run_id":"r","seq":0,"message":"m"}\n')).toHaveLength(0);
    expect(p.flush()).toHaveLength(1);
  });
});

describe('decodeFrame', () => {
  it('rejects unknown events, bad JSON, non-objects and missing run_id or seq', () => {
    const bad = (event: string, data: string) => decodeFrame({ event, data });
    expect(bad('nope', '{}').ok).toBe(false);
    expect(bad('error', '{oops').ok).toBe(false);
    expect(bad('error', '[1]').ok).toBe(false);
    expect(bad('error', '{"message":"x"}').ok).toBe(false);
  });
  it('returns a typed event', () => {
    const r = decodeFrame({ event: 'text_delta', data: '{"run_id":"r","seq":3,"text":"a"}' });
    expect(r.ok && r.event.event).toBe('text_delta');
  });
});

describe('readEvents', () => {
  it('reads events from a byte stream and reports frames it cannot decode', async () => {
    const enc = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(enc.encode('event: step_started\ndata: {"run_id":"r","seq":0,"step":"a"}\n\nevent: mystery\ndata: {}\n\n'));
        c.enqueue(enc.encode('event: text_delta\ndata: {"run_id":"r","seq":1,"text":"x"}\n\n'));
        c.close();
      },
    });
    const bad: string[] = [];
    const out: string[] = [];
    for await (const e of readEvents(body, (b) => bad.push(b.reason))) out.push(e.event);
    expect(out).toEqual(['step_started', 'text_delta']);
    expect(bad).toEqual(['unknown event "mystery"']);
  });
});

describe('reducer', () => {
  it('builds an answer from a run', () => {
    const s = reduceAll(
      [
        ev(0, 'run_started', { kind: 'ask', question: 'q?' }),
        ev(1, 'step_started', { step: 'a' }),
        ev(2, 'step_finished', { step: 'a', ok: true }),
        ev(3, 'text_delta', { text: 'One. ' }),
        ev(4, 'text_delta', { text: 'Two.' }),
        ev(5, 'view_spec', { spec: { id: 'vs_x' } }),
        ev(6, 'run_finished', { status: 'done', answer: 'ok', assumptions: ['a'] }),
      ],
      startAsk('q?'),
    );
    expect(s.status).toBe('done');
    expect(s.text).toBe('One. Two.');
    expect(s.steps).toEqual([{ step: 'a', status: 'ok' }]);
    expect(s.specs).toHaveLength(1);
    expect(s.assumptions).toEqual(['a']);
  });

  it('ignores a repeated or older event and counts it', () => {
    let s = reduceEvent(initialAskState, ev(0, 'text_delta', { text: 'a' }));
    s = reduceEvent(s, ev(1, 'text_delta', { text: 'b' }));
    s = reduceEvent(s, ev(1, 'text_delta', { text: 'b' }));
    s = reduceEvent(s, ev(0, 'text_delta', { text: 'a' }));
    expect(s.text).toBe('ab');
    expect(s.duplicates).toBe(2);
  });

  it('counts a jump in seq as a gap but keeps going', () => {
    let s = reduceEvent(initialAskState, ev(0, 'text_delta', { text: 'a' }));
    s = reduceEvent(s, ev(3, 'text_delta', { text: 'b' }));
    expect(s.text).toBe('ab');
    expect(s.gaps).toBe(1);
  });

  it('does not mix in events from another run', () => {
    let s = reduceEvent(initialAskState, ev(0, 'text_delta', { text: 'a' }, 'run_1'));
    s = reduceEvent(s, ev(1, 'text_delta', { text: 'X' }, 'run_2'));
    expect(s.text).toBe('a');
  });

  it('waits on an ambiguity, then continues after resume', () => {
    let s = reduceAll([
      ev(0, 'run_started', { kind: 'ask', question: 'q' }),
      ev(1, 'ambiguity', { term: 't', candidates: [{ concept_id: 'c', label: 'C' }], allow_assumption: true }),
      ev(2, 'run_finished', { status: 'waiting' }),
    ]);
    expect(s.status).toBe('waiting');
    expect(s.ambiguity?.term).toBe('t');
    s = resume(s);
    expect(s.status).toBe('running');
    expect(s.ambiguity).toBeNull();
    s = reduceEvent(s, ev(3, 'run_finished', { status: 'done' }));
    expect(s.status).toBe('done');
  });

  it('records an error', () => {
    const s = reduceEvent(initialAskState, ev(0, 'error', { message: 'bad' }));
    expect(s.status).toBe('error');
    expect(s.error).toBe('bad');
  });

  it('marks a step failed and handles a finish with no start', () => {
    const s = reduceAll([ev(0, 'step_started', { step: 'a' }), ev(1, 'step_finished', { step: 'a', ok: false }), ev(2, 'step_finished', { step: 'b', ok: true })]);
    expect(s.steps).toEqual([
      { step: 'a', status: 'failed' },
      { step: 'b', status: 'ok' },
    ]);
  });
});
