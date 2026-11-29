import React, { useState } from 'react';
import { FileSpreadsheet, FileText, Printer } from 'lucide-react';
import { downloadFile } from '../api';
import { useResource } from '../hooks';
import { useStaff } from '../context';
import {
  Button, Card, DataTable, Field, FilterRow, Input, Loaded, Notice, PageHeader, PermissionNote,
  Segmented, useToast
} from '../ui';
import { bookingStatus, count, dateTime, payoutStatus, rupees, withdrawalStatus } from '../format';

const isoDay = (date) => date.toISOString().slice(0, 10);

const PRESETS = [
  { value: 'month', label: 'This month' },
  { value: '30', label: 'Last 30 days' },
  { value: '90', label: 'Last 90 days' },
  { value: 'year', label: 'This year' },
  { value: 'all', label: 'All time' }
];

const rangeFor = (preset) => {
  const today = new Date();

  if (preset === 'all') return { from: '', to: '' };
  if (preset === 'month') return { from: isoDay(new Date(today.getFullYear(), today.getMonth(), 1)), to: isoDay(today) };
  if (preset === 'year') return { from: isoDay(new Date(today.getFullYear(), 0, 1)), to: isoDay(today) };

  const start = new Date(today);
  start.setDate(start.getDate() - Number(preset) + 1);
  return { from: isoDay(start), to: isoDay(today) };
};

const SUMMARY_PERIODS = [
  { value: 7, label: '7 days' },
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' },
  { value: 365, label: '1 year' }
];

