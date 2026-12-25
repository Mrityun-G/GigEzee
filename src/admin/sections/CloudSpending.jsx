import React from 'react';
import { CalendarClock, ExternalLink, IndianRupee, PiggyBank, RefreshCw, Wallet } from 'lucide-react';
import { useResource } from '../hooks';
import { Button, Card, DataTable, Loaded, Notice, PageHeader, StatTile } from '../ui';
import { BarList, ChartCard, StackedColumns } from '../charts';
import { count, dateOnly, dayLabel, percent, rupees, timeAgo } from '../format';

const CONSOLE = 'https://console.cloud.google.com/billing';
const SETUP = 'https://github.com/Mrityun-G/GigEzee/blob/main/docs/DEPLOY-GOOGLE-CLOUD.md#10-spending-in-the-admin-portal';

const wholeRupees = (value) => rupees(value, { whole: true });

const monthLabel = (month) => new Date(`${month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });

const nextDay = (day) => {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
};

const ConsoleLink = () => (
  <a href={CONSOLE} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-semibold text-[#1c5cab] hover:underline">
    Open Google Cloud billing
    <ExternalLink size={13} aria-hidden="true" />
  </a>
);

const SetupLink = () => (
  <a href={SETUP} target="_blank" rel="noreferrer" className="font-semibold underline">see the steps</a>
);

const Pending = ({ data }) => (
  <div className="space-y-4">
    {data.status === 'waiting' ? (
      <Notice tone="info" title="Waiting for Google's first figures">
        Google starts sending costs a few hours after the billing export is switched on. Older costs can take up to 5 days to arrive.
        If the export isn&apos;t switched on yet, do that first: <SetupLink />.
      </Notice>
    ) : (
      <Notice tone="warning" title="Not connected to Google billing yet">
        This is a one-time setup in Google Cloud: <SetupLink />.
      </Notice>
    )}
    <div className="grid grid-cols-2 gap-3 max-w-2xl">
      <StatTile icon={Wallet} label="Free trial credit" value={rupees(data.credit_total)} sub="In total, used or not" />
      <StatTile icon={CalendarClock} label="Trial time left" value={`${count(data.days_left)} days`} sub={`Ends ${dateOnly(data.trial_ends)}`} />
    </div>
    <ConsoleLink />
  </div>
);

const Figures = ({ data }) => {
  const share = Math.min((data.credit_used / data.credit_total) * 100, 100);
  const runningOut = share >= 80;

  return (
    <div className="space-y-4">
      {/* The first day can hold no costs, so a day's gap is normal */}
      {data.first_day > nextDay(data.trial_started) && (
        <Notice tone="warning" title="Some earlier costs are missing">
          {`Google's figures start on ${dateOnly(data.first_day)}, but the trial began on ${dateOnly(data.trial_started)}. More credit is used than shown here. Google can take 5 days to add older costs.`}
        </Notice>
      )}

      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        <StatTile icon={Wallet} label="Credit used" value={wholeRupees(data.credit_used)} sub={`of ${rupees(data.credit_total)}`} />
        <StatTile icon={PiggyBank} label="Credit left" value={wholeRupees(data.credit_left)} sub={`${percent(100 - share)} of the free trial`} tone={runningOut ? 'serious' : undefined} />
        <StatTile icon={CalendarClock} label="Trial time left" value={`${count(data.days_left)} days`} sub={`Ends ${dateOnly(data.trial_ends)}`} tone={data.days_left <= 14 ? 'serious' : undefined} />
        <StatTile icon={IndianRupee} label="Cost this month" value={wholeRupees(data.month_cost)} sub="Before trial credit" />
      </div>

      <Card title="Free trial credit" subtitle="Unused credit is lost when the trial ends. Upgrade the Google Cloud account before then, or the app and its database stop.">
        <div className="h-3 w-full rounded-full bg-[#d6e5f8] overflow-hidden" role="meter" aria-label="Free trial credit used"
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share)}>
          <div className="h-full rounded-full" style={{ width: `${share}%`, background: runningOut ? '#ec835a' : 'var(--series-1)' }} />
        </div>
        <p className="text-sm text-slate-600 mt-2">{`${percent(share, 1)} used`}</p>
      </Card>

      <div className="grid xl:grid-cols-2 gap-4">
        <ChartCard
          title="Cost each day"
          subtitle="Last 30 days, before trial credit. The latest day or two can still go up."
          table={{
            columns: [
              { key: 'date', header: 'Day', render: (row) => dateOnly(row.date) },
              { key: 'cost', header: 'Cost', align: 'right', render: (row) => rupees(row.cost) }
            ],
            rows: [...data.days].reverse(),
            rowKey: 'date'
          }}
        >
          <StackedColumns data={data.days} series={[{ key: 'cost', label: 'Cost' }]} valueFormat={rupees} axisFormat={rupees} xFormat={dayLabel} label="Google Cloud cost each day" />
        </ChartCard>

        <Card title="What it is spent on" subtitle="This month, by Google service">
          <BarList items={data.services.map((item) => ({ label: item.service, value: item.cost }))} valueFormat={rupees} empty="No costs this month yet." />
        </Card>
      </div>

      <Card title="Cost each month" subtitle="Before trial credit">
        <DataTable
          dense
          rowKey="month"
          columns={[
            { key: 'month', header: 'Month', render: (row) => monthLabel(row.month) },
            { key: 'cost', header: 'Cost', align: 'right', render: (row) => rupees(row.cost) }
          ]}
          rows={data.months}
        />
      </Card>

      <p className="text-xs text-slate-500">
        {`Google last added costs ${timeAgo(data.updated_at)}. It runs up to a day behind, so its own page can show a little more. `}
        <ConsoleLink />
      </p>
    </div>
  );
};

export default function CloudSpending({ section }) {
  const resource = useResource('/admin/cloud-spending', null, { followChanges: false });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="How much Google Cloud costs to run GigEzee, and how much of the free trial credit is used."
        actions={<Button icon={RefreshCw} loading={resource.refreshing} onClick={resource.reload}>Refresh</Button>}
      />
      <Loaded resource={resource} label="Asking Google…">
        {(data) => (data.status === 'ready' ? <Figures data={data} /> : <Pending data={data} />)}
      </Loaded>
    </>
  );
}
