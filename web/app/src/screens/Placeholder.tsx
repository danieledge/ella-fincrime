export function Placeholder({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="page">
      <div className="page-head">
        <h1>{title}</h1>
      </div>
      <p className="muted" style={{ maxWidth: '60ch' }}>{children}</p>
    </div>
  );
}