const Summary = ({ days }) => {
  const { profile } = useStaff();
  const overview = useResource('/admin/overview', { days });
  const finance = useResource('/admin/finance', { days });

  return (
    <Loaded resource={overview} label="Preparing the summary…">
      {(o) => (
        <Loaded resource={finance}>
          {(f) => (
            <article className="space-y-5 text-sm">
              <header className="flex items-start justify-between gap-4 border-b border-slate-200 pb-3">
                <div>
                  <p className="text-xl font-extrabold">GigEzee summary report</p>
                  <p className="text-slate-500">{`Last ${days} days · generated ${dateTime(o.generated_at)} by ${profile.name}`}</p>
                </div>
                <img src="/logo.svg" alt="" width="40" height="40" className="w-10 h-10" />
              </header>

              <section>
                <h3 className="font-bold mb-2">Money</h3>
                <table className="w-full tabular">
                  <tbody>
                    {[
                      ['Collected from customers', rupees(f.period.collected)],
                      ['Paid bills', count(f.period.payments)],
                      ['GigEzee revenue (trust fees + commission)', rupees(f.period.revenue)],
                      ['Trust fees', rupees(f.period.trust_fees)],
                      ['Commission', rupees(f.period.commissions)],
                      ["Partners' share", rupees(f.period.partner_share)],
                      ['GST collected', rupees(f.period.gst)],
                      ['Unpaid bills (now)', `${count(f.unpaid_bills.count)} · ${rupees(f.unpaid_bills.amount)}`],
                      ['Owed to partners (now)', rupees(f.balances.owed_to_partners)],
                      ['Owed by partners for cash jobs (now)', rupees(f.balances.owed_by_partners)]
                    ].map(([label, value]) => (
                      <tr key={label} className="border-b border-slate-100">
                        <td className="py-1.5">{label}</td>
                        <td className="py-1.5 text-right font-semibold">{value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              <section>
                <h3 className="font-bold mb-2">People and bookings</h3>
                <table className="w-full tabular">
                  <tbody>
                    {[
                      ['Customers (new in period)', `${count(o.customers.total)} (+${count(o.customers.new)})`],
                      ['Partners (verified · online at the time of the report)', `${count(o.partners.total)} (${count(o.partners.verified)} · ${count(o.partners.online_now)})`],
                      ['Bookings made in the period', count(o.bookings.period)],
                      ['Jobs under way (now)', count(o.bookings.active)],
                      ['Average rating', o.trust.average_rating ? `${o.trust.average_rating.toFixed(2)} from ${count(o.trust.reviews)} reviews` : '—'],
                      ['Open complaints (now)', `${count(o.trust.open_complaints)} (${count(o.trust.needs_review)} waiting for GigEzee)`],
                      ['Open emergencies (now)', count(o.trust.open_emergencies)],
                      ['AI photo diagnoses in the period', count(o.ai.period)]
                    ].map(([label, value]) => (
                      <tr key={label} className="border-b border-slate-100">
                        <td className="py-1.5">{label}</td>
                        <td className="py-1.5 text-right font-semibold">{value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              <section>
                <h3 className="font-bold mb-2">Bookings by status (all time)</h3>
                <DataTable
                  rows={Object.entries(o.bookings.by_status).map(([status, value]) => ({ status, value }))}
                  rowKey="status"
                  dense
                  columns={[
                    { key: 'status', header: 'Status', render: (row) => bookingStatus(row.status).label },
                    { key: 'value', header: 'Bookings', align: 'right', render: (row) => count(row.value) }
                  ]}
                />
              </section>

              <section>
                <h3 className="font-bold mb-2">Most booked services</h3>
                <DataTable
                  rows={o.top_services}
                  rowKey="title"
                  dense
                  empty="No bookings in this period."
                  columns={[
                    { key: 'title', header: 'Service' },
                    { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => count(row.bookings) },
                    { key: 'collected', header: 'Collected', align: 'right', render: (row) => rupees(row.collected) }
                  ]}
                />
              </section>

              <section className="grid sm:grid-cols-2 gap-4">
                <div>
                  <h3 className="font-bold mb-2">Partners&apos; shares by state</h3>
                  <DataTable
                    rows={f.payouts}
                    rowKey="status"
                    dense
                    empty="No paid jobs yet."
                    columns={[
                      { key: 'status', header: 'State', render: (row) => payoutStatus(row.status).label },
                      { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) }
                    ]}
                  />
                </div>
                <div>
                  <h3 className="font-bold mb-2">Withdrawals by state</h3>
                  <DataTable
                    rows={f.withdrawals}
                    rowKey="status"
                    dense
                    empty="No withdrawals yet."
                    columns={[
                      { key: 'status', header: 'State', render: (row) => withdrawalStatus(row.status).label },
                      { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) }
                    ]}
                  />
                </div>
              </section>

              <p className="text-xs text-slate-500">
                Figures come straight from GigEzee&apos;s database. Times are in your browser&apos;s time zone.
              </p>
            </article>
          )}
        </Loaded>
      )}
    </Loaded>
  );
};

export default function Reports({ section }) {
  const toast = useToast();
  const { can } = useStaff();
  const reports = useResource('/admin/reports');
  const [preset, setPreset] = useState('30');
  const [range, setRange] = useState(rangeFor('30'));
  const [busy, setBusy] = useState('');
  const [summaryDays, setSummaryDays] = useState(30);

  const choosePreset = (value) => {
    setPreset(value);
    setRange(rangeFor(value));
  };

  const download = async (report, format) => {
    setBusy(`${report.kind}-${format}`);

    try {
      const rows = await downloadFile(
        `/admin/reports/${report.kind}`,
        { format, from: range.from, to: range.to },
        `gigezee-${report.kind}.${format}`
      );
      toast(`${report.title} downloaded${rows !== null ? ` (${count(rows)} rows)` : ''}.`, 'good');
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setBusy('');
    }
  };

  return (
    <>
      <div className="no-print">
        <PageHeader
          number={section.number}
          title={section.title}
          description="Download any part of GigEzee's data as CSV or Excel, or print a summary (choose Save as PDF in the print window). Every download is recorded in the audit trail."
        />

        <Card title="Download data" subtitle="CSV opens in any spreadsheet; Excel gives a ready-formatted workbook. Times are UTC.">
          <FilterRow>
            <Segmented label="Period" options={PRESETS} value={preset} onChange={choosePreset} />
            <Field label="From" className="w-40">
              <Input type="date" value={range.from} onChange={(event) => { setPreset(''); setRange((previous) => ({ ...previous, from: event.target.value })); }} />
            </Field>
            <Field label="To" className="w-40">
              <Input type="date" value={range.to} onChange={(event) => { setPreset(''); setRange((previous) => ({ ...previous, to: event.target.value })); }} />
            </Field>
          </FilterRow>

          {!can('export') && (
            <Notice tone="neutral" className="mb-3">Your role can&apos;t download reports. Owners, admins and finance staff can.</Notice>
          )}

          <Loaded resource={reports}>
            {(data) => (
              <>
                <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
                  {data.items.map((report) => (
                    <div key={report.kind} className="rounded-2xl border border-slate-200 p-4 flex flex-col">
                      <p className="font-bold text-[#0b1c30]">{report.title}</p>
                      <p className="text-xs text-slate-500 mt-1 flex-1">{report.description}</p>
                      {report.allowed ? (
                        <div className="flex gap-2 mt-3">
                          <Button size="sm" icon={FileText} loading={busy === `${report.kind}-csv`} disabled={Boolean(busy)} onClick={() => download(report, 'csv')}>CSV</Button>
                          <Button size="sm" icon={FileSpreadsheet} loading={busy === `${report.kind}-xlsx`} disabled={Boolean(busy)} onClick={() => download(report, 'xlsx')}>Excel</Button>
                        </div>
                      ) : <div className="mt-3"><PermissionNote>Not for your role</PermissionNote></div>}
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-500 mt-3">{`Each download holds up to ${count(data.max_rows)} rows, newest first.`}</p>
              </>
            )}
          </Loaded>
        </Card>
      </div>

      <Card
        title="Summary report (PDF)"
        subtitle="The headline numbers on one page. Print it, or choose Save as PDF."
        className="mt-4"
        actions={(
          <>
            <Segmented label="Summary period" options={SUMMARY_PERIODS} value={summaryDays} onChange={setSummaryDays} />
            <Button variant="primary" icon={Printer} onClick={() => window.print()}>Print / save as PDF</Button>
          </>
        )}
      >
        <Summary days={summaryDays} />
      </Card>
    </>
  );
}
