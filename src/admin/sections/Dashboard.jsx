import React, { useState } from 'react';
import {
  AlertOctagon, BadgeCheck, CalendarCheck, CalendarClock, CircleCheck, CircleX, Hourglass, IndianRupee,
  MessageSquareWarning, ReceiptText, RotateCcw, Scale, ShieldAlert, UserCheck, Users, Wallet
} from 'lucide-react';
import { useResource } from '../hooks';
import { useInspect, useNavigate } from '../context';
import {
  Card, DataTable, Loaded, PageHeader, Segmented, StatTile, StatusBadge
} from '../ui';
import { BarList, ChartCard, LineChart, StackedColumns } from '../charts';
import {
  count, dateTime, dayLabel, rupees, timeAgo, transactionStatus
} from '../format';

const rupeeAxis = (value) => rupees(value, { compact: true, whole: true });
const money = (value) => rupees(value, { compact: true });

const Group = ({ title, children }) => (
  <section className="mb-6">
    <h2 className="text-xs font-bold uppercase tracking-[0.12em] text-slate-500 mb-2">{title}</h2>
    <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">{children}</div>
  </section>
);

const monthLabel = (value) => {
  const [year, month] = String(value).split('-');
  return new Date(Number(year), Number(month) - 1, 1).toLocaleDateString('en-IN', { month: 'short', year: '2-digit' });
};

