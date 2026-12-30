import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { request } from '../api/client';
import { useUsers } from '../api/queries';
import type { Role, User } from '../api/types';
import { useSession } from '../ui/hooks';
import { Button, Dialog, ErrorNotice, Field, inputClass, Loaded, Panel, tableClass } from '../ui/parts';

const roles: Record<Role, string> = {
  viewer: 'Sees machines and their state', operator: 'Also runs simulations', engineer: 'Also changes definitions, configuration and firmware', administrator: 'Also manages users',
};

function UserDialog({ user, onClose }: { user?: User; onClose: () => void }) {
  const client = useQueryClient();
  const [name, setName] = useState('');
  const [role, setRole] = useState<Role>(user?.role ?? 'viewer');
  const [password, setPassword] = useState('');
  const save = useMutation({
    mutationFn: () => user ? request('PATCH', `/users/${encodeURIComponent(user.name)}`, { role: role === user.role ? undefined : role, password: password || undefined }) : request('POST', '/users', { name, role, password }),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['users'] }); onClose(); },
  });
  return (
    <Dialog title={user ? `Change ${user.name}` : 'Add a user'} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {!user && <Field label="User name">{(p) => <input {...p} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" required />}</Field>}
        <Field label="Role" hint={`${roles[role]}.`}>{(p) => <select {...p} className={inputClass} value={role} onChange={(e) => setRole(e.target.value as Role)}>{Object.keys(roles).map((r) => <option key={r} value={r}>{r[0]!.toUpperCase() + r.slice(1)}</option>)}</select>}</Field>
        <Field label={user ? 'New password' : 'Password'} hint={user ? 'Leave empty to keep the current one. A change ends their sessions.' : undefined}>{(p) => <input {...p} type="password" autoComplete="new-password" className={inputClass} value={password} onChange={(e) => setPassword(e.target.value)} required={!user} />}</Field>
        {save.error && <ErrorNotice error={save.error} />}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={save.isPending}>Save</Button></div>
      </form>
    </Dialog>
  );
}

export function UsersPage() {
  const users = useUsers();
  const session = useSession();
  const client = useQueryClient();
  const [open, setOpen] = useState<User | 'new' | null>(null);
  const toggle = useMutation({ mutationFn: (u: User) => request('PATCH', `/users/${encodeURIComponent(u.name)}`, { disabled: !u.disabled }), onSuccess: () => client.invalidateQueries({ queryKey: ['users'] }) });
  return (
    <div className="space-y-4 p-4 md:p-6">
      <div className="flex items-center justify-between"><h1 className="text-xl font-semibold">Users</h1><Button onClick={() => setOpen('new')}>Add user</Button></div>
      {toggle.error && <ErrorNotice error={toggle.error} />}
      <Panel flush><Loaded query={users}>{(list) => (
        <table className={tableClass}><thead><tr><th>Name</th><th>Role</th><th>Access</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{list.map((u) => (
          <tr key={u.name}><td className="font-medium">{u.name}</td><td>{u.role[0]!.toUpperCase() + u.role.slice(1)}<span className="block text-sm text-muted">{roles[u.role]}</span></td><td>{u.disabled ? 'Disabled' : 'Active'}</td>
            <td><div className="flex justify-end gap-2"><Button onClick={() => setOpen(u)}>Change</Button>{u.name !== session.userName && <Button variant={u.disabled ? 'secondary' : 'danger'} onClick={() => toggle.mutate(u)} disabled={toggle.isPending}>{u.disabled ? 'Enable' : 'Disable'}</Button>}</div></td></tr>))}</tbody></table>)}
      </Loaded></Panel>
      {open && <UserDialog user={open === 'new' ? undefined : open} onClose={() => setOpen(null)} />}
    </div>
  );
}
