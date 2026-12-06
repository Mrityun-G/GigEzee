import React, { useState } from 'react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import {
  Badge, Card, Chip, DataTable, FilterRow, Input, JsonView, Loaded, Modal, PageHeader, Pagination, SearchInput, Select
} from '../ui';
import { dateTime } from '../format';

// What each event means, in staff's words (backend/app/security_events.py)
const EVENT_LABELS = {
  'payment.signature_invalid': 'Forged payment confirmation',
  'payment.amount_mismatch': 'Payment amount didn\'t match the bill',
  'payment.order_mismatch': 'Payment against another booking\'s order',
  'payment.cash_bill_mismatch': 'Cash bill differed from the server\'s bill',
  'webhook.signature_invalid': 'Forged payment webhook',
  'admin.login_failed': 'Admin sign-in refused',
  'admin.login_new_address': 'Admin sign-in from a new address',
  'admin.mfa_failed': 'Wrong two-step code',
  'admin.mfa_enabled': 'Two-step verification turned on',
  'admin.mfa_disabled': 'Two-step verification turned off',
  'admin.mfa_reset': 'Two-step verification reset',
  'otp.locked': 'Booking code locked after wrong guesses',
  'booking.rate_exceeded': 'Too many bookings in an hour',
  'rate_limit.exceeded': 'Rate limit reached',
  'request.too_large': 'Oversized request refused',
  'access.denied_burst': 'Burst of refused requests (probing)',
  'auth.rejected_burst': 'Burst of rejected sign-in tokens'
};

const SEVERITY_TONE = { critical: 'critical', warning: 'warning', info: 'neutral' };

const label = (type) => EVENT_LABELS[type] || type;

export default function SecurityEvents({ section }) {
  const [details, setDetails] = useState(null);
  const [filters, setFilter] = usePagedFilters({ event_type: '', severity: '', q: '', date_from: '', date_to: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/security/events', {
    event_type: filters.event_type, severity: filters.severity, q,
    date_from: filters.date_from, date_to: filters.date_to, page: filters.page, page_size: 50
  }, { poll: 60000 });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Things the server refused that look like an attack or abuse: forged payments and webhooks, refused or new-address admin sign-ins, wrong two-step codes, locked booking codes, booking floods, rate limits and bursts of refused requests. Nothing here bans anyone; review and act on what matters. Passwords, tokens and codes are never stored."
      />

      <Loaded resource={resource}>
        {(data) => (
          <>
            {data.last_24h?.length > 0 && (
              <Card title="Last 24 hours" className="mb-4">
                <div className="flex flex-wrap gap-2">
                  {data.last_24h.map((item) => (
                    <Chip
                      key={`${item.event_type}:${item.severity}`}
                      active={filters.event_type === item.event_type}
                      count={item.count}
                      onClick={() => setFilter('event_type', filters.event_type === item.event_type ? '' : item.event_type)}
                    >
                      <span className={item.severity === 'critical' ? 'text-[#9b2020] font-semibold' : undefined}>{label(item.event_type)}</span>
                    </Chip>
                  ))}
                </div>
              </Card>
            )}

            <FilterRow>
              <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Address, email, path or request id" className="w-72" />
              <Select value={filters.severity} onChange={(event) => setFilter('severity', event.target.value)} className="w-auto" aria-label="Severity">
                <option value="">Every severity</option>
                <option value="critical">Critical</option>
                <option value="warning">Warning</option>
                <option value="info">Info</option>
              </Select>
              <Select value={filters.event_type} onChange={(event) => setFilter('event_type', event.target.value)} className="w-auto" aria-label="Event">
                <option value="">Every event</option>
                {Object.entries(EVENT_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              </Select>
              <Input type="date" value={filters.date_from} onChange={(event) => setFilter('date_from', event.target.value)} className="w-auto" aria-label="From" />
              <Input type="date" value={filters.date_to} onChange={(event) => setFilter('date_to', event.target.value)} className="w-auto" aria-label="To" />
            </FilterRow>

            <Card>
              <DataTable
                dense
                rows={data.items}
                onRowClick={(row) => setDetails(row)}
                empty="Nothing recorded for these filters."
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                  { key: 'severity', header: 'Severity', render: (row) => <Badge tone={SEVERITY_TONE[row.severity] || 'neutral'}>{row.severity}</Badge> },
                  {
                    key: 'event', header: 'Event', render: (row) => (
                      <div>
                        <p className="text-sm font-semibold">{label(row.event_type)}</p>
                        <p className="text-xs text-slate-500">{row.summary}</p>
                      </div>
                    )
                  },
                  { key: 'who', header: 'Account', render: (row) => <span className="text-xs">{row.email || (row.user_id ? String(row.user_id).slice(0, 8) : '—')}</span> },
                  { key: 'where', header: 'Request', render: (row) => <span className="font-mono text-[11px] text-slate-500">{row.method ? `${row.method} ${row.path}` : (row.path || '—')}</span> },
                  { key: 'ip', header: 'From', render: (row) => <span className="font-mono text-[11px] text-slate-500">{row.ip_address || '—'}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </Card>
          </>
        )}
      </Loaded>

      <Modal open={Boolean(details)} onClose={() => setDetails(null)} title={details ? label(details.event_type) : ''} width={640}>
        {details && (
          <>
            <p className="text-sm mb-2">{details.summary}</p>
            <p className="text-xs text-slate-500 mb-3">
              {`${dateTime(details.created_at)} · ${details.ip_address || 'no address'} · request ${details.request_id || '—'}`}
            </p>
            <JsonView value={details.details || {}} />
          </>
        )}
      </Modal>
    </>
  );
}
