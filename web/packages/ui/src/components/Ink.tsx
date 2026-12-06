import type { ReactNode } from 'react';

/** Machine ink: dotted left rule, tint and an "AI draft" mark. Pattern and text carry the meaning, not tint alone. */
export function MachineInk({
  children,
  label = 'AI draft',
  as: Tag = 'div',
  ...rest
}: {
  children: ReactNode;
  label?: string;
  as?: 'div' | 'section' | 'aside';
  'aria-label'?: string;
  className?: string;
}) {
  const { className, ...others } = rest;
  return (
    <Tag className={`ink-machine ${className ?? ''}`} data-ink="machine" {...others}>
      <span className="ink-mark">{label.toUpperCase()}</span>
      <div>{children}</div>
    </Tag>
  );
}

/** Human ink: solid accent rule with author and time. */
export function HumanInk({ children, by, at }: { children: ReactNode; by: string; at: string }) {
  return (
    <div className="ink-human" data-ink="human">
      <div>{children}</div>
      <div className="by">
        {by} · {at}
      </div>
    </div>
  );
}

/** Source ink is the default text; this wrapper only marks it for tests and print. */
export function SourceInk({ children }: { children: ReactNode }) {
  return (
    <div className="ink-source" data-ink="source">
      {children}
    </div>
  );
}

export function Notice({ children, role }: { children: ReactNode; role?: 'status' | 'alert' }) {
  return (
    <div className="notice" role={role} data-testid="notice">
      {children}
    </div>
  );
}
