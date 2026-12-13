import React, { useState } from 'react';
import { BadgeCheck, Radio, Star, UserPlus } from 'lucide-react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import AddPartnerDialog from './AddPartnerDialog';
import {
  Badge, Button, Card, Chip, DataTable, FilterRow, Loaded, PageHeader, Pagination, PersonCell, SearchInput,
  Select, StatusBadge
} from '../ui';
import {
  count, partnerStatus, percent, rupees, sentence, timeAgo, verificationStatus
} from '../format';

const VERIFICATION_OPTIONS = [
  ['', 'Any ID check'],
  ['UNDER_REVIEW', 'ID waiting for review'],
  ['VERIFIED', 'ID verified'],
  ['REJECTED', 'ID rejected'],
  ['NOT_SUBMITTED', 'ID not submitted']
];

const POLICE_OPTIONS = [
  ['', 'Any police check'],
  ['UNDER_REVIEW', 'Police certificate waiting'],
  ['VERIFIED', 'Police verified'],
  ['REJECTED', 'Police rejected'],
  ['NOT_SUBMITTED', 'No police certificate']
];

export default function Partners({ section }) {
  const route = useRoute();
  const inspect = useInspect();
  const { can } = useStaff();
  const [adding, setAdding] = useState(false);
  const services = useResource('/admin/services');
  const [filters, setFilter] = usePagedFilters({
    q: '',
    verification: route.query.verification || '',
    police: route.query.police || '',
    status: route.query.status || '',
    service_id: route.query.service_id || '',
    sort: 'newest'
  });
  const q = useDebounced(filters.q);

  const resource = useResource('/admin/partners', {
    q, verification: filters.verification, police: filters.police, status: filters.status,
    service_id: filters.service_id, sort: filters.sort, page: filters.page, page_size: 25
  });

  const counts = resource.data?.counts || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every service partner: their applications and ID checks, the services they offer, ratings, reliability, earnings and payouts. Open a partner to approve documents, deactivate or reactivate them, or add a warning."
        actions={can('partners') && (
          <Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>Add partner</Button>
        )}
      />

      <AddPartnerDialog
        open={adding}
        onClose={() => setAdding(false)}
        services={services.data?.items}
        onAdded={() => resource.reload()}
        onOpen={(id) => inspect('partner', id)}
      />

      <FilterRow>
        <Chip active={!filters.status && !filters.verification && !filters.police}
          onClick={() => { setFilter('status', ''); setFilter('verification', ''); setFilter('police', ''); }}
          count={counts.total}>
          All partners
        </Chip>
        <Chip active={filters.status === 'online'} count={counts.online} onClick={() => setFilter('status', filters.status === 'online' ? '' : 'online')}>Online now</Chip>
        <Chip active={filters.verification === 'UNDER_REVIEW'} count={counts.id_checks_waiting}
          onClick={() => setFilter('verification', filters.verification === 'UNDER_REVIEW' ? '' : 'UNDER_REVIEW')}>
          ID checks waiting
        </Chip>
        <Chip active={filters.police === 'UNDER_REVIEW'} count={counts.police_checks_waiting}
          onClick={() => setFilter('police', filters.police === 'UNDER_REVIEW' ? '' : 'UNDER_REVIEW')}>
          Police checks waiting
        </Chip>
        <Chip active={filters.status === 'suspended'} count={counts.suspended} onClick={() => setFilter('status', filters.status === 'suspended' ? '' : 'suspended')}>Suspended</Chip>
        <Chip active={filters.status === 'deactivated'} count={counts.deactivated} onClick={() => setFilter('status', filters.status === 'deactivated' ? '' : 'deactivated')}>Deactivated</Chip>
      </FilterRow>

      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Name, email, phone or vehicle number" className="w-72" />
        <Select value={filters.verification} onChange={(event) => setFilter('verification', event.target.value)} className="w-auto" aria-label="ID check">
          {VERIFICATION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        <Select value={filters.police} onChange={(event) => setFilter('police', event.target.value)} className="w-auto" aria-label="Police check">
          {POLICE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        <Select value={filters.service_id} onChange={(event) => setFilter('service_id', event.target.value)} className="w-auto" aria-label="Service">
          <option value="">Any service</option>
          {(services.data?.items || []).map((service) => <option key={service.id} value={service.id}>{service.title}</option>)}
        </Select>
        <Select value={filters.sort} onChange={(event) => setFilter('sort', event.target.value)} className="w-auto" aria-label="Sort">
          <option value="newest">Newest first</option>
          <option value="name">By name</option>
          <option value="rating">Best rated</option>
          <option value="reliability">Least reliable first</option>
        </Select>
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('partner', row.id)}
                empty="No partners match these filters."
                columns={[
                  {
                    key: 'name', header: 'Partner', render: (row) => (
                      <PersonCell name={row.name} sub={row.phone || row.email} avatar={row.avatar} />
                    )
                  },
                  {
                    key: 'skills', header: 'Services', render: (row) => (
                      <span className="text-xs text-slate-600 block max-w-[220px] truncate" title={row.skills.join(', ')}>
                        {row.skills.length ? row.skills.join(', ') : 'None listed'}
                      </span>
                    )
                  },
                  {
                    key: 'checks', header: 'Checks', render: (row) => (
                      <div className="flex flex-col gap-1 items-start">
                        {row.is_verified
                          ? <Badge tone="good" icon={BadgeCheck}>Verified tick</Badge>
                          : <Badge tone={verificationStatus(row.id_check_status).tone}>{`ID: ${verificationStatus(row.id_check_status).label}`}</Badge>}
                        {row.police_verification_status !== 'NOT_SUBMITTED' && (
                          <Badge tone={verificationStatus(row.police_verification_status).tone}>
                            {`Police: ${verificationStatus(row.police_verification_status).label}`}
                          </Badge>
                        )}
                      </div>
                    )
                  },
                  {
                    key: 'status', header: 'Status', render: (row) => (
                      <div className="flex flex-col gap-1 items-start">
                        <StatusBadge value={row.status} table={partnerStatus} />
                        {row.present
                          ? <Badge tone="good" icon={Radio}>Online</Badge>
                          : <span className="text-xs text-slate-500">{row.last_seen_at ? `Seen ${timeAgo(row.last_seen_at)}` : 'Never online'}</span>}
                      </div>
                    )
                  },
                  {
                    key: 'rating', header: 'Rating', align: 'right', render: (row) => (row.reviews_count ? (
                      <span className="inline-flex items-center gap-1">
                        <Star size={12} className="text-[#eda100]" fill="#eda100" aria-hidden="true" />
                        {`${row.rating.toFixed(1)} (${count(row.reviews_count)})`}
                      </span>
                    ) : '—')
                  },
                  { key: 'reliability', header: 'Reliability', align: 'right', render: (row) => count(row.reliability_score) },
                  { key: 'jobs', header: 'Jobs done', align: 'right', render: (row) => `${count(row.completed_jobs)} / ${count(row.jobs)}` },
                  { key: 'completion', header: 'Completion', align: 'right', render: (row) => percent(row.completion_rate) },
                  { key: 'earnings', header: 'Earned', align: 'right', render: (row) => rupees(row.earnings) },
                  { key: 'payout', header: 'Payout account', render: (row) => <span className="text-xs">{sentence(row.payout_account_status)}</span> }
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
