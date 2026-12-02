import React, { useEffect, useState } from 'react';
import { Check, LogOut, Minus, RotateCcw, Save } from 'lucide-react';
import { adminFetch } from '../api';
import { usePagedFilters, useResource } from '../hooks';
import { useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, Field, FilterRow, Input, Loaded, Notice, Pagination, PermissionNote,
  StatusBadge, useDialog, useToast
} from '../ui';
import { dateTime, deviceName, sentence, timeAgo } from '../format';

// ---------------------------------------------------------------------------
// Live admin sessions (Super Admin)
// ---------------------------------------------------------------------------

export const SessionsPanel = () => {
  const { can } = useStaff();
  const toast = useToast();
  const ask = useDialog();
  const [liveOnly, setLiveOnly] = useState(true);
  const [filters, setFilter] = usePagedFilters({});
  const resource = useResource(can('staff') ? '/admin/sessions' : null, { live_only: liveOnly, page: filters.page, page_size: 25 });

  if (!can('staff')) {
    return <PermissionNote>Only a Super Admin can see and end staff sessions.</PermissionNote>;
  }

  const revoke = async (row) => {
    const answer = await ask({
      title: `End this session of ${row.staff_email}?`,
      message: 'They are signed out of the portal on their next click. Use it for a lost laptop or a departing colleague.',
      confirmLabel: 'End session',
      tone: 'danger',
      input: { label: 'Reason', required: true, minLength: 3 }
    });

    if (!answer) return;

    try {
      await adminFetch(`/admin/sessions/${row.id}/revoke`, { method: 'POST', body: { reason: answer.text } });
      toast('Session ended.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <Card title="Admin sessions" subtitle="Each sign-in to the portal. A session ends at sign-out, after the idle limit, after 12 hours, or when ended here.">
      <FilterRow>
        <Chip active={liveOnly} onClick={() => setLiveOnly(true)}>Signed in now</Chip>
        <Chip active={!liveOnly} onClick={() => setLiveOnly(false)}>History</Chip>
      </FilterRow>
      <Loaded resource={resource}>
        {(data) => (
          <>
            <DataTable
              dense
              rows={data.items}
              empty={liveOnly ? 'Nobody is signed in.' : 'No sessions yet.'}
              columns={[
                { key: 'who', header: 'Staff', render: (row) => <div><p className="text-sm font-semibold">{row.staff_email}</p>{row.current && <Badge tone="brand" icon={null}>This session</Badge>}</div> },
                { key: 'device', header: 'Device', render: (row) => <span className="text-xs" title={row.user_agent || ''}>{deviceName(row.user_agent)}</span> },
                { key: 'ip', header: 'From', render: (row) => <span className="font-mono text-[11px]">{row.ip_address || '—'}</span> },
                { key: 'started', header: 'Started', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                { key: 'seen', header: 'Last active', render: (row) => <span className="text-xs">{timeAgo(row.last_seen_at)}</span> },
                {
                  key: 'state', header: 'State', render: (row) => (row.live
                    ? <Badge tone="good">Signed in</Badge>
                    : <span className="text-xs text-slate-500">{row.revoke_reason || 'Expired'}</span>)
                },
                { key: 'actions', header: '', render: (row) => (row.live && !row.current ? <Button size="sm" variant="ghost" icon={LogOut} onClick={() => revoke(row)}>End</Button> : null) }
              ]}
            />
            <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
          </>
        )}
      </Loaded>
    </Card>
  );
};

// ---------------------------------------------------------------------------
// Role matrix a Super Admin can adjust
// ---------------------------------------------------------------------------

export const RolePermissions = () => {
  const resource = useResource('/admin/permissions');
  const toast = useToast();
  const ask = useDialog();
  const [editing, setEditing] = useState(null);
  const [chosen, setChosen] = useState(new Set());

  const start = (role) => {
    setEditing(role.role);
    setChosen(new Set(role.permissions));
  };

  const toggle = (key) => setChosen((previous) => {
    const next = new Set(previous);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    return next;
  });

  const save = async (permissions) => {
    try {
      await adminFetch(`/admin/permissions/${editing}`, { method: 'PUT', body: { permissions } });
      toast(permissions ? 'Role updated. It applies on the next request.' : 'Role reset to its built-in permissions.', 'good');
      setEditing(null);
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <Loaded resource={resource}>
      {(data) => (
        <Card
          subtitle="What each role can do. The server checks every request against this, whatever the screen shows. Super Admin always has everything; only Super Admin can manage staff."
        >
          {editing && (
            <Notice tone="warning" className="mb-3" title={`Editing ${data.roles.find((role) => role.role === editing)?.label}`}>
              <div className="flex flex-wrap gap-2 mt-2">
                <Button size="sm" variant="primary" icon={Save} onClick={async () => {
                  const ok = await ask({ title: 'Save these permissions?', message: 'Everyone with this role gets exactly these rights straight away. The change is in the audit trail.', confirmLabel: 'Save' });
                  if (ok) save([...chosen]);
                }}>Save</Button>
                <Button size="sm" icon={RotateCcw} onClick={() => save(null)}>Reset to built-in</Button>
                <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
              </div>
            </Notice>
          )}
          <div className="overflow-x-auto admin-scroll -mx-5 px-5">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="border-b border-slate-200">
                  <th scope="col" className="py-2 pr-4 text-left text-[11px] font-bold uppercase tracking-wide text-slate-500">Permission</th>
                  {data.roles.map((role) => (
                    <th key={role.role} scope="col" className="py-2 px-3 text-center text-[11px] font-bold uppercase tracking-wide text-slate-500" title={role.description}>
                      <span className="block">{role.label}</span>
                      {role.customised && <Badge tone="brand" icon={null}>Customised</Badge>}
                      {data.can_edit && role.editable && !editing && (
                        <button type="button" className="block mx-auto mt-1 text-[11px] font-semibold text-[#1c5cab] normal-case hover:underline" onClick={() => start(role)}>Edit</button>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.permissions.map((permission) => (
                  <tr key={permission.key} className="border-b border-slate-100">
                    <th scope="row" className="py-2 pr-4 text-left font-normal">{permission.label}</th>
                    {data.roles.map((role) => {
                      const isEditing = editing === role.role;
                      const locked = data.owner_only.includes(permission.key) || data.always.includes(permission.key);
                      const has = isEditing ? chosen.has(permission.key) || data.always.includes(permission.key) : role.permissions.includes(permission.key);

                      return (
                        <td key={role.role} className="py-2 px-3 text-center">
                          {isEditing && !locked ? (
                            <input type="checkbox" checked={has} onChange={() => toggle(permission.key)} aria-label={`${role.label}: ${permission.label}`} />
                          ) : has
                            ? <Check size={16} className="inline text-[#0ca30c]" aria-label="Yes" />
                            : <Minus size={16} className="inline text-slate-300" aria-label="No" />}
                        </td>
                      );
                    })}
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

// ---------------------------------------------------------------------------
// Platform settings: codes, evidence, refunds, payouts, sessions, messages
// ---------------------------------------------------------------------------

export const PlatformSettings = () => {
  const resource = useResource('/admin/platform-settings');
  const toast = useToast();
  const ask = useDialog();
  const [values, setValues] = useState({});
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!resource.data) return;
    const next = {};
    resource.data.groups.forEach((group) => group.settings.forEach((item) => { next[item.key] = item.value; }));
    setValues(next);
  }, [resource.data]);

  const changed = resource.data
    ? resource.data.groups.flatMap((group) => group.settings).filter((item) => Number(values[item.key]) !== Number(item.value))
    : [];

  const save = async () => {
    const ok = await ask({
      title: `Save ${changed.length} change${changed.length === 1 ? '' : 's'}?`,
      message: changed.map((item) => `${item.label}: ${item.boolean ? (item.value ? 'on' : 'off') : item.value} → ${item.boolean ? (Number(values[item.key]) ? 'on' : 'off') : values[item.key]}`).join('\n'),
      confirmLabel: 'Save'
    });

    if (!ok) return;

    setSaving(true);

    try {
      await adminFetch('/admin/platform-settings', {
        method: 'PUT',
        body: { values: Object.fromEntries(changed.map((item) => [item.key, Number(values[item.key])])) }
      });
      toast('Saved. Every change is in the audit trail.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Loaded resource={resource}>
      {(data) => (
        <>
          <div className="flex flex-wrap items-center gap-2 mb-4">
            <Badge tone={data.integrations.sms ? 'good' : 'neutral'}>{data.integrations.sms ? 'SMS provider connected' : 'No SMS provider set'}</Badge>
            <Badge tone={data.integrations.email ? 'good' : 'neutral'}>{data.integrations.email ? 'Email (SMTP) connected' : 'No email server set'}</Badge>
            <div className="flex-1" />
            <Button variant="primary" icon={Save} loading={saving} disabled={!changed.length} onClick={save}>
              {changed.length ? `Save ${changed.length} change${changed.length === 1 ? '' : 's'}` : 'No changes'}
            </Button>
          </div>
          <div className="grid xl:grid-cols-2 gap-4">
            {data.groups.map((group) => (
              <Card key={group.title} title={group.title}>
                <div className="space-y-4">
                  {group.settings.map((item) => (
                    <div key={item.key}>
                      {item.boolean ? (
                        <label className="flex items-start gap-3">
                          <input
                            type="checkbox"
                            className="mt-1"
                            disabled={!item.editable}
                            checked={Boolean(Number(values[item.key]))}
                            onChange={(event) => setValues((previous) => ({ ...previous, [item.key]: event.target.checked ? 1 : 0 }))}
                          />
                          <span>
                            <span className="block text-sm font-semibold text-[#0b1c30]">{item.label}</span>
                            <span className="block text-xs text-slate-500">{item.hint}</span>
                          </span>
                        </label>
                      ) : (
                        <Field label={item.label} hint={`${item.hint} Between ${item.min} and ${item.max}; default ${item.default}.`}>
                          <Input
                            type="number"
                            min={item.min}
                            max={item.max}
                            step={item.step}
                            disabled={!item.editable}
                            value={values[item.key] ?? ''}
                            onChange={(event) => setValues((previous) => ({ ...previous, [item.key]: event.target.value }))}
                            className="w-40"
                          />
                        </Field>
                      )}
                      {!item.editable && <PermissionNote>Your role can&apos;t change this</PermissionNote>}
                    </div>
                  ))}
                </div>
              </Card>
            ))}
          </div>
        </>
      )}
    </Loaded>
  );
};

// ---------------------------------------------------------------------------
// SMS and email deliveries
// ---------------------------------------------------------------------------

const DELIVERY_TONE = (value) => ({
  SENT: { label: 'Sent', tone: 'good' },
  FAILED: { label: 'Failed', tone: 'critical' },
  SKIPPED: { label: 'Skipped', tone: 'neutral' }
}[value] || { label: sentence(value), tone: 'neutral' });

export const DeliveriesPanel = () => {
  const [filters, setFilter] = usePagedFilters({ channel: '', status: '', template: '' });
  const resource = useResource('/admin/notification-deliveries', {
    channel: filters.channel, status: filters.status, template: filters.template, page: filters.page, page_size: 25
  });

  return (
    <Card
      title="SMS and email deliveries"
      subtitle="Every message GigEzee tried to send. Numbers and addresses are masked, and the text of a code message is never kept."
    >
      <FilterRow>
        <Chip active={!filters.channel} onClick={() => setFilter('channel', '')}>Both</Chip>
        <Chip active={filters.channel === 'SMS'} onClick={() => setFilter('channel', 'SMS')}>SMS</Chip>
        <Chip active={filters.channel === 'EMAIL'} onClick={() => setFilter('channel', 'EMAIL')}>Email</Chip>
        <span className="w-px h-5 bg-slate-200" />
        {['SENT', 'FAILED', 'SKIPPED'].map((status) => (
          <Chip key={status} active={filters.status === status} onClick={() => setFilter('status', filters.status === status ? '' : status)}>
            {DELIVERY_TONE(status).label}
          </Chip>
        ))}
      </FilterRow>
      <Loaded resource={resource}>
        {(data) => (
          <>
            {!data.sms_configured && (
              <Notice tone="info" className="mb-3">
                No SMS provider is set, so codes are shown in the customer&apos;s app instead. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_SMS_FROM on the server to send them by SMS.
              </Notice>
            )}
            <DataTable
              dense
              rows={data.items}
              empty="Nothing sent yet."
              columns={[
                { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                { key: 'channel', header: 'Channel', render: (row) => row.channel },
                { key: 'template', header: 'Message', render: (row) => sentence(row.template) },
                { key: 'to', header: 'To', render: (row) => <div><p className="text-sm">{row.user?.name || '—'}</p><p className="font-mono text-[11px] text-slate-500">{row.destination || '—'}</p></div> },
                { key: 'status', header: 'Result', render: (row) => <StatusBadge value={row.status} table={DELIVERY_TONE} /> },
                { key: 'error', header: 'Detail', render: (row) => <span className="text-xs text-slate-600">{row.error || row.provider_ref || '—'}</span> }
              ]}
            />
            <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
          </>
        )}
      </Loaded>
    </Card>
  );
};