export default function Dashboard({ section }) {
  const [days, setDays] = useState(30);
  const [grain, setGrain] = useState('daily');
  const resource = useResource('/admin/dashboard', { days }, { poll: 60000 });
  const navigate = useNavigate();
  const inspect = useInspect();

  return (
    <>
      <PageHeader
        number={section.number}
        title="Super Admin Dashboard"
        description="Every figure is counted from the live database when the page loads, and refreshes each minute. Revenue is GigEzee's own income: trust fees plus commission."
        actions={(
          <Segmented
            label="Period"
            value={days}
            onChange={setDays}
            options={[{ value: 7, label: '7 days' }, { value: 30, label: '30 days' }, { value: 90, label: '90 days' }]}
          />
        )}
      />

      <Loaded resource={resource} label="Counting the marketplace…">
        {(data) => {
          const revenueRows = data.revenue[grain];
          const xFormat = grain === 'monthly' ? monthLabel : dayLabel;
          const xKey = 'period';

          return (
            <>
              <Group title="People">
                <StatTile icon={Users} label="Registered customers" value={count(data.people.customers)} onClick={() => navigate('users')} />
                <StatTile icon={BadgeCheck} label="Registered partners" value={count(data.people.partners)} onClick={() => navigate('partners')} />
                <StatTile icon={UserCheck} label="Verified partners" value={count(data.people.verified_partners)}
                  sub={data.people.partners ? `${Math.round((100 * data.people.verified_partners) / data.people.partners)}% of partners` : undefined} />
                <StatTile icon={Hourglass} label="Pending verifications" value={count(data.people.pending_verifications)}
                  tone={data.people.pending_verifications ? 'serious' : undefined} onClick={() => navigate('verification')} />
                <StatTile icon={MessageSquareWarning} label="Customer complaints" value={count(data.complaints.customer)}
                  sub={`${count(data.complaints.customer_open)} open`} tone={data.complaints.customer_open ? 'serious' : undefined}
                  onClick={() => navigate('disputes', { kind: 'CUSTOMER' })} />
                <StatTile icon={ShieldAlert} label="Partner complaints" value={count(data.complaints.partner)}
                  sub={`${count(data.complaints.partner_open)} open`} tone={data.complaints.partner_open ? 'serious' : undefined}
                  onClick={() => navigate('disputes', { kind: 'PARTNER' })} />
              </Group>

              <Group title="Bookings">
                <StatTile icon={CalendarCheck} label="Total bookings" value={count(data.bookings.total)} onClick={() => navigate('bookings')} />
                <StatTile icon={CalendarClock} label="Active bookings" value={count(data.bookings.active)} sub="Waiting, accepted or in progress" />
                <StatTile icon={CircleCheck} label="Completed" value={count(data.bookings.completed)} onClick={() => navigate('bookings', { status: 'COMPLETED' })} />
                <StatTile icon={CircleX} label="Cancelled" value={count(data.bookings.cancelled)} sub="Cancelled, declined or expired" />
                <StatTile icon={Scale} label="Disputed" value={count(data.bookings.disputed)} tone={data.bookings.disputed ? 'critical' : undefined}
                  onClick={() => navigate('bookings', { lifecycle: 'DISPUTED' })} />
                <StatTile icon={RotateCcw} label="Refunded bookings" value={count(data.bookings.refunded)} />
              </Group>

              <Group title="Money (all time)">
                <StatTile icon={IndianRupee} label="Total revenue" value={money(data.money.revenue)} sub="Trust fees + commission" />
                <StatTile icon={ReceiptText} label="Customer payments" value={money(data.money.customer_payments)}
                  sub={`${count(data.money.paid_bookings)} paid bookings`} onClick={() => navigate('payments')} />
                <StatTile icon={Wallet} label="Paid to partners" value={money(data.money.partner_payouts)}
                  sub={`${count(data.money.partner_payouts_count)} payouts`} onClick={() => navigate('payouts')} />
                <StatTile icon={IndianRupee} label="Platform commission" value={money(data.money.commission)}
                  sub={`+ ${money(data.money.trust_fees)} trust fees`} />
                <StatTile icon={Hourglass} label="Pending partner payouts" value={money(data.money.pending_payouts)}
                  sub={`${count(data.money.open_withdrawals)} withdrawals open`} tone={data.money.open_withdrawals ? 'serious' : undefined}
                  onClick={() => navigate('payouts', { status: 'OPEN' })} />
                <StatTile icon={RotateCcw} label="Refunds" value={money(data.money.refunds)}
                  sub={`${count(data.money.refunds_count)} paid · ${count(data.money.refunds_open)} open`} onClick={() => navigate('refunds')} />
                <StatTile icon={AlertOctagon} label="Failed transactions" value={count(data.money.failed_transactions)}
                  sub={`${count(data.money.failed_transactions_recent)} in the last ${days} days`}
                  tone={data.money.failed_transactions_recent ? 'serious' : undefined} onClick={() => navigate('payments', { status: 'FAILED' })} />
                <StatTile icon={IndianRupee} label="GST collected" value={money(data.money.gst)} sub="Owed to the government" />
                <StatTile icon={Wallet} label="Partner earnings" value={money(data.money.partner_earnings)} sub="Their share of paid jobs" />
                <StatTile icon={AlertOctagon} label="Failed payouts" value={count(data.money.failed_payouts)}
                  tone={data.money.failed_payouts ? 'serious' : undefined} />
              </Group>

              <ChartCard
                className="mb-4"
                title="Revenue"
                subtitle="What customers paid, GigEzee's revenue and refunds"
                actions={(
                  <Segmented
                    label="Grouping"
                    value={grain}
                    onChange={setGrain}
                    options={[{ value: 'daily', label: 'Daily' }, { value: 'weekly', label: 'Weekly' }, { value: 'monthly', label: 'Monthly' }]}
                  />
                )}
                table={{
                  columns: [
                    { key: 'period', header: grain === 'monthly' ? 'Month' : grain === 'weekly' ? 'Week of' : 'Day', render: (row) => xFormat(row.period) },
                    { key: 'payments', header: 'Payments', align: 'right' },
                    { key: 'collected', header: 'Customer payments', align: 'right', render: (row) => rupees(row.collected) },
                    { key: 'revenue', header: 'Revenue', align: 'right', render: (row) => rupees(row.revenue) },
                    { key: 'refunds', header: 'Refunds', align: 'right', render: (row) => rupees(row.refunds) }
                  ],
                  rows: revenueRows
                }}
              >
                {grain === 'daily' ? (
                  <LineChart
                    data={revenueRows}
                    xKey={xKey}
                    xFormat={xFormat}
                    series={[{ key: 'collected', label: 'Customer payments' }, { key: 'revenue', label: 'Revenue' }, { key: 'refunds', label: 'Refunds' }]}
                    valueFormat={money}
                    axisFormat={rupeeAxis}
                  />
                ) : (
                  <StackedColumns
                    data={revenueRows}
                    xKey={xKey}
                    xFormat={xFormat}
                    series={[{ key: 'revenue', label: 'Revenue' }]}
                    valueFormat={money}
                    axisFormat={rupeeAxis}
                  />
                )}
              </ChartCard>

              <div className="grid xl:grid-cols-2 gap-4 mb-4">
                <ChartCard
                  title="Bookings per day"
                  subtitle={`Last ${days} days`}
                  table={{ columns: [{ key: 'date', header: 'Day', render: (row) => dayLabel(row.date) }, { key: 'bookings', header: 'Bookings', align: 'right' }], rows: data.bookings.per_day }}
                >
                  <LineChart data={data.bookings.per_day} series={[{ key: 'bookings', label: 'Bookings' }]} integers valueFormat={count} />
                </ChartCard>

                <ChartCard
                  title="Where bookings are"
                  subtitle="Lifecycle status, all time"
                  table={{ columns: [{ key: 'label', header: 'Status' }, { key: 'count', header: 'Bookings', align: 'right' }], rows: data.bookings.by_lifecycle }}
                >
                  <BarList
                    items={data.bookings.by_lifecycle.filter((row) => row.count).map((row) => ({ key: row.status, label: row.label, value: row.count }))}
                    valueFormat={count}
                    onSelect={(item) => navigate('bookings', { lifecycle: item.key })}
                    empty="No bookings yet."
                  />
                </ChartCard>
              </div>

              <div className="grid xl:grid-cols-2 gap-4 mb-4">
                <ChartCard
                  title="Service categories"
                  subtitle="Bookings and revenue per category"
                  table={{
                    columns: [
                      { key: 'category', header: 'Category' },
                      { key: 'bookings', header: 'Bookings', align: 'right' },
                      { key: 'completed', header: 'Completed', align: 'right' },
                      { key: 'collected', header: 'Paid', align: 'right', render: (row) => rupees(row.collected) },
                      { key: 'revenue', header: 'Revenue', align: 'right', render: (row) => rupees(row.revenue) }
                    ],
                    rows: data.categories
                  }}
                >
                  <BarList
                    items={data.categories.map((row) => ({ key: row.category, label: row.category, value: row.bookings, revenue: row.revenue }))}
                    valueFormat={count}
                    detail={(item) => `${item.label}: ${count(item.value)} bookings, ${rupees(item.revenue)} revenue`}
                    empty="No bookings yet."
                  />
                </ChartCard>

                <Card title="Partner performance" subtitle="Top ten partners by completed jobs">
                  <DataTable
                    dense
                    rows={data.partner_performance}
                    rowKey="partner_id"
                    onRowClick={(row) => inspect('partner', row.partner_id)}
                    empty="No partner has a job yet."
                    columns={[
                      { key: 'name', header: 'Partner', render: (row) => <span className="font-semibold">{row.name}</span> },
                      { key: 'completed', header: 'Done', align: 'right' },
                      { key: 'completion_rate', header: 'Rate', align: 'right', render: (row) => `${row.completion_rate}%` },
                      { key: 'rating', header: 'Rating', align: 'right', render: (row) => (row.rating ? `${row.rating.toFixed(1)}★` : '—') },
                      { key: 'earnings', header: 'Earned', align: 'right', render: (row) => rupees(row.earnings) }
                    ]}
                  />
                </Card>
              </div>

              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="Latest payment transactions" subtitle="Every attempt, including failures">
                  <DataTable
                    dense
                    rows={data.recent_payments}
                    rowKey="transaction_ref"
                    onRowClick={(row) => inspect('booking', row.booking_id)}
                    empty="No payment attempts yet."
                    columns={[
                      { key: 'ref', header: 'Reference', render: (row) => <span className="font-mono text-xs">{row.transaction_ref}</span> },
                      { key: 'customer', header: 'Customer', render: (row) => row.customer || '—' },
                      { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) },
                      { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={transactionStatus} /> },
                      { key: 'at', header: 'When', render: (row) => <span className="text-xs text-slate-500 whitespace-nowrap">{dateTime(row.at)}</span> }
                    ]}
                  />
                </Card>

                <Card title="Recent activity" subtitle="Sign-ups, bookings, payments, complaints and more">
                  <ul className="divide-y divide-slate-100">
                    {data.recent_activity.map((event, index) => (
                      <li key={`${event.kind}-${event.at}-${index}`} className="py-2 flex items-start gap-3">
                        <button
                          type="button"
                          onClick={() => inspect(event.target?.type, event.target?.id)}
                          className="text-left text-sm text-[#0b1c30] hover:underline flex-1 min-w-0"
                        >
                          {event.text}
                        </button>
                        <span className="text-xs text-slate-500 whitespace-nowrap">{timeAgo(event.at)}</span>
                      </li>
                    ))}
                  </ul>
                </Card>
              </div>

              <p className="text-xs text-slate-500 mt-4">{`Counted ${dateTime(data.generated_at)}.`}</p>
            </>
          );
        }}
      </Loaded>
    </>
  );
}
