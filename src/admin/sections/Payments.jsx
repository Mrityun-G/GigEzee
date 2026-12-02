import React, { useState } from 'react';
import { Download, FileSpreadsheet } from 'lucide-react';
import { downloadFile } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, Field, FilterRow, Input, Loaded, Notice, PageHeader, Pagination, PersonCell,
  SearchInput, Select, StatTile, StatusBadge, useToast
} from '../ui';
import { count, dateTime, refundStatus, rupees, transactionStatus } from '../format';

const STATUSES = ['CAPTURED', 'FAILED', 'CREATED'];

export const ExportButtons = ({ kind, from, to }) => {
  const { can } = useStaff();
  const toast = useToast();
  const [busy, setBusy] = useState('');

  if (!can('export')) return null;

  const download = async (format) => {
    setBusy(format);

    try {
      const rows = await downloadFile(`/admin/reports/${kind}`, { format, from, to }, `gigezee-${kind}.${format}`);
      toast(`Downloaded ${count(rows)} rows.`, 'good');
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setBusy('');
    }
  };

  return (
    <>
      <Button size="sm" icon={Download} loading={busy === 'csv'} onClick={() => download('csv')}>CSV</Button>
      <Button size="sm" icon={FileSpreadsheet} loading={busy === 'xlsx'} onClick={() => download('xlsx')}>Excel</Button>
    </>
  );
};

export default function Payments({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({
    status: route.query.status || '', channel: '', refund_status: '', duplicates: false, q: '', from: '', to: ''
  });
  const q = useDebounced(filters.q);

  const resource = useResource('/admin/transactions', {
    status: filters.status, channel: filters.channel, refund_status: filters.refund_status,
    duplicates: filters.duplicates || undefined, q, from: filters.from, to: filters.to, page: filters.page, page_size: 25
  });

  const summary = resource.data?.summary || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every payment attempt: Razorpay orders, captured payments, failures with their reason, cash confirmed by partners, and refunds against each one. A payment is only marked successful after the server checks Razorpay's signature and asks Razorpay itself."
        actions={<ExportButtons kind="transactions" from={filters.from} to={filters.to} />}
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        <StatTile label="Captured" value={count(summary.CAPTURED?.count)} sub={rupees(summary.CAPTURED?.amount)} onClick={() => setFilter('status', 'CAPTURED')} />
        <StatTile label="Failed" value={count(summary.FAILED?.count)} tone={summary.FAILED?.count ? 'serious' : undefined} onClick={() => setFilter('status', 'FAILED')} />
        <StatTile label="Started, not finished" value={count(summary.CREATED?.count)} sub="Checkout opened" onClick={() => setFilter('status', 'CREATED')} />
        <StatTile label="Paid twice" value={count(resource.data?.duplicates)} sub="Refund the second payment"
          tone={resource.data?.duplicates ? 'critical' : undefined} onClick={() => setFilter('duplicates', true)} />
      </div>

      {resource.data?.duplicates > 0 && (
        <Notice tone="critical" className="mb-4" title="Some bookings were paid twice">
          The second payment was recorded but not applied to the booking. Refund it from Refund Management.
        </Notice>
      )}

      <FilterRow>
        <Chip active={!filters.status && !filters.duplicates} onClick={() => { setFilter('status', ''); setFilter('duplicates', false); }}>All</Chip>
        {STATUSES.map((status) => (
          <Chip key={status} active={filters.status === status} onClick={() => setFilter('status', status)}>{transactionStatus(status).label}</Chip>
        ))}
        <Chip active={filters.duplicates} onClick={() => setFilter('duplicates', !filters.duplicates)}>Paid twice</Chip>
      </FilterRow>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Reference, order or payment ID, customer, service" className="w-80" />
        <Select value={filters.channel} onChange={(event) => setFilter('channel', event.target.value)} className="w-auto" aria-label="Channel">
          <option value="">Online and cash</option>
          <option value="ONLINE">Online</option>
          <option value="CASH">Cash</option>
        </Select>
        <Select value={filters.refund_status} onChange={(event) => setFilter('refund_status', event.target.value)} className="w-auto" aria-label="Refunds">
          <option value="">Refunded or not</option>
          <option value="NONE">Not refunded</option>
          <option value="PARTIAL">Part refunded</option>
          <option value="FULL">Fully refunded</option>
        </Select>
        <Field label="From" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
        <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No payment attempts match."
                columns={[
                  {
                    key: 'ref', header: 'Transaction', render: (row) => (
                      <div>
                        <p className="font-mono text-xs font-semibold">{row.transaction_ref}</p>
                        <p className="text-[11px] text-slate-500 font-mono">{row.razorpay_payment_id || row.razorpay_order_id || 'Cash'}</p>
                      </div>
                    )
                  },
                  { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.customer?.phone || row.customer?.email} avatar={row.customer?.avatar} /> },
                  { key: 'service', header: 'Service', render: (row) => <div><p>{row.service}</p><p className="text-xs text-slate-500">{row.partner?.name}</p></div> },
                  {
                    key: 'amount', header: 'Amount', align: 'right', render: (row) => (
                      <div>
                        <p className="font-semibold">{rupees(row.total_amount)}</p>
                        <p className="text-[11px] text-slate-500">{`GST ${rupees(row.tax_amount)} · partner ${rupees(row.partner_amount)}`}</p>
                      </div>
                    )
                  },
                  { key: 'method', header: 'Method', render: (row) => <span className="text-xs">{row.channel === 'CASH' ? 'Cash' : (row.payment_method || 'Online').toUpperCase()}</span> },
                  {
                    key: 'status', header: 'Status', render: (row) => (
                      <div className="flex flex-col items-start gap-1">
                        <StatusBadge value={row.status} table={transactionStatus} />
                        {row.refund_status !== 'NONE' && <StatusBadge value={row.refund_status} table={refundStatus} />}
                        {row.duplicate && <Badge tone="critical">Paid twice</Badge>}
                        {row.failure_reason && !row.duplicate && <span className="text-[11px] text-[#9b2020] max-w-[200px]">{row.failure_reason}</span>}
                      </div>
                    )
                  },
                  { key: 'via', header: 'Recorded by', render: (row) => <span className="text-xs text-slate-500">{(row.recorded_via || '').toLowerCase().replace('_', ' ')}</span> },
                  { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.captured_at || row.failed_at || row.created_at)}</span> }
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
