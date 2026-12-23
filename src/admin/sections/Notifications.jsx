import React, { useEffect, useState } from 'react';
import { Phone, Send } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useStaff } from '../context';
import { BarList, ChartCard, LineChart } from '../charts';
import {
  Badge, Button, Card, Chip, DataTable, Field, FilterRow, Input, Loaded, Notice, PageHeader, Pagination,
  PermissionNote, PersonCell, SearchInput, Select, StatTile, Textarea, useToast
} from '../ui';
import { count, dayLabel, percent, timeAgo } from '../format';
import { DeliveriesPanel } from './portalPanels';

const SendForm = ({ onSent }) => {
  const toast = useToast();
  const [audience, setAudience] = useState('user');
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [search, setSearch] = useState('');
  const [person, setPerson] = useState(null);
  const [options, setOptions] = useState([]);
  const [sending, setSending] = useState(false);
  const q = useDebounced(search.trim(), 300);

  useEffect(() => {
    if (audience !== 'user' || q.length < 2) {
      setOptions([]);
      return undefined;
    }

    const controller = new AbortController();
    adminFetch('/admin/users', { params: { q, page_size: 6 }, signal: controller.signal })
      .then((data) => setOptions(data.items))
      .catch(() => {});

    return () => controller.abort();
  }, [q, audience]);

  const send = async () => {
    setSending(true);

    try {
      const result = await adminFetch('/admin/notifications', {
        method: 'POST',
        body: { audience, user_id: audience === 'user' ? person?.id : undefined, title: title.trim(), description: text.trim() || undefined }
      });
      toast(`Sent to ${count(result.sent)} ${result.sent === 1 ? 'person' : 'people'}.`, 'good');
      setTitle('');
      setText('');
      onSent();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setSending(false);
    }
  };

  const ready = title.trim().length >= 3 && (audience !== 'user' || person);

  return (
    <Card title="Send a notification" subtitle="It appears in the bell list in their app. People who turned notifications off are skipped.">
      <div className="space-y-3">
        <Field label="Send to">
          <Select value={audience} onChange={(event) => setAudience(event.target.value)}>
            <option value="user">One person</option>
            <option value="members">Every customer</option>
            <option value="partners">Every partner</option>
            <option value="everyone">Everyone</option>
          </Select>
        </Field>

        {audience === 'user' && (
          <div>
            {person ? (
              <div className="flex items-center gap-2 rounded-[12px] border border-slate-200 px-3 py-2">
                <PersonCell name={person.name} sub={person.email} avatar={person.avatar} />
                <div className="flex-1" />
                <Button size="sm" variant="ghost" onClick={() => setPerson(null)}>Change</Button>
              </div>
            ) : (
              <>
                <SearchInput value={search} onChange={setSearch} placeholder="Find them by name, email or phone" />
                {options.length > 0 && (
                  <ul className="mt-1 rounded-[12px] border border-slate-200 divide-y divide-slate-100">
                    {options.map((option) => (
                      <li key={option.id}>
                        <button type="button" className="w-full text-left px-3 py-2 hover:bg-slate-50" onClick={() => { setPerson(option); setSearch(''); }}>
                          <PersonCell name={option.name} sub={option.email} avatar={option.avatar} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>
        )}

        <Field label="Title">
          <Input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Festival week: book early" />
        </Field>
        <Field label="Text (optional)">
          <Textarea value={text} maxLength={500} onChange={(event) => setText(event.target.value)} />
        </Field>
        {audience !== 'user' && (
          <Notice tone="warning">This goes to everyone in the group straight away and is recorded in the audit trail.</Notice>
        )}
        <Button variant="primary" icon={Send} disabled={!ready} loading={sending} onClick={send}>Send</Button>
      </div>
    </Card>
  );
};

// Everyone needs a mobile number; accounts made before that rule, or with
// Google, may not have one
const PhoneReminder = ({ canSend, onSent }) => {
  const toast = useToast();
  const resource = useResource('/admin/notifications/missing-phone');
  const [sending, setSending] = useState(false);

  const send = async () => {
    setSending(true);

    try {
      const result = await adminFetch('/admin/notifications/missing-phone', { method: 'POST' });
      toast(
        `Asked ${count(result.sent)} ${result.sent === 1 ? 'person' : 'people'} to add their phone number${result.emailing ? ', in the app and by email' : ''}.`,
        'good'
      );
      onSent();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setSending(false);
    }
  };

  return (
    <Card title="Missing phone numbers" subtitle="Customers and partners must have a mobile number. The app asks for it when they open it.">
      <Loaded resource={resource}>
        {(data) => {
          const total = data.customers + data.partners;
          const reachable = total - data.notifications_off;

          if (!total) return <Badge tone="good">Everyone has a phone number</Badge>;

          return (
            <div className="space-y-3">
              <p className="text-sm">
                {`${count(data.customers)} ${data.customers === 1 ? 'customer' : 'customers'} and ${count(data.partners)} ${data.partners === 1 ? 'partner' : 'partners'} have no valid phone number. `}
                <a className="font-semibold underline" href="#/users?missing_phone=true">See who</a>
              </p>
              <p className="text-xs text-slate-500">
                {data.email_on
                  ? 'The reminder goes to the bell list in their app and to their email.'
                  : 'The reminder goes to the bell list in their app. Email is not set up, so it is not emailed.'}
                {data.notifications_off > 0 && ` ${count(data.notifications_off)} turned notifications off and will be skipped.`}
              </p>
              {canSend
                ? <Button variant="primary" icon={Phone} disabled={!reachable} loading={sending} onClick={send}>Ask them to add it</Button>
                : <PermissionNote>Your role can&apos;t send notifications</PermissionNote>}
            </div>
          );
        }}
      </Loaded>
    </Card>
  );
};

export default function Notifications({ section }) {
  const { can } = useStaff();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ target: '', unread: '', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/notifications', {
    target: filters.target, unread: filters.unread, q, page: filters.page, page_size: 25
  });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every notification sent to a bell list in the apps, whether it was read, every SMS and email delivery, and sending new ones."
      />

      <Notice tone="info" className="mb-4" title="In-app, SMS and email">
        In-app notifications show in each user&apos;s bell list. Arrival and completion codes, payments, refunds, payouts and complaint updates also go by SMS and email when a provider is set (Platform Settings). There is no push service (Firebase Cloud Messaging) yet, so nothing appears on a phone while the app is closed.
      </Notice>

      <div className="mb-4"><PhoneReminder canSend={can('notify')} onSent={resource.reload} /></div>

      <div className="mb-4"><DeliveriesPanel /></div>

      <Loaded resource={resource}>
        {(data) => {
          const summary = data.summary;

          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <StatTile label="Notifications" value={count(summary.total)} />
                <StatTile label="Unread" value={count(summary.unread)} />
                <StatTile label="Read" value={percent(summary.read_rate)} sub="of all sent" />
                <StatTile label="Customers / partners" value={`${count(summary.member)} / ${count(summary.partner)}`} />
              </div>

              <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
                <ChartCard
                  title="Sent and read, per day"
                  subtitle="Last 14 days"
                  table={{
                    columns: [
                      { key: 'date', header: 'Day', render: (row) => dayLabel(row.date) },
                      { key: 'sent', header: 'Sent', align: 'right' },
                      { key: 'read', header: 'Read since', align: 'right' }
                    ],
                    rows: summary.per_day
                  }}
                >
                  <LineChart
                    data={summary.per_day}
                    series={[{ key: 'sent', label: 'Sent' }, { key: 'read', label: 'Read since' }]}
                    integers
                    valueFormat={count}
                  />
                </ChartCard>

                {can('notify') ? <SendForm onSent={resource.reload} /> : (
                  <Card title="Send a notification"><PermissionNote>Your role can&apos;t send notifications</PermissionNote></Card>
                )}
              </div>

              <ChartCard
                title="Most sent"
                subtitle="By title, with how many were read"
                table={{
                  columns: [
                    { key: 'title', header: 'Title' },
                    { key: 'sent', header: 'Sent', align: 'right' },
                    { key: 'read', header: 'Read', align: 'right' }
                  ],
                  rows: summary.top_titles
                }}
              >
                <BarList
                  items={summary.top_titles.map((row) => ({ key: row.title, label: row.title, value: row.sent, read: row.read }))}
                  valueFormat={count}
                  detail={(item) => `${item.label}: ${count(item.value)} sent, ${count(item.read)} read`}
                />
              </ChartCard>

              <div>
                <FilterRow>
                  <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Title, text or person" className="w-64" />
                  <Chip active={!filters.target} onClick={() => setFilter('target', '')}>Both apps</Chip>
                  <Chip active={filters.target === 'member'} onClick={() => setFilter('target', 'member')}>Customer app</Chip>
                  <Chip active={filters.target === 'partner'} onClick={() => setFilter('target', 'partner')}>Partner app</Chip>
                  <Select value={filters.unread} onChange={(event) => setFilter('unread', event.target.value)} className="w-auto" aria-label="Read">
                    <option value="">Read or not</option>
                    <option value="true">Unread</option>
                    <option value="false">Read</option>
                  </Select>
                </FilterRow>
                <Card title="Delivery and read history">
                  <DataTable
                    rows={data.items}
                    onRowClick={(row) => inspect('user', row.user.id)}
                    empty="No notifications match these filters."
                    columns={[
                      { key: 'when', header: 'Sent', render: (row) => timeAgo(row.created_at) },
                      { key: 'person', header: 'To', render: (row) => <PersonCell name={row.user?.name} sub={row.user?.email} avatar={row.user?.avatar} /> },
                      { key: 'app', header: 'App', render: (row) => (row.target === 'partner' ? 'Partner app' : 'Customer app') },
                      {
                        key: 'title', header: 'Notification', render: (row) => (
                          <div className="max-w-[320px]">
                            <p className="font-semibold truncate">{row.title}</p>
                            {row.description && <p className="text-xs text-slate-500 truncate">{row.description}</p>}
                          </div>
                        )
                      },
                      { key: 'read', header: 'Read', render: (row) => (row.unread ? <Badge tone="warning">Unread</Badge> : <Badge tone="good">Read</Badge>) }
                    ]}
                  />
                  <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
                </Card>
              </div>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
