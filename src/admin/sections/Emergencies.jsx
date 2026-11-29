import React from 'react';
import { RefreshCw } from 'lucide-react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, FilterRow, Loaded, PageHeader, Pagination, PersonCell,
  SearchInput, StatTile, StatusBadge
} from '../ui';
import { count, dateTime, emergencyStatus, sentence } from '../format';

const STATUSES = ['PENDING', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'CANCELLED'];

export default function Emergencies({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ status: route.query.status || 'OPEN', q: '' });
  const q = useDebounced(filters.q);

  // Emergencies can't wait for someone to press refresh
  const resource = useResource('/admin/emergencies', {
    status: filters.status === 'ALL' ? '' : filters.status, q, page: filters.page, page_size: 25
  }, { poll: 30000 });

  const statuses = resource.data?.counts?.statuses || {};
  const open = (statuses.PENDING || 0) + (statuses.ASSIGNED || 0) + (statuses.IN_PROGRESS || 0);

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Urgent requests from customers. Open one to see the nearest partners who offer that service, assign one, and close it when it's sorted. Updates every 30 seconds."
        actions={<Button icon={RefreshCw} loading={resource.refreshing} onClick={resource.reload}>Refresh</Button>}
      />

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        <StatTile label="Open now" value={count(open)} tone={open ? 'critical' : undefined} />
        <StatTile label="Nobody assigned yet" value={count(statuses.PENDING)} tone={statuses.PENDING ? 'critical' : undefined} />
        <StatTile label="Partner on the way" value={count((statuses.ASSIGNED || 0) + (statuses.IN_PROGRESS || 0))} />
        <StatTile label="Resolved" value={count(statuses.RESOLVED)} />
      </div>

      <FilterRow>
        <Chip active={filters.status === 'OPEN'} count={open} onClick={() => setFilter('status', 'OPEN')}>Open</Chip>
        {STATUSES.map((status) => (
          <Chip key={status} active={filters.status === status} count={statuses[status]} onClick={() => setFilter('status', status)}>
            {emergencyStatus(status).label}
          </Chip>
        ))}
        <Chip active={filters.status === 'ALL'} onClick={() => setFilter('status', 'ALL')}>All</Chip>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Service, address or customer" className="w-64" />
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('emergency', row.id)}
                empty="No emergency requests here."
                columns={[
                  {
                    key: 'type', header: 'Emergency', render: (row) => (
                      <div>
                        <p className="font-semibold">{row.service_type}</p>
                        <Badge tone={row.priority === 'HIGH' ? 'critical' : 'warning'}>{`${sentence(row.priority)} priority`}</Badge>
                      </div>
                    )
                  },
                  { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.customer?.phone} avatar={row.customer?.avatar} /> },
                  { key: 'where', header: 'Where', render: (row) => <span className="text-xs block max-w-[220px] truncate" title={row.address || ''}>{row.address || '—'}</span> },
                  { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={emergencyStatus} /> },
                  { key: 'partner', header: 'Sent', render: (row) => row.assigned_partner?.name || '—' },
                  {
                    key: 'open', header: 'Open for', align: 'right', render: (row) => (row.minutes_open != null
                      ? <span className={row.minutes_open > 30 ? 'font-bold text-[#9b2020]' : ''}>{row.minutes_open < 120 ? `${row.minutes_open} min` : `${Math.round(row.minutes_open / 60)} h`}</span>
                      : '—')
                  },
                  { key: 'raised', header: 'Raised', render: (row) => <span className="whitespace-nowrap">{dateTime(row.created_at)}</span> }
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
