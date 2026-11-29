import React from 'react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Badge, Card, Chip, DataTable, FilterRow, Loaded, Notice, PageHeader, Pagination, PersonCell,
  SearchInput, StatTile, StatusBadge
} from '../ui';
import { complaintStatus, count, dateTime, timeAgo } from '../format';

const Due = ({ row }) => {
  if (row.status !== 'OPEN') return <span className="text-xs text-slate-500">—</span>;
  if (row.overdue) return <Badge tone="critical">{`Overdue ${Math.abs(row.hours_left).toFixed(0)} h`}</Badge>;
  return <Badge tone={row.hours_left < 6 ? 'warning' : 'neutral'}>{`${row.hours_left.toFixed(0)} h left`}</Badge>;
};

export default function Support({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const { can } = useStaff();
  const [filters, setFilter] = usePagedFilters({
    status: route.query.status || 'open',
    overdue: false,
    q: ''
  });
  const q = useDebounced(filters.q);

  const resource = useResource('/admin/complaints', {
    status: filters.status === 'all' ? '' : filters.status,
    overdue: filters.overdue || undefined,
    q, page: filters.page, page_size: 25
  });

  const counts = resource.data?.counts || { statuses: {} };
  const statuses = counts.statuses || {};
  const closed = ['RESOLVED', 'UPHELD', 'DISMISSED', 'ESCALATED'].reduce((sum, key) => sum + (statuses[key] || 0), 0);

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Customer problems with a job are GigEzee's support tickets. The partner replies first; if the customer isn't satisfied, or the partner doesn't reply in time, it comes to GigEzee to decide."
      />

      {!can('trust') && (
        <Notice tone="neutral" className="mb-4">Your role can read tickets but not decide them.</Notice>
      )}

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        <StatTile label="Open tickets" value={count(counts.open)} />
        <StatTile label="Waiting for GigEzee" value={count(statuses.NEEDS_REVIEW)} tone={statuses.NEEDS_REVIEW ? 'serious' : undefined} />
        <StatTile label="Partner reply overdue" value={count(counts.overdue)} tone={counts.overdue ? 'critical' : undefined} />
        <StatTile label="Closed" value={count(closed)} />
      </div>

      <FilterRow>
        <Chip active={filters.status === 'open' && !filters.overdue} count={counts.open} onClick={() => { setFilter('status', 'open'); setFilter('overdue', false); }}>Open</Chip>
        <Chip active={filters.status === 'NEEDS_REVIEW'} count={statuses.NEEDS_REVIEW} onClick={() => { setFilter('status', 'NEEDS_REVIEW'); setFilter('overdue', false); }}>Waiting for GigEzee</Chip>
        <Chip active={filters.status === 'OPEN' && !filters.overdue} count={statuses.OPEN} onClick={() => { setFilter('status', 'OPEN'); setFilter('overdue', false); }}>Waiting for the partner</Chip>
        <Chip active={filters.overdue} count={counts.overdue} onClick={() => { setFilter('status', 'all'); setFilter('overdue', true); }}>Overdue</Chip>
        <Chip active={filters.status === 'closed'} count={closed} onClick={() => { setFilter('status', 'closed'); setFilter('overdue', false); }}>Closed</Chip>
        <Chip active={filters.status === 'all' && !filters.overdue} onClick={() => { setFilter('status', 'all'); setFilter('overdue', false); }}>All</Chip>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Customer, partner or what they wrote" className="w-72" />
      </FilterRow>

      <Card subtitle="Open a ticket for the booking, both sides' messages, their chat and the decision buttons.">
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No tickets here."
                columns={[
                  {
                    key: 'ticket', header: 'Problem', render: (row) => (
                      <div className="max-w-[300px]">
                        <p className="font-semibold">{row.reason_label}</p>
                        <p className="text-xs text-slate-500 truncate">{row.description || 'No details given'}</p>
                      </div>
                    )
                  },
                  { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.customer?.phone || row.customer?.email} avatar={row.customer?.avatar} /> },
                  { key: 'partner', header: 'Partner', render: (row) => <span className="font-semibold">{row.partner?.name}</span> },
                  {
                    key: 'service', header: 'Job', render: (row) => (
                      <div className="min-w-[140px]">
                        <p className="text-sm">{row.service}</p>
                        <p className="text-xs text-slate-500 whitespace-nowrap">{dateTime(row.booking_time)}</p>
                      </div>
                    )
                  },
                  { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={complaintStatus} /> },
                  { key: 'due', header: 'Reply due', render: (row) => <Due row={row} /> },
                  {
                    key: 'reply', header: "Partner's reply", render: (row) => (
                      <span className="text-xs block max-w-[240px] truncate" title={row.partner_response || ''}>{row.partner_response || '—'}</span>
                    )
                  },
                  { key: 'raised', header: 'Raised', render: (row) => <span className="whitespace-nowrap">{timeAgo(row.created_at)}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
}
