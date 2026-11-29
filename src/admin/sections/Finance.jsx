import React, { useState } from 'react';
import { Ban, CircleCheck, IndianRupee, Receipt, Wallet } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import { ChartCard, SegmentBar, StackedColumns } from '../charts';
import {
  Badge, Button, Card, Chip, CopyButton, DataTable, Field, FilterRow, Input, Loaded, Mono, Notice,
  PageHeader, Pagination, PersonCell, SearchInput, Segmented, Select, StatTile, StatusBadge, Tabs,
  useDialog, useToast
} from '../ui';
import {
  count, dateTime, dayLabel, payoutStatus, rupees, withdrawalStatus
} from '../format';

const PERIODS = [
  { value: 7, label: '7 days' },
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' },
  { value: 365, label: '1 year' }
];

const rupeeAxis = (value) => rupees(value, { compact: true, whole: true });

const Payments = () => {
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ status: 'PAID', method: '', q: '', from: '', to: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/payments', {
    status: filters.status, method: filters.method, q, from: filters.from, to: filters.to, page: filters.page, page_size: 25
  });

  return (
    <>
      <FilterRow>
        <Segmented
          label="Which bills"
          options={[{ value: 'PAID', label: 'Paid' }, { value: 'UNPAID', label: 'Done, unpaid' }, { value: 'ALL', label: 'All' }]}
          value={filters.status}
          onChange={(value) => setFilter('status', value)}
        />
        <Select value={filters.method} onChange={(event) => setFilter('method', event.target.value)} className="w-auto" aria-label="Method">
          <option value="">Online and cash</option>
          <option value="ONLINE">Online (Razorpay)</option>
          <option value="CASH">Cash</option>
        </Select>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Customer, partner or Razorpay ID" className="w-72" />
        <Field label="From" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
        <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
      </FilterRow>
      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                rowKey="booking_id"
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No bills match these filters."
                columns={[
                  { key: 'when', header: filters.status === 'PAID' ? 'Paid' : 'Completed', render: (row) => <span className="whitespace-nowrap">{dateTime(row.paid_at || row.completed_at)}</span> },
                  { key: 'customer', header: 'Customer', render: (row) => <PersonCell name={row.customer?.name} sub={row.service} avatar={row.customer?.avatar} /> },
                  { key: 'partner', header: 'Partner', render: (row) => row.partner?.name },
                  { key: 'method', header: 'How', render: (row) => (row.method === 'CASH' ? 'Cash' : 'Online') },
                  { key: 'amount', header: 'Paid', align: 'right', render: (row) => rupees(row.status === 'PAID' ? row.amount_paid : row.total_amount) },
                  { key: 'trust', header: 'Trust fee', align: 'right', render: (row) => (row.trust_fee != null ? rupees(row.trust_fee) : '—') },
                  { key: 'commission', header: 'Commission', align: 'right', render: (row) => (row.commission != null ? rupees(row.commission) : '—') },
                  { key: 'gst', header: 'GST', align: 'right', render: (row) => (row.gst ? rupees(row.gst) : '—') },
                  { key: 'share', header: 'Partner gets', align: 'right', render: (row) => (row.partner_share != null ? rupees(row.partner_share) : '—') },
                  { key: 'payment', header: 'Razorpay payment', render: (row) => (row.razorpay_payment_id ? <Mono>{row.razorpay_payment_id}</Mono> : '—') }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
};

const Payouts = () => {
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ status: '', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/payouts', { status: filters.status, q, page: filters.page, page_size: 25 });

  return (
    <>
      <FilterRow>
        <Chip active={!filters.status} onClick={() => setFilter('status', '')}>Every state</Chip>
        {['WAITING_FOR_ACCOUNT', 'SENT', 'SETTLED', 'FAILED', 'CASH_COLLECTED'].map((status) => (
          <Chip key={status} active={filters.status === status} onClick={() => setFilter('status', status)}>{payoutStatus(status).label}</Chip>
        ))}
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Partner, UTR or transfer ID" className="w-64" />
      </FilterRow>
      <Card subtitle="The partner's share of each paid job, and where that money is now.">
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                rowKey="booking_id"
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No payouts match these filters."
                columns={[
                  { key: 'paid', header: 'Job paid', render: (row) => <span className="whitespace-nowrap">{dateTime(row.paid_at)}</span> },
                  { key: 'partner', header: 'Partner', render: (row) => <span className="font-semibold">{row.partner?.name}</span> },
                  { key: 'service', header: 'Service', render: (row) => row.service },
                  { key: 'share', header: 'Their share', align: 'right', render: (row) => rupees(row.partner_share) },
                  { key: 'status', header: 'Where it is', render: (row) => <StatusBadge value={row.status} table={payoutStatus} /> },
                  { key: 'withdrawal', header: 'Withdrawal', render: (row) => (row.withdrawal ? <StatusBadge value={row.withdrawal.status} table={withdrawalStatus} /> : '—') },
                  { key: 'utr', header: 'UTR', render: (row) => row.utr || row.withdrawal?.utr || '—' },
                  { key: 'error', header: 'Problem', render: (row) => (row.error ? <span className="text-xs text-[#9b2020]">{row.error}</span> : '—') }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
};

const Withdrawals = () => {
  const { can } = useStaff();
  const inspect = useInspect();
  const toast = useToast();
  const ask = useDialog();
  const resource = useResource('/payouts/admin/withdrawals', null, { enabled: can('finance') });

  if (!can('finance')) {
    return (
      <Notice tone="neutral" title="Your role can't manage withdrawals">
        Withdrawals carry partners' full bank details, so only owners, admins and finance staff see them.
      </Notice>
    );
  }

  const decide = async (withdrawal, action) => {
    const answer = await ask(action === 'paid' ? {
      title: `Mark ${rupees(withdrawal.amount)} to ${withdrawal.partner_name} as paid?`,
      message: 'Pay it first by UPI or bank transfer, then record the bank reference here.',
      confirmLabel: 'Mark as paid',
      input: { label: 'UTR / UPI reference', required: true, minLength: 3 }
    } : {
      title: `Reject ${withdrawal.partner_name}'s withdrawal?`,
      message: 'The amount goes back into their balance. They see your reason.',
      confirmLabel: 'Reject',
      tone: 'danger',
      input: { label: 'Reason', required: true, minLength: 3, multiline: true }
    });

    if (!answer) return;

    try {
      await adminFetch(`/payouts/admin/withdrawals/${withdrawal.id}/${action}`, {
        method: 'POST',
        body: action === 'paid' ? { utr: answer.text } : { reason: answer.text }
      });
      toast(action === 'paid' ? 'Marked as paid.' : 'Rejected. The amount is back in their balance.', 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <Card subtitle="Partners asking for their balance. Waiting ones first.">
      <Loaded resource={resource}>
        {(rows) => (
          <DataTable
            rows={rows}
            empty="No withdrawals yet."
            columns={[
              { key: 'when', header: 'Asked', render: (row) => <span className="whitespace-nowrap">{dateTime(row.requested_at)}</span> },
              {
                key: 'partner', header: 'Partner', render: (row) => (
                  <div>
                    <p className="font-semibold">{row.partner_name}</p>
                    <p className="text-xs text-slate-500">{row.partner_phone || ''}</p>
                  </div>
                )
              },
              { key: 'amount', header: 'Amount', align: 'right', render: (row) => <span className="font-bold">{rupees(row.amount)}</span> },
              {
                key: 'to', header: 'Pay to', render: (row) => (row.method === 'UPI' ? (
                  <span>{row.upi_id}<CopyButton value={row.upi_id} label="Copy UPI ID" /></span>
                ) : (
                  <div className="text-xs">
                    <p>{row.account_holder}</p>
                    {row.account_number
                      ? <p><Mono>{row.account_number}</Mono><CopyButton value={row.account_number} label="Copy account number" /></p>
                      : <p>{`••••${row.account_last4 || ''}`}</p>}
                    <p>{row.ifsc}</p>
                  </div>
                ))
              },
              { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={withdrawalStatus} /> },
              { key: 'utr', header: 'UTR / reason', render: (row) => row.utr || row.rejection_reason || '—' },
              {
                key: 'actions', header: '', render: (row) => (row.status === 'REQUESTED' ? (
                  <div className="flex gap-1 justify-end">
                    <Button size="sm" variant="good" icon={CircleCheck} onClick={() => decide(row, 'paid')}>Paid</Button>
                    <Button size="sm" icon={Ban} onClick={() => decide(row, 'reject')}>Reject</Button>
                  </div>
                ) : null)
              }
            ]}
          />
        )}
      </Loaded>
    </Card>
  );
};

const Balances = ({ data }) => {
  const inspect = useInspect();

  return (
    <Card subtitle="What each partner could withdraw now (their share of online jobs GigEzee still holds), minus GigEzee's share of jobs they were paid for in cash. A negative balance means the partner owes GigEzee.">
      <DataTable
        rows={data.balances.partners}
        onRowClick={(row) => inspect('partner', row.id)}
        empty="Nobody is owed anything right now."
        columns={[
          { key: 'name', header: 'Partner', render: (row) => <span className="font-semibold">{row.name}</span> },
          {
            key: 'balance', header: 'Balance', align: 'right', render: (row) => (
              <span className={row.balance < 0 ? 'text-[#9b2020] font-semibold' : 'font-semibold'}>{rupees(row.balance)}</span>
            )
          },
          { key: 'who', header: '', render: (row) => (row.balance < 0 ? <Badge tone="serious">Owes GigEzee</Badge> : <Badge tone="info" icon={null}>GigEzee owes them</Badge>) }
        ]}
      />
    </Card>
  );
};

export default function Finance({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const [days, setDays] = useState(30);
  const [tab, setTab] = useState(route.query.tab || 'payments');
  const resource = useResource('/admin/finance', { days });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Money between customers, partners and GigEzee: what was paid, GigEzee's trust fees and commission, GST, each partner's share and the withdrawals paid out."
        actions={<Segmented label="Period" options={PERIODS} value={days} onChange={setDays} />}
      />

      <Loaded resource={resource} label="Adding up the money…">
        {(data) => (
          <div className="space-y-4">
            {data.razorpay.mode === 'test' && (
              <Notice tone="warning" title="Razorpay is in test mode">No real money is moving. Switch to live keys before launch.</Notice>
            )}
            {!data.razorpay.razorpayx && (
              <Notice tone="info" title="Withdrawals are paid by hand">
                RAZORPAYX_ACCOUNT_NUMBER isn&apos;t set, so staff pay each withdrawal and record the UTR under Withdrawals.
              </Notice>
            )}

            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <StatTile icon={IndianRupee} label={`Collected, ${days} days`} value={rupees(data.period.collected, { compact: true })} sub={`${count(data.period.payments)} paid bills`} />
              <StatTile icon={Receipt} label="GigEzee revenue" value={rupees(data.period.revenue, { compact: true })}
                sub={`${rupees(data.period.trust_fees)} fees + ${rupees(data.period.commissions)} commission`} />
              <StatTile icon={Wallet} label="Partners' share" value={rupees(data.period.partner_share, { compact: true })} sub="Of the same bills" />
              <StatTile label="GST collected" value={rupees(data.period.gst, { compact: true })} sub="Owed to the government" />
              <StatTile label="Unpaid bills" value={count(data.unpaid_bills.count)} sub={rupees(data.unpaid_bills.amount)} tone={data.unpaid_bills.count ? 'serious' : undefined} />
              <StatTile label="Owed to partners" value={rupees(data.balances.owed_to_partners, { compact: true })} sub="Their balance waiting to withdraw" />
              <StatTile label="Owed by partners" value={rupees(data.balances.owed_by_partners, { compact: true })} sub="GigEzee's share of cash jobs" />
              <StatTile label="All-time revenue" value={rupees(data.all_time.revenue, { compact: true })} sub={`${rupees(data.all_time.collected, { compact: true })} collected`} />
            </div>

            <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
              <ChartCard
                title="Each day's paid bills"
                subtitle="Split into what GigEzee keeps and what goes to partners (GST not shown)"
                table={{
                  columns: [
                    { key: 'date', header: 'Day', render: (row) => dayLabel(row.date) },
                    { key: 'collected', header: 'Collected', align: 'right', render: (row) => rupees(row.collected) },
                    { key: 'revenue', header: 'GigEzee', align: 'right', render: (row) => rupees(row.revenue) },
                    { key: 'partner_share', header: 'Partners', align: 'right', render: (row) => rupees(row.partner_share) }
                  ],
                  rows: data.series
                }}
              >
                <StackedColumns
                  data={data.series}
                  series={[
                    { key: 'partner_share', label: "Partners' share" },
                    { key: 'revenue', label: 'GigEzee revenue' }
                  ]}
                  valueFormat={(value) => rupees(value)}
                  axisFormat={rupeeAxis}
                />
              </ChartCard>

              <div className="space-y-4">
                <Card title="How customers paid" subtitle={`Last ${days} days`}>
                  <SegmentBar
                    parts={data.methods.map((row) => ({ key: row.method, label: row.method === 'CASH' ? 'Cash to the partner' : 'Online', value: row.amount }))}
                    valueFormat={(value) => rupees(value, { compact: true })}
                    empty="No payments in this period."
                  />
                </Card>
                <Card title="Top earning partners" subtitle={`Last ${days} days`}>
                  <ul className="space-y-1.5">
                    {data.top_partners.length ? data.top_partners.map((row) => (
                      <li key={row.id}>
                        <button type="button" onClick={() => inspect('partner', row.id)}
                          className="w-full flex items-center gap-2 text-sm hover:bg-slate-50 rounded-[10px] px-1 py-1 text-left">
                          <span className="flex-1 truncate font-semibold">{row.name}</span>
                          <span className="text-xs text-slate-500">{`${count(row.jobs)} jobs`}</span>
                          <span className="font-semibold tabular w-24 text-right">{rupees(row.partner_share)}</span>
                        </button>
                      </li>
                    )) : <p className="text-sm text-slate-500">No paid jobs in this period.</p>}
                  </ul>
                </Card>
              </div>
            </div>

            <div className="grid md:grid-cols-2 gap-4">
              <Card title="Partners' shares by state" subtitle="All paid jobs">
                <DataTable
                  rows={data.payouts}
                  rowKey="status"
                  dense
                  empty="No paid jobs yet."
                  columns={[
                    { key: 'status', header: 'State', render: (row) => <StatusBadge value={row.status} table={payoutStatus} /> },
                    { key: 'jobs', header: 'Jobs', align: 'right', render: (row) => count(row.jobs) },
                    { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) }
                  ]}
                />
              </Card>
              <Card title="Withdrawals by state" subtitle="All time">
                <DataTable
                  rows={data.withdrawals}
                  rowKey="status"
                  dense
                  empty="No withdrawals yet."
                  columns={[
                    { key: 'status', header: 'State', render: (row) => <StatusBadge value={row.status} table={withdrawalStatus} /> },
                    { key: 'count', header: 'Requests', align: 'right', render: (row) => count(row.count) },
                    { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) }
                  ]}
                />
              </Card>
            </div>

            <div>
              <Tabs
                value={tab}
                onChange={setTab}
                tabs={[
                  { value: 'payments', label: 'Payments' },
                  { value: 'payouts', label: 'Partner payouts' },
                  { value: 'withdrawals', label: 'Withdrawals' },
                  { value: 'balances', label: 'Balances', count: data.balances.partners.length }
                ]}
              />
              {tab === 'payments' && <Payments />}
              {tab === 'payouts' && <Payouts />}
              {tab === 'withdrawals' && <Withdrawals />}
              {tab === 'balances' && <Balances data={data} />}
            </div>
          </div>
        )}
      </Loaded>
    </>
  );
}
