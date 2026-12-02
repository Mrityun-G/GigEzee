import React from 'react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute } from '../context';
import {
  Card, Chip, DataTable, Field, FilterRow, Input, Loaded, Notice, PageHeader, Pagination, SearchInput, Select,
  StatTile, StatusBadge
} from '../ui';
import { ExportButtons } from './Payments';
import { count, dateTime, otpOutcome, sentence, shortId } from '../format';

const OUTCOMES = ['ISSUED', 'SUCCESS', 'WRONG_CODE', 'EXPIRED', 'LOCKED', 'RATE_LIMITED', 'OVERRIDE'];

export default function OtpLogs({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({
    outcome: route.query.outcome || '', stage: '', actor_role: '', booking_id: route.query.booking || '', q: '', from: '', to: ''
  });
  const q = useDebounced(filters.q);
  const bookingId = useDebounced(filters.booking_id);
  const resource = useResource('/admin/verification/attempts', {
    outcome: filters.outcome, stage: filters.stage, actor_role: filters.actor_role, booking_id: bookingId,
    q, from: filters.from, to: filters.to, page: filters.page, page_size: 50
  });

  const recent = resource.data?.last_30_days || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every arrival and completion code issued, every attempt to use one, and every staff override. Codes themselves are never stored, logged or shown: only their salted hash exists, and only until it is used."
        actions={<ExportButtons kind="verification" from={filters.from} to={filters.to} />}
      />

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        <StatTile label="Codes sent (30 days)" value={count(recent.ISSUED)} />
        <StatTile label="Verified (30 days)" value={count(recent.SUCCESS)} />
        <StatTile label="Wrong tries (30 days)" value={count(recent.WRONG_CODE)} tone={recent.WRONG_CODE > 20 ? 'serious' : undefined}
          onClick={() => setFilter('outcome', 'WRONG_CODE')} />
        <StatTile label="Locked codes" value={count(resource.data?.locked_codes)} tone={resource.data?.locked_codes ? 'serious' : undefined}
          onClick={() => setFilter('outcome', 'LOCKED')} />
        <StatTile label="Staff overrides" value={count(resource.data?.overrides)} onClick={() => setFilter('outcome', 'OVERRIDE')} />
      </div>

      <Notice tone="info" className="mb-4">
        Many wrong tries by one partner on one job, or many locked codes, can mean someone is guessing. Open the booking to see its full record.
      </Notice>

      <FilterRow>
        <Chip active={!filters.outcome} onClick={() => setFilter('outcome', '')}>Every outcome</Chip>
        {OUTCOMES.map((outcome) => (
          <Chip key={outcome} active={filters.outcome === outcome} onClick={() => setFilter('outcome', outcome)}>{otpOutcome(outcome).label}</Chip>
        ))}
      </FilterRow>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Name, phone, email, IP or service" className="w-72" />
        <Input value={filters.booking_id} onChange={(event) => setFilter('booking_id', event.target.value)} placeholder="Booking or order ID" className="w-56" aria-label="Booking" />
        <Select value={filters.stage} onChange={(event) => setFilter('stage', event.target.value)} className="w-auto" aria-label="Stage">
          <option value="">Both stages</option>
          <option value="ARRIVAL">Arrival</option>
          <option value="COMPLETION">Completion</option>
        </Select>
        <Select value={filters.actor_role} onChange={(event) => setFilter('actor_role', event.target.value)} className="w-auto" aria-label="By">
          <option value="">Anyone</option>
          <option value="PARTNER">Partners</option>
          <option value="CUSTOMER">Customers</option>
          <option value="ADMIN">Staff</option>
        </Select>
        <Field label="From" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
        <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                dense
                rows={data.items}
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No attempts match."
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                  { key: 'booking', header: 'Booking', render: (row) => <div><p className="text-sm">{row.service}</p><p className="text-[11px] font-mono text-slate-500">{shortId(row.booking_id)}</p></div> },
                  { key: 'stage', header: 'Stage', render: (row) => sentence(row.stage) },
                  { key: 'action', header: 'Action', render: (row) => sentence(row.action) },
                  { key: 'outcome', header: 'Outcome', render: (row) => <StatusBadge value={row.outcome} table={otpOutcome} /> },
                  { key: 'by', header: 'By', render: (row) => row.actor_email || (row.actor ? `${row.actor.name} (${sentence(row.actor_role)})` : sentence(row.actor_role)) },
                  { key: 'ip', header: 'IP', render: (row) => <span className="font-mono text-[11px] text-slate-500">{row.ip_address || '—'}</span> },
                  { key: 'detail', header: 'Detail', render: (row) => <span className="text-xs text-slate-600">{row.detail || '—'}</span> }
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
