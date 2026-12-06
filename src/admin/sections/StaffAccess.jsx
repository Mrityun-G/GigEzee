import React, { useState } from 'react';
import { Check, KeyRound, Minus, Plus, Trash2, UserCog } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useStaff } from '../context';
import {
  Badge, Button, Card, DataTable, Field, FilterRow, Input, JsonView, KeyValue, Loaded, Modal, Mono,
  Notice, PageHeader, Pagination, PermissionNote, SearchInput, Select, Tabs, useDialog, useToast
} from '../ui';
import { dateTime, providerLabel, timeAgo } from '../format';
import { RolePermissions, SessionsPanel } from './portalPanels';
import { MyTwoStepCard } from '../mfa';

const ROLE_CHOICES = [
  { value: 'ADMIN', label: 'Admin: everything except managing staff' },
  { value: 'FINANCE', label: 'Finance Admin: payments, refunds, payouts, ledger, reports' },
  { value: 'OPERATIONS', label: 'Operations Admin: partners, verification, bookings, evidence, customers' },
  { value: 'SUPPORT', label: 'Support Admin: complaints, evidence review, emergencies, chats' },
  { value: 'VIEWER', label: 'Viewer: read-only' },
  { value: 'OWNER', label: 'Super Admin: everything, including staff and sessions' }
];

