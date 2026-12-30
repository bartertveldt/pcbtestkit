import { X } from 'lucide-react';
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { ApiError } from '../api/client';
import { formatAgo, formatDateTime } from './format';
import { useNow } from './hooks';

export function Panel({ title, actions, children, className = '', flush = false }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={`min-w-0 rounded border border-line bg-panel ${className}`}>
      {title && (
        <header className="flex min-h-11 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-4 py-1.5">
          <h2 className="font-semibold">{title}</h2>
          {actions}
        </header>
      )}
      <div className={flush ? 'relative overflow-x-auto' : 'p-4'}>{children}</div>
    </section>
  );
}

const variants = {
  primary: 'bg-accent text-panel border-transparent hover:opacity-90',
  secondary: 'bg-raised border-line-strong hover:border-ink',
  danger: 'border-error text-error hover:bg-error-soft',
  quiet: 'border-transparent text-accent hover:bg-raised',
};
export function Button({ variant = 'secondary', className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof variants }) {
  return <button type="button" {...props} className={`inline-flex min-h-8 items-center justify-center gap-1.5 rounded border px-3 py-1 text-sm font-medium whitespace-nowrap disabled:opacity-50 ${variants[variant]} ${className}`} />;
}

export const inputClass = 'min-h-8 w-full rounded border border-line-strong bg-panel px-2 py-1 text-base text-ink placeholder:text-muted disabled:bg-raised disabled:text-muted';

export function Field({ label, hint, error, children }: { label: ReactNode; hint?: ReactNode; error?: string; children: (props: { id: string; 'aria-describedby'?: string; 'aria-invalid'?: boolean }) => ReactNode }) {
  const id = useId();
  const described = hint || error ? `${id}-note` : undefined;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">{label}</label>
      {children({ id, 'aria-describedby': described, 'aria-invalid': error ? true : undefined })}
      {described && <p id={described} className={`mt-1 text-sm ${error ? 'text-error' : 'text-muted'}`}>{error ?? hint}</p>}
    </div>
  );
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warning' | 'error'; children: ReactNode }) {
  const style = { info: 'bg-accent-soft', warning: 'bg-warn-soft', error: 'bg-error-soft' }[tone];
  return <div role={tone === 'error' ? 'alert' : 'status'} className={`rounded px-3 py-2 text-base ${style}`}>{children}</div>;
}

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  const issues = error instanceof ApiError ? error.issues : [];
  return (
    <Notice tone="error">
      <p>{error instanceof Error ? error.message : 'Something went wrong.'}</p>
      {issues.length > 0 && <ul className="mt-1 list-disc pl-5">{issues.map((i) => <li key={i.path + i.message}>{i.path && <code className="font-mono text-sm">{i.path}: </code>}{i.message}</li>)}</ul>}
      {retry && <Button className="mt-2" onClick={retry}>Try again</Button>}
    </Notice>
  );
}

/** The usual three outcomes of a request in one place. */
export function Loaded<T>({ query, children }: { query: { data?: T; error: unknown; refetch: () => unknown }; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return children(query.data);
  if (query.error) return <ErrorNotice error={query.error} retry={() => void query.refetch()} />;
  return <p className="p-4 text-muted" role="status">Loading…</p>;
}

export function Empty({ children }: { children: ReactNode }) { return <p className="p-4 text-muted">{children}</p>; }

export function Dialog({ title, onClose, children, wide = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => { if (!ref.current!.open) ref.current!.showModal(); }, []);
  return (
    <dialog ref={ref} aria-labelledby={titleId} onClose={onClose} className={`m-auto max-h-[90vh] w-[calc(100vw-2rem)] overflow-y-auto rounded border border-line-strong bg-panel text-ink shadow-xl backdrop:bg-black/50 ${wide ? 'max-w-4xl' : 'max-w-lg'}`}>
      <header className="sticky top-0 flex items-center justify-between border-b border-line bg-panel px-4 py-2">
        <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
        <button type="button" aria-label="Close" onClick={() => ref.current!.close()} className="rounded p-1.5 text-muted hover:bg-raised"><X size={18} /></button>
      </header>
      <div className="p-4">{children}</div>
    </dialog>
  );
}

export function Ago({ at }: { at: string }) {
  const now = useNow();
  return <time dateTime={at} title={formatDateTime(at)} className="whitespace-nowrap">{formatAgo(at, now)}</time>;
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(8rem,auto)_1fr] gap-x-4 gap-y-1.5">
      {items.filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}
    </dl>
  );
}

export const tableClass = 'w-full text-left text-base [&_td]:px-4 [&_td]:py-2 [&_td]:align-top [&_th]:px-4 [&_th]:py-2 [&_th]:text-sm [&_th]:font-medium [&_th]:text-muted [&_tbody_tr]:border-t [&_tbody_tr]:border-line';
