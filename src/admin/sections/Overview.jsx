import React, { useState } from 'react';
import {
  BadgeCheck, CalendarCheck, ChevronRight, Clock, IndianRupee, LogIn, RefreshCw, Siren, Sparkles,
  Star, TriangleAlert, UserPlus, Users, Wallet
} from 'lucide-react';
import { useResource } from '../hooks';
import { useInspect, useNavigate } from '../context';
import { BarList, ChartCard, LineChart, MUTED_PART, SegmentBar } from '../charts';
import { Button, Card, HeroFigure, Loaded, PageHeader, Segmented, StatTile } from '../ui';
import { bookingStatus, compact, count, dayLabel, providerLabel, rupees, timeAgo } from '../format';

const PERIODS = [
  { value: 7, label: '7 days' },
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' }
];

const ACTIVITY_ICONS = {
  signup: UserPlus,
  booking: CalendarCheck,
  payment: IndianRupee,
  complaint: TriangleAlert,
  emergency: Siren,
  withdrawal: Wallet,
  review: Star,
  ai: Sparkles,
  sign_in: LogIn
};

const rupeeAxis = (value) => rupees(value, { compact: true, whole: true });

const Attention = ({ data }) => {
  const navigate = useNavigate();

  const items = [
    { count: data.trust.needs_review, label: 'Complaints waiting for GigEzee', go: () => navigate('support', { status: 'NEEDS_REVIEW' }), tone: 'serious' },
    { count: data.trust.open_emergencies, label: 'Open emergency requests', go: () => navigate('emergencies', { status: 'OPEN' }), tone: 'critical' },
    { count: data.partners.id_checks_waiting, label: 'Partner ID checks to review', go: () => navigate('partners', { verification: 'UNDER_REVIEW' }) },
    { count: data.partners.police_checks_waiting, label: 'Police certificates to review', go: () => navigate('partners', { police: 'UNDER_REVIEW' }) },
    { count: data.money.withdrawals_waiting.count, label: `Withdrawals to pay (${rupees(data.money.withdrawals_waiting.amount)})`, go: () => navigate('finance', { tab: 'withdrawals' }) },
    { count: data.money.unpaid_bills.count, label: `Unpaid bills (${rupees(data.money.unpaid_bills.amount)})`, go: () => navigate('bookings', { payment_status: 'UNPAID' }) },
    { count: data.bookings.waiting_for_partner, label: 'Requests waiting for a partner', go: () => navigate('bookings', { status: 'PENDING' }) }
  ].filter((item) => item.count > 0);

  return (
    <Card title="Needs attention" subtitle={items.length ? 'Open one to act on it.' : 'Nothing is waiting on GigEzee right now.'}>
      {items.length > 0 && (
        <ul className="divide-y divide-slate-100 -mx-2">
          {items.map((item) => (
            <li key={item.label}>
              <button
                type="button"
                onClick={item.go}
                className="w-full flex items-center gap-3 px-2 py-2.5 rounded-[12px] hover:bg-slate-50 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/50"
              >
                <span className={
                  item.tone === 'critical' ? 'min-w-[2rem] text-center rounded-full bg-[#fdecec] text-[#9b2020] text-xs font-bold px-2 py-0.5 tabular'
                    : item.tone === 'serious' ? 'min-w-[2rem] text-center rounded-full bg-[#fdebe3] text-[#8f3510] text-xs font-bold px-2 py-0.5 tabular'
                      : 'min-w-[2rem] text-center rounded-full bg-[#fff4db] text-[#7a5000] text-xs font-bold px-2 py-0.5 tabular'
                }>
                  {count(item.count)}
                </span>
                <span className="flex-1 text-sm font-semibold text-[#0b1c30]">{item.label}</span>
                <ChevronRight size={16} className="text-slate-400" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
};

const Activity = ({ items }) => {
  const inspect = useInspect();

  return (
    <Card title="Live activity" subtitle="Updates every 30 seconds.">
      <ul className="divide-y divide-slate-100 -mx-2 max-h-[560px] overflow-y-auto admin-scroll">
        {items.map((item, index) => {
          const Icon = ACTIVITY_ICONS[item.kind] || Clock;

          return (
            <li key={`${item.at}-${index}`}>
              <button
                type="button"
                onClick={() => inspect(item.target?.type, item.target?.id)}
                className="w-full flex items-start gap-3 px-2 py-2.5 rounded-[12px] hover:bg-slate-50 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#ff6a00]/50"
              >
                <span className="mt-0.5 w-7 h-7 rounded-full bg-slate-100 text-slate-600 flex items-center justify-center shrink-0">
                  <Icon size={14} aria-hidden="true" />
                </span>
                <span className="flex-1 min-w-0">
                  <span className="block text-sm text-[#0b1c30]">{item.text}</span>
                  <span className="block text-xs text-slate-500">{timeAgo(item.at)}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </Card>
  );
};

export default function Overview({ section }) {
  const [days, setDays] = useState(30);
  const resource = useResource('/admin/overview', { days }, { poll: 30000 });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="How GigEzee is doing: people, bookings, money and anything waiting on staff."
        actions={(
          <>
            <Segmented label="Period" options={PERIODS} value={days} onChange={setDays} />
            <Button icon={RefreshCw} loading={resource.refreshing} onClick={resource.reload}>Refresh</Button>
          </>
        )}
      />

      <Loaded resource={resource} label="Loading the overview…">
        {(data) => {
          const period = data.money.period;
          const statuses = Object.entries(data.bookings.by_status)
            .map(([status, value]) => ({ key: status, label: bookingStatus(status).label, value }))
            .sort((a, b) => b.value - a.value);

          const signIns = data.sign_in_methods.map((row) => ({
            key: row.provider,
            label: providerLabel(row.provider),
            value: row.users,
            ...(row.provider === 'unknown' ? { color: MUTED_PART } : {})
          }));

          return (
            <div className="space-y-4">
              <div className="grid lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] gap-4 items-start">
                <Card>
                  <HeroFigure
                    label={`Collected in the last ${days} days`}
                    value={rupees(period.collected, { whole: true })}
                    sub={`${rupees(period.revenue)} to GigEzee · ${rupees(period.partner_share)} to partners · ${count(period.payments)} paid bills`}
                  />
                  <p className="text-xs text-slate-500 mt-4">
                    {`All time: ${rupees(data.money.all_time.collected, { whole: true })} collected, ${rupees(data.money.all_time.revenue, { whole: true })} GigEzee revenue, ${rupees(data.money.all_time.gst, { whole: true })} GST.`}
                  </p>
                </Card>
                <Attention data={data} />
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <StatTile icon={Users} label="Customers" value={compact(data.customers.total)} sub={`+${count(data.customers.new)} in ${days} days`} />
                <StatTile icon={BadgeCheck} label="Partners" value={compact(data.partners.total)}
                  sub={`${count(data.partners.online_now)} online now · ${count(data.partners.verified)} verified`} />
                <StatTile icon={CalendarCheck} label={`Bookings, ${days} days`} value={compact(data.bookings.period)}
                  sub={`${count(data.bookings.active)} jobs under way`} />
                <StatTile icon={Star} label="Average rating" value={data.trust.average_rating ? `${data.trust.average_rating.toFixed(2)}★` : '—'}
                  sub={`${count(data.trust.reviews)} reviews`} />
                <StatTile icon={IndianRupee} label="GigEzee revenue" value={rupees(period.revenue, { compact: true })} sub="Trust fees + commission" />
                <StatTile icon={Wallet} label="Withdrawals waiting" value={count(data.money.withdrawals_waiting.count)}
                  sub={rupees(data.money.withdrawals_waiting.amount)} tone={data.money.withdrawals_waiting.count ? 'serious' : undefined} />
                <StatTile icon={TriangleAlert} label="Open complaints" value={count(data.trust.open_complaints)}
                  sub={`${count(data.trust.needs_review)} waiting for GigEzee`} tone={data.trust.needs_review ? 'serious' : undefined} />
                <StatTile icon={Sparkles} label="AI photo diagnoses" value={compact(data.ai.period)} sub={`${count(data.ai.diagnoses)} all time`} />
              </div>

              <div className="grid xl:grid-cols-2 gap-4">
                <ChartCard
                  title="Bookings per day"
                  subtitle={`${count(data.bookings.period)} in the last ${days} days`}
                  table={{
                    columns: [
                      { key: 'date', header: 'Day', render: (row) => dayLabel(row.date) },
                      { key: 'bookings', header: 'Bookings', align: 'right' }
                    ],
                    rows: data.series
                  }}
                >
                  <LineChart data={data.series} series={[{ key: 'bookings', label: 'Bookings' }]} integers valueFormat={count} />
                </ChartCard>

                <ChartCard
                  title="Money per day"
                  subtitle="What customers paid, and GigEzee's part of it"
                  table={{
                    columns: [
                      { key: 'date', header: 'Day', render: (row) => dayLabel(row.date) },
                      { key: 'collected', header: 'Collected', align: 'right', render: (row) => rupees(row.collected) },
                      { key: 'revenue', header: 'GigEzee revenue', align: 'right', render: (row) => rupees(row.revenue) }
                    ],
                    rows: data.series
                  }}
                >
                  <LineChart
                    data={data.series}
                    series={[
                      { key: 'collected', label: 'Collected' },
                      { key: 'revenue', label: 'GigEzee revenue' }
                    ]}
                    valueFormat={(value) => rupees(value, { compact: true })}
                    axisFormat={rupeeAxis}
                  />
                </ChartCard>
              </div>

              <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
                <ChartCard
                  title="Bookings by status"
                  subtitle="All time"
                  table={{ columns: [{ key: 'label', header: 'Status' }, { key: 'value', header: 'Bookings', align: 'right' }], rows: statuses }}
                >
                  <BarList items={statuses} valueFormat={count} />
                </ChartCard>

                <ChartCard
                  title="Most booked services"
                  subtitle={`Last ${days} days`}
                  table={{
                    columns: [
                      { key: 'title', header: 'Service' },
                      { key: 'bookings', header: 'Bookings', align: 'right' },
                      { key: 'collected', header: 'Collected', align: 'right', render: (row) => rupees(row.collected) }
                    ],
                    rows: data.top_services
                  }}
                >
                  <BarList
                    items={data.top_services.map((row) => ({ key: row.title, label: row.title, value: row.bookings, collected: row.collected }))}
                    valueFormat={count}
                    detail={(item) => `${item.label}: ${count(item.value)} bookings, ${rupees(item.collected)} collected`}
                    empty="No bookings in this period."
                  />
                </ChartCard>

                <Card title="How people sign in" subtitle="Every account's latest method">
                  <SegmentBar parts={signIns} valueFormat={count} />
                </Card>

                <Card title="How customers paid" subtitle={`Paid bills, last ${days} days`}>
                  <SegmentBar
                    parts={data.money.methods.map((row) => ({
                      key: row.method, label: row.method === 'CASH' ? 'Cash to the partner' : 'Online (Razorpay)', value: row.amount
                    }))}
                    valueFormat={(value) => rupees(value, { compact: true })}
                    empty="No payments in this period."
                  />
                </Card>

                <Card title="Where bookings come from" subtitle="All time">
                  <SegmentBar
                    parts={data.sources.map((row) => ({
                      key: row.source, label: row.source === 'PHONE' ? 'Phone call (no smartphone)' : 'The app', value: row.bookings
                    }))}
                    valueFormat={count}
                  />
                </Card>

                <Card title="Partners right now">
                  <SegmentBar
                    parts={[
                      { key: 'online', label: 'Online', value: data.partners.online_now },
                      { key: 'offline', label: 'Offline', value: Math.max(data.partners.total - data.partners.online_now - data.partners.deactivated - data.partners.suspended, 0), color: MUTED_PART },
                      { key: 'suspended', label: 'Suspended', value: data.partners.suspended, color: '#ec835a' },
                      { key: 'deactivated', label: 'Deactivated', value: data.partners.deactivated, color: '#d03b3b' }
                    ]}
                    valueFormat={count}
                  />
                </Card>
              </div>

              <Activity items={data.activity} />
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
