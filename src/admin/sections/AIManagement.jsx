import React from 'react';
import { Cpu, ShieldAlert, Sparkles } from 'lucide-react';
import { mediaUrl } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect } from '../context';
import { BarList, ChartCard, LineChart } from '../charts';
import {
  Badge, Card, DataTable, FilterRow, Loaded, Notice, PageHeader, Pagination, SearchInput, Select,
  StatTile, StatusBadge
} from '../ui';
import { count, dateTime, dayLabel, percent, sentence, urgencyLabel } from '../format';

const LANGUAGES = { en: 'English', ta: 'Tamil', kn: 'Kannada' };

export default function AIManagement({ section }) {
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ service: '', urgency: '', booked: '', safety: '', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/ai', {
    service: filters.service, urgency: filters.urgency, booked: filters.booked, safety: filters.safety,
    q, page: filters.page, page_size: 25
  });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="GigEzee AI reads a customer's photo of a problem and suggests the service and what a partner should check. See what it predicted, how often that led to a booking, and every answer it gave."
      />

      <Loaded resource={resource} label="Loading AI activity…">
        {(data) => {
          const { stats, model } = data;
          const services = stats.by_service.map((row) => ({ key: row.value, label: row.value === 'none' ? 'No service matched' : row.value, value: row.count }));

          return (
            <div className="space-y-4">
              <Card>
                <div className="flex flex-wrap items-center gap-4">
                  <span className="w-11 h-11 rounded-2xl bg-[#e8f0fb] text-[#1c5cab] flex items-center justify-center">
                    <Cpu size={20} aria-hidden="true" />
                  </span>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-slate-500">Model</p>
                    <p className="text-lg font-extrabold font-mono">{model.name}</p>
                  </div>
                  {model.status === 'live' && <Badge tone="good">Live: reading real photos</Badge>}
                  {model.status === 'canned answers' && <Badge tone="warning">Canned test answers</Badge>}
                  {model.status === 'off' && <Badge tone="neutral">Switched off</Badge>}
                </div>
                {model.status === 'canned answers' && (
                  <Notice tone="warning" className="mt-3">
                    GIGEZEE_FAKE_AI is on and neither COHERE_API_KEY nor ANTHROPIC_API_KEY is set, so customers get fixed answers and no photo is really analysed. Rows marked “Canned” below came from it.
                  </Notice>
                )}
                {model.status === 'off' && (
                  <Notice tone="info" className="mt-3">
                    Neither COHERE_API_KEY nor ANTHROPIC_API_KEY is set, so the app hides the camera diagnosis and customers pick a service themselves.
                  </Notice>
                )}
              </Card>

              <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                <StatTile icon={Sparkles} label="Photos read" value={count(stats.total)} />
                <StatTile label="Led to a booking" value={count(stats.booked)} sub={`${percent(stats.conversion_rate)} of photos`} />
                <StatTile icon={ShieldAlert} label="Safety warnings" value={count(stats.safety_warnings)} />
                <StatTile label="No service matched" value={count(stats.no_service_matched)} />
                <StatTile label="Canned answers" value={count(stats.fake_answers)} tone={stats.fake_answers ? 'serious' : undefined} />
              </div>

              <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
                <ChartCard
                  title="Photos per day, and how many were booked"
                  subtitle="Last 30 days"
                  table={{
                    columns: [
                      { key: 'date', header: 'Day', render: (row) => dayLabel(row.date) },
                      { key: 'diagnoses', header: 'Photos', align: 'right' },
                      { key: 'booked', header: 'Booked', align: 'right' }
                    ],
                    rows: stats.per_day
                  }}
                >
                  <LineChart
                    data={stats.per_day}
                    series={[{ key: 'diagnoses', label: 'Photos read' }, { key: 'booked', label: 'Booked' }]}
                    integers
                    valueFormat={count}
                  />
                </ChartCard>

                <ChartCard
                  title="What it suggested"
                  table={{ columns: [{ key: 'label', header: 'Service' }, { key: 'value', header: 'Photos', align: 'right' }], rows: services }}
                >
                  <BarList items={services} valueFormat={count} onSelect={(item) => setFilter('service', item.key)} />
                </ChartCard>
              </div>

              <div className="grid md:grid-cols-2 gap-4">
                <Card title="How urgent it said the problems were">
                  <BarList items={stats.by_urgency.map((row) => ({ key: row.value, label: urgencyLabel(row.value).label, value: row.count }))}
                    valueFormat={count} onSelect={(item) => setFilter('urgency', item.key === 'none' ? '' : item.key)} />
                </Card>
                <Card title="Language of the answer">
                  <BarList items={stats.by_language.map((row) => ({ key: row.value, label: LANGUAGES[row.value] || row.value, value: row.count }))} valueFormat={count} />
                </Card>
              </div>

              <div>
                <FilterRow>
                  <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="What customers said" className="w-64" />
                  <Select value={filters.service} onChange={(event) => setFilter('service', event.target.value)} className="w-auto" aria-label="Suggested service">
                    <option value="">Any suggestion</option>
                    {services.map((row) => <option key={row.key} value={row.key}>{row.label}</option>)}
                  </Select>
                  <Select value={filters.urgency} onChange={(event) => setFilter('urgency', event.target.value)} className="w-auto" aria-label="Urgency">
                    <option value="">Any urgency</option>
                    <option value="routine">Routine</option>
                    <option value="soon">Soon</option>
                    <option value="urgent">Urgent</option>
                  </Select>
                  <Select value={filters.booked} onChange={(event) => setFilter('booked', event.target.value)} className="w-auto" aria-label="Booked">
                    <option value="">Booked or not</option>
                    <option value="true">Led to a booking</option>
                    <option value="false">No booking</option>
                  </Select>
                  <Select value={filters.safety} onChange={(event) => setFilter('safety', event.target.value)} className="w-auto" aria-label="Safety warning">
                    <option value="">Any</option>
                    <option value="true">With a safety warning</option>
                  </Select>
                </FilterRow>

                <Card title="AI log" subtitle="Every photo and what GigEzee AI said about it">
                  <DataTable
                    rows={data.items}
                    onRowClick={(row) => inspect('diagnosis', row.id)}
                    empty="No photo diagnoses match these filters."
                    columns={[
                      { key: 'photo', header: 'Photo', render: (row) => <img src={mediaUrl(row.photo_path)} alt="" className="w-12 h-12 rounded-[10px] object-cover bg-slate-100" loading="lazy" /> },
                      { key: 'when', header: 'When', render: (row) => <span className="whitespace-nowrap">{dateTime(row.created_at)}</span> },
                      { key: 'member', header: 'Customer', render: (row) => row.member?.name || '—' },
                      { key: 'note', header: 'They said', render: (row) => <span className="text-xs block max-w-[220px] truncate" title={row.member_note || ''}>{row.member_note || '—'}</span> },
                      {
                        key: 'suggested', header: 'Suggested', render: (row) => (
                          <div>
                            <p className="font-semibold text-sm">{row.service_title || 'No service matched'}</p>
                            <p className="text-xs text-slate-500">{row.appliance || ''}</p>
                          </div>
                        )
                      },
                      { key: 'urgency', header: 'Urgency', render: (row) => <StatusBadge value={row.urgency} table={urgencyLabel} /> },
                      { key: 'confidence', header: 'Confidence', render: (row) => sentence(row.confidence) },
                      { key: 'booked', header: 'Booked', render: (row) => (row.booking ? <Badge tone="good">Booked</Badge> : <span className="text-xs text-slate-500">No</span>) },
                      {
                        key: 'flags', header: '', render: (row) => (
                          <div className="flex flex-col gap-1 items-start">
                            {row.has_safety_warning && <Badge tone="critical">Safety warning</Badge>}
                            {row.fake && <Badge tone="warning">Canned</Badge>}
                          </div>
                        )
                      }
                    ]}
                  />
                  <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
                </Card>
              </div>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
