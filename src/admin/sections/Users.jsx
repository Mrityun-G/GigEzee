import React, { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, FilterRow, Loaded, PageHeader, Pagination, PersonCell,
  SearchInput, Select, Tabs, useToast
} from '../ui';
import {
  PORTALS, PROVIDERS, count, dateOnly, dateTime, deviceName, providerLabel, rupees, timeAgo
} from '../format';

const PROVIDER_ORDER = ['google.com', 'password', 'ivr', 'unknown'];

const Accounts = () => {
  const route = useRoute();
  const inspect = useInspect();
  const { can } = useStaff();
  const toast = useToast();
  const [refreshing, setRefreshing] = useState(false);
  const [filters, setFilter] = usePagedFilters({
    q: '', role: route.query.role || '', provider: route.query.provider || '', verified: '',
    missing_phone: route.query.missing_phone === 'true', sort: 'newest',
    include_deleted: false, page_size: 25
  });
  const q = useDebounced(filters.q);

  const resource = useResource('/admin/users', {
    q, role: filters.role, provider: filters.provider, verified: filters.verified,
    missing_phone: filters.missing_phone || undefined, sort: filters.sort,
    include_deleted: filters.include_deleted || undefined, page: filters.page, page_size: filters.page_size
  });

  const refreshFromFirebase = async () => {
    setRefreshing(true);

    try {
      const result = await adminFetch('/admin/users/sign-in-methods/refresh', { method: 'POST' });
      toast(`Checked ${count(result.checked)} accounts with Firebase; ${count(result.updated)} updated.`, 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setRefreshing(false);
    }
  };

  const providers = resource.data?.counts?.providers || {};
  const roles = resource.data?.counts?.roles || {};

  return (
    <>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Name, email, phone or Firebase UID" className="w-72" />
        <Chip active={!filters.role} onClick={() => setFilter('role', '')}>Everyone</Chip>
        <Chip active={filters.role === 'MEMBER'} count={roles.MEMBER} onClick={() => setFilter('role', 'MEMBER')}>Customers</Chip>
        <Chip active={filters.role === 'PARTNER'} count={roles.PARTNER} onClick={() => setFilter('role', 'PARTNER')}>Partners</Chip>
        <Select value={filters.verified} onChange={(event) => setFilter('verified', event.target.value)} className="w-auto" aria-label="Email verified">
          <option value="">Any email</option>
          <option value="true">Email verified</option>
          <option value="false">Email not verified</option>
        </Select>
        <Select value={filters.sort} onChange={(event) => setFilter('sort', event.target.value)} className="w-auto" aria-label="Sort">
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="name">By name</option>
          <option value="last_sign_in">Last signed in</option>
        </Select>
        <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600">
          <input type="checkbox" checked={filters.include_deleted} onChange={(event) => setFilter('include_deleted', event.target.checked)} />
          Show deleted accounts
        </label>
        <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600">
          <input type="checkbox" checked={filters.missing_phone} onChange={(event) => setFilter('missing_phone', event.target.checked)} />
          No phone number
        </label>
      </FilterRow>

      <FilterRow>
        <span className="text-xs font-semibold text-slate-500">Signs in with</span>
        <Chip active={!filters.provider} onClick={() => setFilter('provider', '')}>Any method</Chip>
        {PROVIDER_ORDER.filter((key) => providers[key]?.users || filters.provider === key).map((key) => (
          <Chip key={key} active={filters.provider === key} count={providers[key]?.users} onClick={() => setFilter('provider', key)}>
            {PROVIDERS[key]}
          </Chip>
        ))}
        <div className="flex-1" />
        {can('accounts') && (
          <Button size="sm" icon={RefreshCw} loading={refreshing} onClick={refreshFromFirebase}
            title="Fill in how older accounts sign in, from Firebase's own records">
            Refresh sign-in methods from Firebase
          </Button>
        )}
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('user', row.id)}
                empty="No accounts match these filters."
                columns={[
                  { key: 'name', header: 'Person', render: (row) => <PersonCell name={row.name} sub={row.email} avatar={row.avatar} /> },
                  {
                    key: 'role', header: 'Account', render: (row) => (
                      <div className="flex flex-wrap gap-1">
                        <Badge tone="info" icon={null}>{row.role === 'PARTNER' ? 'Partner' : 'Customer'}</Badge>
                        {row.staff_role && <Badge tone="brand" icon={null}>{`Staff: ${row.staff_role_label}`}</Badge>}
                        {row.deleted && <Badge tone="neutral">Deleted</Badge>}
                      </div>
                    )
                  },
                  {
                    key: 'signin', header: 'Signs in with', render: (row) => (
                      <div>
                        <p className="text-sm">{row.sign_in_label}</p>
                        <p className="text-xs text-slate-500">{row.kind === 'ivr' ? 'No app account' : row.email_verified ? 'Email verified' : 'Email not verified'}</p>
                      </div>
                    )
                  },
                  { key: 'last', header: 'Last sign-in', render: (row) => (row.last_sign_in_at ? <span title={dateTime(row.last_sign_in_at)}>{timeAgo(row.last_sign_in_at)}</span> : '—') },
                  { key: 'joined', header: 'Joined', render: (row) => dateOnly(row.created_at) },
                  { key: 'phone', header: 'Phone', render: (row) => row.phone || '—' },
                  { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => count(row.bookings) },
                  { key: 'spent', header: 'Spent', align: 'right', render: (row) => rupees(row.spent) }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
};

const SignIns = () => {
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ q: '', provider: '', portal: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/sign-ins', {
    q, provider: filters.provider, portal: filters.portal, page: filters.page, page_size: 50
  });
  const providers = resource.data?.counts?.providers || {};
  const portals = resource.data?.counts?.portals || {};

  return (
    <>
      <FilterRow>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Name or email" className="w-64" />
        <Chip active={!filters.provider} onClick={() => setFilter('provider', '')}>Any method</Chip>
        {['google.com', 'password'].map((key) => (
          <Chip key={key} active={filters.provider === key} count={providers[key]?.sign_ins} onClick={() => setFilter('provider', key)}>
            {providerLabel(key)}
          </Chip>
        ))}
        <span className="w-px h-5 bg-slate-200 mx-1" aria-hidden="true" />
        <Chip active={!filters.portal} onClick={() => setFilter('portal', '')}>Every app</Chip>
        {Object.entries(PORTALS).map(([key, label]) => (
          <Chip key={key} active={filters.portal === key} count={portals[key]} onClick={() => setFilter('portal', key)}>{label}</Chip>
        ))}
      </FilterRow>

      <Card subtitle="Recorded each time someone signs in. Passwords are checked by Firebase and never reach GigEzee.">
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('user', row.user.id)}
                empty="No sign-ins recorded yet. They're recorded from the first sign-in after this update."
                columns={[
                  { key: 'when', header: 'When', render: (row) => <span title={dateTime(row.created_at)}>{timeAgo(row.created_at)}</span> },
                  { key: 'person', header: 'Person', render: (row) => <PersonCell name={row.user?.name} sub={row.user?.email} avatar={row.user?.avatar} /> },
                  { key: 'method', header: 'Method', render: (row) => row.provider_label },
                  { key: 'app', header: 'App', render: (row) => PORTALS[row.portal] || row.portal || '—' },
                  { key: 'device', header: 'Device', render: (row) => <span title={row.user_agent || ''}>{deviceName(row.user_agent)}</span> },
                  { key: 'verified', header: 'Email', render: (row) => (row.email_verified ? 'Verified' : <Badge tone="warning">Not verified</Badge>) }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
};

export default function Users({ section }) {
  const [tab, setTab] = useState('accounts');

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every account: customers, partners and people who book by phone, how they sign in (Google or email and password), and everything they've done. Open anyone to see their bookings, payments, reviews and history."
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[{ value: 'accounts', label: 'Accounts' }, { value: 'sign-ins', label: 'Sign-in history' }]}
      />
      {tab === 'accounts' ? <Accounts /> : <SignIns />}
    </>
  );
}
