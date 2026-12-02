import React from 'react';
import { Phone } from 'lucide-react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute } from '../context';
import {
  Badge, Card, Chip, DataTable, Field, FilterRow, Input, Loaded, PageHeader, Pagination, PersonCell,
  SearchInput, Select, StatusBadge
} from '../ui';
import { bookingStatus, count, dateTime, lifecycleStatus, paymentStatus, rupees, shortId } from '../format';

const LIFECYCLE_ORDER = [
  'PENDING', 'PARTNER_ACCEPTED', 'PARTNER_ARRIVED', 'IN_PROGRESS', 'COMPLETION_REQUESTED', 'COMPLETED',
  'DISPUTED', 'REFUNDED', 'CANCELLED', 'PARTNER_REJECTED', 'EXPIRED'
];

const STATUS_ORDER = ['PENDING', 'ACCEPTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED', 'DECLINED', 'EXPIRED'];

export default function Bookings({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const services = useResource('/admin/services');
  const [filters, setFilter] = usePagedFilters({
    q: route.query.q || '',
    status: route.query.status || '',
    payment_status: route.query.payment_status || '',
    payment_method: '',
    source: '',
    service_id: route.query.service_id || '',
    partner_id: route.query.partner_id || '',
    user_id: route.query.user_id || '',
    lifecycle: route.query.lifecycle || '',
    from: '',
    to: ''
  });
  const q = useDebounced(filters.q);

  const resource = useResource('/admin/bookings', {
    q, status: filters.status, payment_status: filters.payment_status, payment_method: filters.payment_method,
    source: filters.source, service_id: filters.service_id, partner_id: filters.partner_id, user_id: filters.user_id,
    lifecycle: filters.lifecycle, from: filters.from, to: filters.to, page: filters.page, page_size: 25
  });

  const statuses = resource.data?.counts?.statuses || {};
  const lifecycles = resource.data?.counts?.lifecycle || {};
  const total = Object.values(statuses).reduce((sum, value) => sum + value, 0);
  const known = [...STATUS_ORDER, ...Object.keys(statuses).filter((status) => !STATUS_ORDER.includes(status))];

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every booking from request to payment: who booked, which partner took it, where it is now and what was paid. Open one for its full timeline, verification codes, evidence, bill split, payout and complaint, and to change its status with a reason."
      />

      <FilterRow>
        <Chip active={!filters.lifecycle} onClick={() => setFilter('lifecycle', '')}>Any stage</Chip>
        {LIFECYCLE_ORDER.filter((status) => lifecycles[status]).map((status) => (
          <Chip key={status} active={filters.lifecycle === status} count={lifecycles[status]} onClick={() => setFilter('lifecycle', status)}>
            {lifecycleStatus(status).label}
          </Chip>
        ))}
      </FilterRow>

      <FilterRow>
        <Chip active={!filters.status} count={total} onClick={() => setFilter('status', '')}>All</Chip>
        {known.filter((status) => statuses[status]).map((status) => (
          <Chip key={status} active={filters.status === status} count={statuses[status]} onClick={() => setFilter('status', status)}>
            {bookingStatus(status).label}
          </Chip>
        ))}
      </FilterRow>

      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)}
          placeholder="Customer, partner, address, order or payment ID" className="w-80" />
        <Select value={filters.payment_status} onChange={(event) => setFilter('payment_status', event.target.value)} className="w-auto" aria-label="Payment">
          <option value="">Paid or not</option>
          <option value="PAID">Paid</option>
          <option value="UNPAID">Done but unpaid</option>
        </Select>
        <Select value={filters.payment_method} onChange={(event) => setFilter('payment_method', event.target.value)} className="w-auto" aria-label="Payment method">
          <option value="">Any payment method</option>
          <option value="ONLINE">Online</option>
          <option value="CASH">Cash</option>
        </Select>
        <Select value={filters.source} onChange={(event) => setFilter('source', event.target.value)} className="w-auto" aria-label="Booked through">
          <option value="">App or phone</option>
          <option value="APP">Booked in the app</option>
          <option value="PHONE">Booked by phone call</option>
        </Select>
        <Select value={filters.service_id} onChange={(event) => setFilter('service_id', event.target.value)} className="w-auto" aria-label="Service">
          <option value="">Any service</option>
          {(services.data?.items || []).map((service) => <option key={service.id} value={service.id}>{service.title}</option>)}
        </Select>
        <Field label="From" className="w-36">
          <Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} />
        </Field>
        <Field label="To" className="w-36">
          <Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} />
        </Field>
        {(filters.user_id || filters.partner_id) && (
          <Chip active onClick={() => { setFilter('user_id', ''); setFilter('partner_id', ''); }}>
            {filters.user_id ? 'One customer only' : 'One partner only'}
          </Chip>
        )}
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('booking', row.id)}
                empty="No bookings match these filters."
                columns={[
                  {
                    key: 'service', header: 'Booking', render: (row) => (
                      <div>
                        <p className="font-semibold">{row.service}</p>
                        <p className="text-xs text-slate-500 font-mono">{shortId(row.id)}</p>
                      </div>
                    )
                  },
                  { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.customer?.phone || row.customer?.email} avatar={row.customer?.avatar} /> },
                  { key: 'partner', header: 'Partner', render: (row) => <PersonCell name={row.partner?.name} sub={row.partner?.phone} avatar={row.partner?.avatar} /> },
                  { key: 'when', header: 'For', render: (row) => <span className="whitespace-nowrap">{dateTime(row.booking_time)}</span> },
                  {
                    key: 'status', header: 'Status', render: (row) => (
                      <div className="flex flex-col gap-1 items-start">
                        {row.lifecycle_status
                          ? <StatusBadge value={row.lifecycle_status} table={lifecycleStatus} />
                          : <StatusBadge value={row.status} table={bookingStatus} />}
                        {row.verification_mode === 'SERVER' && <span className="text-[11px] text-slate-500">Server codes</span>}
                        {row.step_label && row.step_label !== bookingStatus(row.status).label && (
                          <span className="text-xs text-slate-500">{row.status === 'CANCELLED' ? `At: ${row.step_label}` : row.step_label}</span>
                        )}
                      </div>
                    )
                  },
                  { key: 'bill', header: 'Bill', align: 'right', render: (row) => rupees(row.total_amount) },
                  {
                    key: 'payment', header: 'Payment', render: (row) => (
                      <div className="flex flex-col gap-1 items-start">
                        <StatusBadge value={row.payment_status} table={paymentStatus} />
                        <span className="text-xs text-slate-500">{row.payment_method === 'CASH' ? 'Cash' : 'Online'}</span>
                      </div>
                    )
                  },
                  { key: 'source', header: 'Via', render: (row) => (row.source === 'PHONE' ? <Badge tone="info" icon={Phone}>Phone</Badge> : <span className="text-xs text-slate-500">App</span>) },
                  { key: 'created', header: 'Booked', render: (row) => <span className="text-xs text-slate-500 whitespace-nowrap">{dateTime(row.created_at)}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
              <p className="text-xs text-slate-500 mt-2">{`${count(data.total)} booking${data.total === 1 ? '' : 's'} shown with these filters.`}</p>
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
}
