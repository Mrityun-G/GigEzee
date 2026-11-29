import React, { useState } from 'react';
import { Gift, Repeat, Ticket, Users } from 'lucide-react';
import { useResource } from '../hooks';
import { useInspect } from '../context';
import { BarList, ChartCard, LineChart, SegmentBar } from '../charts';
import {
  Badge, Card, DataTable, Loaded, PageHeader, PersonCell, Segmented, StatTile
} from '../ui';
import { RELATIONS, count, dateOnly, dayLabel, percent, rupees } from '../format';

const PERIODS = [
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' },
  { value: 365, label: '1 year' }
];

const LANGUAGES = { en: 'English', ta: 'Tamil', kn: 'Kannada' };

const PROGRAM_ICONS = { coupons: Ticket, referrals: Users, rewards: Gift };

export default function Marketing({ section }) {
  const inspect = useInspect();
  const [days, setDays] = useState(90);
  const resource = useResource('/admin/marketing', { days });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Who is joining, who comes back, and who books for family. Coupons, referrals and rewards aren't part of GigEzee yet; see the end of this page."
        actions={<Segmented label="Period" options={PERIODS} value={days} onChange={setDays} />}
      />

      <Loaded resource={resource}>
        {(data) => (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
              <StatTile icon={Users} label="Customers" value={count(data.customers)} />
              <StatTile label="Booked at least once" value={count(data.booked_customers)} />
              <StatTile label="Signed up, never booked" value={count(data.never_booked)} sub="Worth a nudge" />
              <StatTile icon={Repeat} label="Came back" value={count(data.repeat_customers)} sub={`${percent(data.repeat_rate)} of customers with a finished job`} />
              <StatTile label="Loyal (5+ jobs)" value={count(data.loyal_customers)} />
              <StatTile label="Notifications off" value={count(data.notifications_off)} sub="Can't be reached in the app" />
            </div>

            <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
              <ChartCard
                title="New sign-ups per week"
                subtitle={`Last ${days} days`}
                table={{
                  columns: [
                    { key: 'week', header: 'Week of', render: (row) => dayLabel(row.week) },
                    { key: 'customers', header: 'Customers', align: 'right' },
                    { key: 'partners', header: 'Partners', align: 'right' }
                  ],
                  rows: data.signups_by_week
                }}
              >
                <LineChart
                  data={data.signups_by_week}
                  xKey="week"
                  series={[{ key: 'customers', label: 'Customers' }, { key: 'partners', label: 'Partners' }]}
                  integers
                  valueFormat={count}
                />
              </ChartCard>

              <div className="space-y-4">
                <Card title="Where bookings come from">
                  <SegmentBar
                    parts={data.sources.map((row) => ({ key: row.source, label: row.source === 'PHONE' ? 'Phone call' : 'The app', value: row.bookings }))}
                    valueFormat={count}
                  />
                </Card>
                <Card title="App language">
                  <SegmentBar
                    parts={data.languages.map((row) => ({ key: row.language, label: LANGUAGES[row.language] || row.language, value: row.users }))}
                    valueFormat={count}
                  />
                </Card>
              </div>
            </div>

            <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
              <Card title="Best customers" subtitle="By what they've paid, all time">
                <DataTable
                  rows={data.top_customers}
                  onRowClick={(row) => inspect('user', row.id)}
                  empty="No customers have booked yet."
                  columns={[
                    { key: 'name', header: 'Customer', render: (row) => <PersonCell name={row.name} sub={row.email} /> },
                    { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => count(row.bookings) },
                    { key: 'spent', header: 'Paid', align: 'right', render: (row) => rupees(row.spent) },
                    { key: 'last', header: 'Last booked', render: (row) => dateOnly(row.last_booking_at) }
                  ]}
                />
              </Card>

              <ChartCard
                title="Booked for someone else"
                subtitle="Bookings for family, friends and guests"
                table={{
                  columns: [
                    { key: 'relation', header: 'For', render: (row) => RELATIONS[row.relation] || row.relation },
                    { key: 'bookings', header: 'Bookings', align: 'right' }
                  ],
                  rows: data.booked_for
                }}
              >
                <BarList
                  items={data.booked_for.map((row) => ({ key: row.relation, label: RELATIONS[row.relation] || row.relation, value: row.bookings }))}
                  valueFormat={count}
                  empty="Every booking so far was for the customer themselves."
                />
              </ChartCard>
            </div>

            <Card title="Coupons, referrals and rewards" subtitle="What the README describes but GigEzee doesn't have yet">
              <div className="grid md:grid-cols-3 gap-3">
                {data.programs.map((program) => {
                  const Icon = PROGRAM_ICONS[program.key] || Gift;

                  return (
                    <div key={program.key} className="rounded-2xl border border-dashed border-slate-300 p-4">
                      <div className="flex items-center gap-2">
                        <Icon size={18} className="text-slate-400" aria-hidden="true" />
                        <p className="font-bold text-[#0b1c30]">{program.title}</p>
                      </div>
                      <Badge tone="neutral" className="mt-2">Not built yet</Badge>
                      <p className="text-sm text-slate-600 mt-2">{program.note}</p>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>
        )}
      </Loaded>
    </>
  );
}
