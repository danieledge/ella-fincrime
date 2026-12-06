/**
 * Compile-time check that the stream types the web app reduces over match the ones the API
 * documents. If the backend changes an event and the client is regenerated, `tsc` fails here until
 * packages/stream-client/src/types.ts follows.
 *
 * The generated types carry an open index signature (the API allows extra keys), so the check is
 * made on the declared keys only, in both directions.
 */
import type { StreamEvent } from '@ella/stream-client';
import type { StreamEventSchema } from './types';

type Known<T> = { [K in keyof T as string extends K ? never : K]: T[K] };
type Distribute<T> = T extends unknown ? Known<T> : never;
type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
const assertTrue = <T extends true>(): T | undefined => undefined;

assertTrue<Same<Distribute<StreamEvent>, Distribute<StreamEventSchema>>>();
export {};
