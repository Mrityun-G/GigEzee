import React, { useState } from 'react';
import { Camera, CheckCircle2, Gavel, MessageSquarePlus, ShieldAlert, UserPlus } from 'lucide-react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useNavigate, useRoute, useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, Drawer, FilterRow, KeyValue, Loaded, PageHeader, Pagination, PermissionNote,
  SearchInput, Select, StatTile, StatusBadge, SubHeading, useDialog
} from '../ui';
import { useStaffAction } from '../marketplace';
import { ExportButtons } from './Payments';
import { count, dateTime, disputeStatus, lifecycleStatus, priorityTone, rupees, sentence, timeAgo } from '../format';

const Detail = ({ item, onClose, onChanged }) => {
  const resource = useResource(item ? `/admin/disputes/${item.kind}/${item.id}` : null);
  const { can } = useStaff();
  const ask = useDialog();
  const navigate = useNavigate();
  const inspect = useInspect();
  const reload = () => {
    resource.reload();
    onChanged();
  };
  const act = useStaffAction(reload);
  const path = item ? `/admin/disputes/${item.kind}/${item.id}` : '';

  const note = async () => {
    const answer = await ask({ title: 'Add a note', confirmLabel: 'Add', input: { label: 'Note', required: true, minLength: 2, multiline: true } });
    if (answer) act(path, { note: answer.text }, 'Note added.');
  };

  const priority = async () => {
    const answer = await ask({
      title: 'Set the priority', confirmLabel: 'Save', choiceLabel: 'Priority',
      choices: ['URGENT', 'HIGH', 'NORMAL', 'LOW'].map((value) => ({ value, label: priorityTone(value).label }))
    });
    if (answer) act(path, { priority: answer.choice }, 'Priority saved.');
  };

  const category = async (data) => {
    const answer = await ask({
      title: 'Change the category', confirmLabel: 'Save', choiceLabel: 'Category',
      choices: (data.categories || []).map((row) => ({ value: row.value, label: row.label }))
    });
    if (answer) act(path, { category: answer.choice }, 'Category saved.');
  };

  const decideCustomer = async (decision) => {
    const answer = await ask({
      title: decision === 'UPHOLD' ? 'Uphold the complaint?' : 'Dismiss the complaint?',
      message: decision === 'UPHOLD' ? 'The partner gets a warning or strike. Raise a refund separately if one is due.' : 'The complaint closes with no penalty.',
      confirmLabel: decision === 'UPHOLD' ? 'Uphold' : 'Dismiss',
      tone: decision === 'UPHOLD' ? 'danger' : 'primary',
      ...(decision === 'UPHOLD' ? {
        choiceLabel: 'Penalty',
        choices: [{ value: '', label: 'Usual rule (first one is a warning)' }, { value: 'WARNING', label: 'Warning' }, { value: 'STRIKE', label: 'Strike' }]
      } : {}),
      input: { label: 'Resolution (recorded and shown to the customer)', required: true, minLength: 5, multiline: true }
    });

    if (answer) {
      const done = await act(`/admin/complaints/${item.id}/decide`, { decision, severity: answer.choice || null, note: answer.text },
        decision === 'UPHOLD' ? 'Complaint upheld.' : 'Complaint dismissed.');
      if (done) act(path, { resolution_notes: answer.text }, 'Resolution recorded.');
    }
  };

  const setPartnerStatus = async (status) => {
    const closing = status === 'RESOLVED' || status === 'DISMISSED';
    const answer = await ask({
      title: { INVESTIGATING: 'Start investigating?', RESOLVED: 'Resolve the report?', DISMISSED: 'Dismiss the report?' }[status],
      message: status === 'INVESTIGATING' ? 'The booking is marked disputed while you investigate.' : 'The partner is told the outcome.',
      confirmLabel: 'Save',
      input: closing ? { label: 'Resolution (the partner sees it)', required: true, minLength: 5, multiline: true } : undefined
    });
    if (answer) act(path, { status, ...(closing ? { resolution_notes: answer.text } : {}) }, 'Status saved.');
  };

  return (
    <Drawer open={Boolean(item)} onClose={onClose} title={item ? `${item.raised_by} complaint` : ''}>
      <Loaded resource={resource}>
        {(data) => (
          <>
            <div className="flex flex-wrap items-center gap-2 mb-2">
              <StatusBadge value={data.status} table={disputeStatus} />
              <StatusBadge value={data.priority} table={priorityTone} />
              <Badge tone="neutral" icon={null}>{data.category_label || sentence(data.category)}</Badge>
              {data.booking.lifecycle_status && <StatusBadge value={data.booking.lifecycle_status} table={lifecycleStatus} />}
            </div>
            <h2 className="text-lg font-extrabold text-[#0b1c30]">{data.service}</h2>
            <p className="text-sm text-slate-600 mt-1 whitespace-pre-wrap">{data.description || 'No description.'}</p>

            <div className="flex flex-wrap gap-2 mt-4">
              <Button size="sm" onClick={() => inspect('booking', data.booking_id)}>Open booking</Button>
              <Button size="sm" icon={Camera} onClick={() => { onClose(); navigate('evidence', { open: data.booking_id }); }}>
                {`Evidence (${Object.values(data.evidence).reduce((sum, value) => sum + value, 0)})`}
              </Button>
              {can('trust') && (
                <>
                  <Button size="sm" icon={UserPlus} onClick={() => act(path, { assigned_to: 'me' }, 'Assigned to you.')}>Assign to me</Button>
                  <Button size="sm" icon={MessageSquarePlus} onClick={note}>Note</Button>
                  <Button size="sm" onClick={priority}>Priority</Button>
                  <Button size="sm" onClick={() => category(item)}>Category</Button>
                </>
              )}
            </div>

            <Card title="The case" className="mt-4">
              <KeyValue items={[
                ['Customer', data.customer ? <button type="button" className="text-[#1c5cab] font-semibold hover:underline" onClick={() => inspect('user', data.customer.id)}>{data.customer.name}</button> : '—'],
                ['Partner', <button type="button" className="text-[#1c5cab] font-semibold hover:underline" onClick={() => inspect('partner', data.partner.id)}>{data.partner.name}</button>],
                ['Raised', dateTime(data.created_at)],
                ['Assigned to', data.assigned_to || 'Nobody yet'],
                ['Bill', rupees(data.booking.total_amount)],
                ['Payment', sentence(data.booking.payment_status)],
                data.kind === 'CUSTOMER' && ["Partner's reply", data.partner_response || 'No reply yet'],
                data.kind === 'CUSTOMER' && ['Reply due', dateTime(data.respond_by)],
                ['Resolution', data.resolution_notes || '—']
              ]} />
            </Card>

            {can('trust') && data.open && (
              <div className="flex flex-wrap gap-2 mt-4">
                {data.kind === 'CUSTOMER' ? (
                  <>
                    <Button variant="danger" icon={ShieldAlert} onClick={() => decideCustomer('UPHOLD')}>Uphold</Button>
                    <Button icon={Gavel} onClick={() => decideCustomer('DISMISS')}>Dismiss</Button>
                  </>
                ) : (
                  <>
                    {data.status === 'OPEN' && <Button icon={ShieldAlert} onClick={() => setPartnerStatus('INVESTIGATING')}>Investigate</Button>}
                    <Button variant="good" icon={CheckCircle2} onClick={() => setPartnerStatus('RESOLVED')}>Resolve</Button>
                    <Button onClick={() => setPartnerStatus('DISMISSED')}>Dismiss</Button>
                  </>
                )}
              </div>
            )}
            {!can('trust') && <div className="mt-3"><PermissionNote>Your role can read disputes but not act on them.</PermissionNote></div>}

            <SubHeading>Dispute history</SubHeading>
            <ol className="relative border-l border-slate-200 ml-2 space-y-3">
              {data.history.map((row, index) => (
                <li key={index} className="ml-4">
                  <span className="absolute -left-[5px] mt-1.5 w-2.5 h-2.5 rounded-full bg-[#1b2a5e] ring-2 ring-white" aria-hidden="true" />
                  <p className="text-sm font-semibold text-[#0b1c30]">{`${sentence(row.action)}${row.to ? ` · ${disputeStatus(row.to).label}` : ''}`}</p>
                  {row.note && <p className="text-xs text-slate-600 whitespace-pre-wrap">{row.note}</p>}
                  <p className="text-[11px] text-slate-500">{`${dateTime(row.at)} · ${String(row.actor).toLowerCase()}`}</p>
                </li>
              ))}
            </ol>
          </>
        )}
      </Loaded>
    </Drawer>
  );
};

