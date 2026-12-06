/** The message of a failed request, as the person should read it. */
export function errText(e: unknown): string {
  return e instanceof Error ? e.message : 'unknown error';
}
