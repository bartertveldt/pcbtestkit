import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { request } from '../api/client';
import type { Session } from '../api/types';
import { Button, ErrorNotice, Field, inputClass } from '../ui/parts';

export function Login() {
  const client = useQueryClient();
  const [userName, setUserName] = useState('');
  const [password, setPassword] = useState('');
  const login = useMutation({ mutationFn: () => request<Session>('POST', '/auth/login', { userName, password }), onSuccess: (s) => client.setQueryData(['session'], s) });
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <form className="w-full max-w-sm space-y-4 rounded border border-line bg-panel p-6" onSubmit={(e) => { e.preventDefault(); login.mutate(); }}>
        <div className="flex items-center gap-3"><img src="/favicon.svg" alt="" width={32} height={32} /><h1 className="text-lg font-semibold">Machine Intelligence Platform</h1></div>
        <Field label="User name">{(p) => <input {...p} className={inputClass} autoComplete="username" autoFocus required value={userName} onChange={(e) => setUserName(e.target.value)} />}</Field>
        <Field label="Password">{(p) => <input {...p} type="password" className={inputClass} autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}</Field>
        {login.error && <ErrorNotice error={login.error} />}
        <Button type="submit" variant="primary" className="w-full" disabled={login.isPending}>{login.isPending ? 'Signing in…' : 'Sign in'}</Button>
      </form>
    </main>
  );
}