export default function Disputes({ section }) {
  const route = useRoute();
  const [open, setOpen] = useState(null);
  const [filters, setFilter] = usePagedFilters({
    kind: route.query.kind || '', state: 'open', category: '', priority: '', assigned: '', q: ''
  });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/disputes', {
    kind: filters.kind, state: filters.state, category: filters.category, priority: filters.priority,
    assigned: filters.assigned, q, page: filters.page, page_size: 25
  });
  const counts = resource.data?.counts || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Complaints from customers and partners in one queue, most urgent first. Open one to see its booking, evidence and full history; every step is recorded."
        actions={<ExportButtons kind="disputes" />}
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        <StatTile label="Customer complaints open" value={count(counts.customer_open)} onClick={() => setFilter('kind', 'CUSTOMER')} />
        <StatTile label="Waiting for a GigEzee decision" value={count(counts.customer_needs_review)}
          tone={counts.customer_needs_review ? 'critical' : undefined} />
        <StatTile label="Partner reports open" value={count(counts.partner_open)} onClick={() => setFilter('kind', 'PARTNER')} />
        <StatTile label="Assigned to me" value={count(counts.assigned_to_me)} onClick={() => setFilter('assigned', 'me')} />
      </div>

      <FilterRow>
        <Chip active={filters.state === 'open'} onClick={() => setFilter('state', 'open')}>Open</Chip>
        <Chip active={filters.state === 'closed'} onClick={() => setFilter('state', 'closed')}>Closed</Chip>
        <Chip active={!filters.state} onClick={() => setFilter('state', '')}>All</Chip>
        <span className="w-px h-5 bg-slate-200" />
        <Chip active={!filters.kind} onClick={() => setFilter('kind', '')}>Both sides</Chip>
        <Chip active={filters.kind === 'CUSTOMER'} onClick={() => setFilter('kind', 'CUSTOMER')}>From customers</Chip>
        <Chip active={filters.kind === 'PARTNER'} onClick={() => setFilter('kind', 'PARTNER')}>From partners</Chip>
        <Chip active={filters.assigned === 'me'} onClick={() => setFilter('assigned', filters.assigned === 'me' ? '' : 'me')}>Mine</Chip>
        <Chip active={filters.assigned === 'none'} onClick={() => setFilter('assigned', filters.assigned === 'none' ? '' : 'none')}>Unassigned</Chip>
      </FilterRow>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Customer, partner, phone, words in the complaint" className="w-80" />
        <Select value={filters.category} onChange={(event) => setFilter('category', event.target.value)} className="w-auto" aria-label="Category">
          <option value="">Any category</option>
          {(resource.data?.categories || []).map((row) => <option key={row.value} value={row.value}>{row.label}</option>)}
        </Select>
        <Select value={filters.priority} onChange={(event) => setFilter('priority', event.target.value)} className="w-auto" aria-label="Priority">
          <option value="">Any priority</option>
          {['URGENT', 'HIGH', 'NORMAL', 'LOW'].map((value) => <option key={value} value={value}>{priorityTone(value).label}</option>)}
        </Select>
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                rowKey={(row) => `${row.kind}-${row.id}`}
                onRowClick={(row) => setOpen({ ...row, categories: data.categories })}
                empty="No complaints match."
                columns={[
                  { key: 'raised', header: 'From', render: (row) => <Badge tone={row.kind === 'CUSTOMER' ? 'info' : 'brand'} icon={null}>{row.raised_by}</Badge> },
                  { key: 'what', header: 'Complaint', render: (row) => <div className="max-w-[320px]"><p className="font-semibold">{row.category_label || sentence(row.category)}</p><p className="text-xs text-slate-600 truncate">{row.description || '—'}</p></div> },
                  { key: 'booking', header: 'Job', render: (row) => <div><p>{row.service}</p><p className="text-xs text-slate-500">{`${row.customer?.name} · ${row.partner?.name}`}</p></div> },
                  { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={disputeStatus} /> },
                  { key: 'priority', header: 'Priority', render: (row) => <StatusBadge value={row.priority} table={priorityTone} /> },
                  { key: 'assigned', header: 'Assigned', render: (row) => <span className="text-xs">{row.assigned_to || '—'}</span> },
                  { key: 'when', header: 'Raised', render: (row) => <span className="text-xs whitespace-nowrap">{timeAgo(row.created_at)}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>

      <Detail item={open} onClose={() => setOpen(null)} onChanged={resource.reload} />
    </>
  );
}
