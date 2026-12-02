import React, { useState } from 'react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute } from '../context';
import {
  Badge, Card, DataTable, FilterRow, Input, JsonView, Loaded, Modal, PageHeader, Pagination, SearchInput, Select
} from '../ui';
import { ExportButtons } from './Payments';
import { dateTime } from '../format';

const INSPECTABLE = { user: 'user', partner: 'partner', booking: 'booking', emergency: 'emergency' };

export default function AuditLogs({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const [details, setDetails] = useState(null);
  const [filters, setFilter] = usePagedFilters({
    staff: route.query.staff || '', action: route.query.action || '', target_type: '', target_id: '', q: ''
  });
  const q = useDebounced(filters.q);
  const staff = useDebounced(filters.staff);
  const targetId = useDebounced(filters.target_id);
  const resource = useResource('/admin/audit', {
    staff, action: filters.action, target_type: filters.target_type, target_id: targetId, q, page: filters.page, page_size: 50
  });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Everything staff changed, and every time they opened personal data: ID documents, evidence, bank numbers, chats, raw tables and exports. Entries are written in the same transaction as the change, so a change can't happen without its record."
        actions={<ExportButtons kind="audit" />}
      />

      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Words in the summary" className="w-64" />
        <Input value={filters.staff} onChange={(event) => setFilter('staff', event.target.value)} placeholder="Staff email" className="w-56" aria-label="Staff email" />
        <Select value={filters.action} onChange={(event) => setFilter('action', event.target.value)} className="w-auto" aria-label="Action">
          <option value="">Every action</option>
          {(resource.data?.actions || []).map((action) => <option key={action} value={action}>{action}</option>)}
        </Select>
        <Select value={filters.target_type} onChange={(event) => setFilter('target_type', event.target.value)} className="w-auto" aria-label="Done to">
          <option value="">Done to anything</option>
          {['booking', 'user', 'partner', 'refund', 'withdrawal', 'evidence', 'complaint', 'ledger', 'settings', 'staff', 'role', 'report'].map((type) => (
            <option key={type} value={type}>{type}</option>
          ))}
        </Select>
        <Input value={filters.target_id} onChange={(event) => setFilter('target_id', event.target.value)} placeholder="Record ID" className="w-56" aria-label="Record ID" />
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                dense
                rows={data.items}
                onRowClick={(row) => setDetails(row)}
                empty="Nothing recorded for these filters."
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                  { key: 'who', header: 'Staff', render: (row) => <div><p className="text-sm">{row.staff_email}</p><Badge tone="brand" icon={null}>{row.staff_role_label || row.staff_role || '—'}</Badge></div> },
                  { key: 'action', header: 'Action', render: (row) => <span className="font-mono text-xs">{row.action}</span> },
                  { key: 'summary', header: 'What happened', render: (row) => <span className="text-sm">{row.summary}</span> },
                  {
                    key: 'target', header: 'Record', render: (row) => (row.target_id && INSPECTABLE[row.target_type] ? (
                      <button type="button" className="text-xs text-[#1c5cab] font-semibold hover:underline"
                        onClick={(event) => { event.stopPropagation(); inspect(INSPECTABLE[row.target_type], row.target_id); }}>
                        {`${row.target_type} ${row.target_id.slice(0, 8)}`}
                      </button>
                    ) : <span className="text-xs text-slate-500">{row.target_type || '—'}</span>)
                  },
                  { key: 'ip', header: 'From', render: (row) => <span className="font-mono text-[11px] text-slate-500">{row.ip_address || '—'}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>

      <Modal open={Boolean(details)} onClose={() => setDetails(null)} title={details?.action || ''} width={640}>
        {details && (
          <>
            <p className="text-sm mb-2">{details.summary}</p>
            <p className="text-xs text-slate-500 mb-3">{`${details.staff_email} · ${dateTime(details.created_at)} · ${details.ip_address || 'no address'}`}</p>
            <JsonView value={details.details || {}} />
          </>
        )}
      </Modal>
    </>
  );
}
