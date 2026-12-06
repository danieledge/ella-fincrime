import { EVENT_NAMES, type SseFrame, type StreamEvent } from './types';

/**
 * Incremental parser for text/event-stream. Chunks can split a frame anywhere, including between
 * a CR and its LF, so the buffer is kept until a blank line arrives.
 */
export class SseParser {
  private buf = '';

  push(chunk: string): SseFrame[] {
    this.buf += chunk;
    const frames: SseFrame[] = [];
    // Normalise line endings, but keep a trailing CR: its LF may be in the next chunk.
    const trailingCr = this.buf.endsWith('\r');
    let text = trailingCr ? this.buf.slice(0, -1) : this.buf;
    text = text.replace(/\r\n?/g, '\n');
    const parts = text.split('\n\n');
    const rest = parts.pop() ?? '';
    this.buf = rest + (trailingCr ? '\r' : '');
    for (const part of parts) {
      const f = parseFrame(part);
      if (f) frames.push(f);
    }
    return frames;
  }

  /** Call at end of stream. A final frame with no blank line after it is still delivered. */
  flush(): SseFrame[] {
    const text = this.buf.replace(/\r\n?/g, '\n').trim();
    this.buf = '';
    if (!text) return [];
    const f = parseFrame(text);
    return f ? [f] : [];
  }
}

function parseFrame(block: string): SseFrame | null {
  let event = 'message';
  let id: string | undefined;
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line === '' || line.startsWith(':')) continue;
    const i = line.indexOf(':');
    const field = i === -1 ? line : line.slice(0, i);
    let value = i === -1 ? '' : line.slice(i + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event = value;
    else if (field === 'data') data.push(value);
    else if (field === 'id') id = value;
  }
  if (data.length === 0) return null;
  return { event, data: data.join('\n'), id };
}

export type FrameResult =
  | { ok: true; event: StreamEvent }
  | { ok: false; reason: string; frame: SseFrame };

/** Turn a frame into a typed event. Unknown names and bad JSON come back as errors; nothing throws. */
export function decodeFrame(frame: SseFrame): FrameResult {
  if (!(EVENT_NAMES as readonly string[]).includes(frame.event)) {
    return { ok: false, reason: `unknown event "${frame.event}"`, frame };
  }
  let payload: unknown;
  try {
    payload = JSON.parse(frame.data);
  } catch {
    return { ok: false, reason: 'data is not valid JSON', frame };
  }
  if (typeof payload !== 'object' || payload === null || Array.isArray(payload)) {
    return { ok: false, reason: 'data is not an object', frame };
  }
  const p = payload as Record<string, unknown>;
  if (typeof p.run_id !== 'string' || typeof p.seq !== 'number') {
    return { ok: false, reason: 'missing run_id or seq', frame };
  }
  return { ok: true, event: { ...p, event: frame.event } as unknown as StreamEvent };
}

/** Read a fetch body as events. Frames that cannot be decoded are reported through `onBad`, then skipped. */
export async function* readEvents(
  body: ReadableStream<Uint8Array>,
  onBad?: (r: Extract<FrameResult, { ok: false }>) => void,
): AsyncGenerator<StreamEvent> {
  const reader = body.getReader();
  const dec = new TextDecoder();
  const parser = new SseParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      const frames = done ? parser.flush() : parser.push(dec.decode(value, { stream: true }));
      for (const f of frames) {
        const r = decodeFrame(f);
        if (r.ok) yield r.event;
        else onBad?.(r);
      }
      if (done) return;
    }
  } finally {
    reader.releaseLock();
  }
}