const AddStaff = ({ onClose, onSaved }) => {
  const toast = useToast();
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [role, setRole] = useState('VIEWER');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const save = async () => {
    setSaving(true);
    setError('');

    try {
      await adminFetch('/admin/staff', { method: 'POST', body: { email: email.trim(), role, name: name.trim() || undefined } });
      toast(`${email.trim()} added. They sign in at this address with that email.`, 'good');
      onSaved();
      onClose();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="Add a staff member"
      footer={(
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={saving} disabled={!email.trim()} onClick={save}>Add</Button>
        </>
      )}
    >
      {error && <Notice tone="critical" className="mb-3">{error}</Notice>}
      <div className="space-y-3">
        <Field label="Their email" hint="They sign in with Google or a password on this address, and must verify it.">
          <Input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoFocus />
        </Field>
        <Field label="Name (optional)">
          <Input value={name} maxLength={100} onChange={(event) => setName(event.target.value)} />
        </Field>
        <Field label="Role">
          <Select value={role} onChange={(event) => setRole(event.target.value)}>
            {ROLE_CHOICES.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
          </Select>
        </Field>
      </div>
    </Modal>
  );
};

const StaffList = () => {
  const toast = useToast();
  const ask = useDialog();
  const resource = useResource('/admin/staff');
  const [adding, setAdding] = useState(false);

  const changeRole = async (person) => {
    const answer = await ask({
      title: `Change ${person.email}'s role`,
      confirmLabel: 'Save',
      choiceLabel: 'Role',
      choices: [
        ...ROLE_CHOICES.filter((choice) => choice.value === person.role),
        ...ROLE_CHOICES.filter((choice) => choice.value !== person.role)
      ]
    });

    if (!answer || answer.choice === person.role) return;

    try {
      await adminFetch('/admin/staff', { method: 'POST', body: { email: person.email, role: answer.choice } });
      toast('Role changed.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const resetTwoStep = async (person) => {
    const answer = await ask({
      title: `Reset two-step verification for ${person.email}?`,
      message: 'Use this when they lost their phone. Their sessions end now, and they set up a new authenticator at their next sign-in. This is recorded in the audit trail.',
      confirmLabel: 'Reset',
      tone: 'danger',
      input: { label: 'Reason', required: true, minLength: 3 }
    });

    if (!answer) return;

    try {
      await adminFetch(`/admin/staff/${encodeURIComponent(person.email)}/mfa/reset`, { method: 'POST', body: { reason: answer.text } });
      toast('Two-step verification reset.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const remove = async (person) => {
    const ok = await ask({
      title: `Remove ${person.email} from staff?`,
      message: 'They lose access straight away. Their entries in the audit trail stay.',
      confirmLabel: 'Remove',
      tone: 'danger'
    });

    if (!ok) return;

    try {
      await adminFetch(`/admin/staff/${encodeURIComponent(person.email)}`, { method: 'DELETE' });
      toast('Removed from staff.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <Loaded resource={resource}>
      {(data) => (
        <>
          <div className="mb-4"><MyTwoStepCard /></div>
          <FilterRow>
            {data.can_manage
              ? <Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>Add a staff member</Button>
              : <PermissionNote>Only owners can add or remove staff</PermissionNote>}
          </FilterRow>
          <Card subtitle="Owners come from GIGEZEE_ADMIN_EMAILS on the server and can only be changed there.">
            <DataTable
              rows={data.items}
              rowKey="email"
              empty="No staff yet."
              columns={[
                {
                  key: 'person', header: 'Staff member', render: (row) => (
                    <div>
                      <p className="font-semibold">{row.name || row.email}</p>
                      {row.name && <p className="text-xs text-slate-500">{row.email}</p>}
                    </div>
                  )
                },
                { key: 'role', header: 'Role', render: (row) => (row.active ? <Badge tone="brand" icon={null}>{row.role_label}</Badge> : <Badge tone="neutral">Removed</Badge>) },
                { key: 'source', header: 'Set', render: (row) => <span className="text-xs">{row.source === 'environment' ? 'On the server' : `Here${row.added_by ? ` by ${row.added_by}` : ''}`}</span> },
                {
                  key: 'signin', header: 'Last sign-in', render: (row) => (row.last_sign_in_at ? (
                    <div>
                      <p>{timeAgo(row.last_sign_in_at)}</p>
                      <p className="text-xs text-slate-500">{providerLabel(row.sign_in_provider)}</p>
                    </div>
                  ) : <span className="text-xs text-slate-500">{row.has_account ? 'Not recorded' : 'Never signed in'}</span>)
                },
                {
                  key: 'verified', header: 'Email', render: (row) => (row.has_account
                    ? (row.email_verified ? <Badge tone="good">Verified</Badge> : <Badge tone="warning">Not verified</Badge>)
                    : '—')
                },
                { key: 'mfa', header: 'Two-step', render: (row) => (row.mfa_enabled ? <Badge tone="good">On</Badge> : <Badge tone="neutral">Off</Badge>) },
                { key: 'action', header: 'Last action', render: (row) => (row.last_action_at ? timeAgo(row.last_action_at) : '—') },
                {
                  key: 'manage', header: '', render: (row) => ((row.can_edit || (row.can_reset_mfa && row.mfa_enabled)) ? (
                    <div className="flex gap-1 justify-end">
                      {row.can_edit && <Button size="sm" icon={UserCog} onClick={() => changeRole(row)}>{row.active ? 'Role' : 'Restore'}</Button>}
                      {row.can_reset_mfa && row.mfa_enabled && <Button size="sm" variant="ghost" icon={KeyRound} onClick={() => resetTwoStep(row)}>Reset two-step</Button>}
                      {row.can_edit && row.active && <Button size="sm" variant="ghost" icon={Trash2} onClick={() => remove(row)}>Remove</Button>}
                    </div>
                  ) : null)
                }
              ]}
            />
          </Card>
          {adding && <AddStaff onClose={() => setAdding(false)} onSaved={resource.reload} />}
        </>
      )}
    </Loaded>
  );
};

const RoleMatrix = () => {
  const resource = useResource('/admin/permissions');

  return (
    <Loaded resource={resource}>
      {(data) => (
        <Card subtitle="What each role can do. Every action is also checked by the server, whatever the screen shows.">
          <div className="overflow-x-auto admin-scroll -mx-5 px-5">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="border-b border-slate-200">
                  <th scope="col" className="py-2 pr-4 text-left text-[11px] font-bold uppercase tracking-wide text-slate-500">Permission</th>
                  {data.roles.map((role) => (
                    <th key={role.role} scope="col" className="py-2 px-3 text-center text-[11px] font-bold uppercase tracking-wide text-slate-500" title={role.description}>
                      {role.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.permissions.map((permission) => (
                  <tr key={permission.key} className="border-b border-slate-100">
                    <th scope="row" className="py-2 pr-4 text-left font-normal">{permission.label}</th>
                    {data.roles.map((role) => (
                      <td key={role.role} className="py-2 px-3 text-center">
                        {role.permissions.includes(permission.key)
                          ? <Check size={16} className="inline text-[#0ca30c]" aria-label="Yes" />
                          : <Minus size={16} className="inline text-slate-300" aria-label="No" />}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-4 space-y-1 text-xs text-slate-600">
            {data.roles.map((role) => <li key={role.role}><span className="font-bold">{role.label}</span>{` — ${role.description}`}</li>)}
          </ul>
        </Card>
      )}
    </Loaded>
  );
};

const OPENABLE = { partner: 'partner', booking: 'booking', user: 'user', emergency: 'emergency' };

const AuditTrail = () => {
  const { can } = useStaff();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ staff: '', action: '', q: '' });
  const [open, setOpen] = useState(null);
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/audit', {
    staff: filters.staff, action: filters.action, q, page: filters.page, page_size: 50
  }, { enabled: can('audit') });
  const staff = useResource('/admin/staff', null, { enabled: can('audit') });

  if (!can('audit')) {
    return <Notice tone="neutral" title="Your role can't see the audit trail">Owners and admins can.</Notice>;
  }

  return (
    <>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Search what happened" className="w-64" />
        <Select value={filters.staff} onChange={(event) => setFilter('staff', event.target.value)} className="w-auto" aria-label="Staff member">
          <option value="">Every staff member</option>
          {(staff.data?.items || []).map((person) => <option key={person.email} value={person.email}>{person.email}</option>)}
        </Select>
        <Select value={filters.action} onChange={(event) => setFilter('action', event.target.value)} className="w-auto" aria-label="Action">
          <option value="">Every action</option>
          {(resource.data?.actions || []).map((action) => <option key={action} value={action}>{action}</option>)}
        </Select>
      </FilterRow>

      <Card subtitle="Every change staff made, and every time they opened documents, chats, raw tables or downloads.">
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={setOpen}
                empty="Nothing recorded yet."
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span className="whitespace-nowrap" title={dateTime(row.created_at)}>{timeAgo(row.created_at)}</span> },
                  {
                    key: 'who', header: 'Who', render: (row) => (
                      <div>
                        <p className="text-sm">{row.staff_email}</p>
                        {row.staff_role_label && <p className="text-xs text-slate-500">{row.staff_role_label}</p>}
                      </div>
                    )
                  },
                  { key: 'action', header: 'Action', render: (row) => <Mono>{row.action}</Mono> },
                  { key: 'summary', header: 'What happened', render: (row) => <span className="text-sm block max-w-[420px]">{row.summary || '—'}</span> },
                  {
                    key: 'target', header: 'About', render: (row) => (OPENABLE[row.target_type] && row.target_id ? (
                      <button type="button" className="text-[#1c5cab] font-semibold text-xs" onClick={(event) => { event.stopPropagation(); inspect(OPENABLE[row.target_type], row.target_id); }}>
                        {`Open ${row.target_type}`}
                      </button>
                    ) : <span className="text-xs text-slate-500">{row.target_type ? `${row.target_type}${row.target_id ? ` ${row.target_id}` : ''}` : '—'}</span>)
                  },
                  { key: 'ip', header: 'From', render: (row) => <span className="text-xs font-mono">{row.ip_address || '—'}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>

      <Modal open={Boolean(open)} onClose={() => setOpen(null)} title="Audit entry" width={620}>
        {open && (
          <>
            <KeyValue items={[
              ['When', dateTime(open.created_at)],
              ['Who', `${open.staff_email}${open.staff_role_label ? ` (${open.staff_role_label})` : ''}`],
              ['Action', <Mono>{open.action}</Mono>],
              ['From', open.ip_address || '—'],
              ['About', open.target_type ? `${open.target_type} ${open.target_id || ''}` : '—'],
              ['What happened', open.summary || '—']
            ]} />
            {open.details && <div className="mt-4"><JsonView value={open.details} /></div>}
          </>
        )}
      </Modal>
    </>
  );
};

export default function StaffAccess({ section }) {
  const [tab, setTab] = useState('staff');

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Who can open the admin portal, what each role may do, who is signed in now, and a record of everything staff changed or opened."
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: 'staff', label: 'Staff' },
          { value: 'roles', label: 'Roles & permissions' },
          { value: 'sessions', label: 'Sessions' },
          { value: 'audit', label: 'Audit trail' }
        ]}
      />
      {tab === 'staff' && <StaffList />}
      {tab === 'roles' && <RolePermissions />}
      {tab === 'sessions' && <SessionsPanel />}
      {tab === 'audit' && <AuditTrail />}
    </>
  );
}
