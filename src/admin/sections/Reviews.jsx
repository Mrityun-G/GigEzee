import React from 'react';
import { Star } from 'lucide-react';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect } from '../context';
import {
  Card, Chip, DataTable, Field, FilterRow, Input, Loaded, PageHeader, Pagination, SearchInput, StatTile
} from '../ui';
import { BarList } from '../charts';
import { count, dateTime } from '../format';

const Stars = ({ value }) => (
  <span className="inline-flex items-center gap-0.5" aria-label={`${value} out of 5`}>
    {[1, 2, 3, 4, 5].map((star) => (
      <Star key={star} size={13} aria-hidden="true" className={star <= value ? 'text-[#eda100]' : 'text-slate-300'} fill={star <= value ? '#eda100' : 'none'} />
    ))}
  </span>
);

export default function Reviews({ section }) {
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ rating: '', max_rating: '', with_text: false, q: '', from: '', to: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/reviews', {
    rating: filters.rating, max_rating: filters.max_rating, with_text: filters.with_text || undefined,
    q, from: filters.from, to: filters.to, page: filters.page, page_size: 25
  });

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every rating customers gave after a completed job. Partners' ratings in the apps are worked out from these, so they always match."
      />

      <Loaded resource={resource}>
        {(data) => (
          <>
            <div className="grid lg:grid-cols-3 gap-4 mb-4">
              <StatTile icon={Star} label="Average rating" value={data.average ? `${data.average.toFixed(2)}★` : '—'}
                sub={`${count(Object.values(data.distribution).reduce((a, b) => a + b, 0))} reviews`} />
              <Card title="How customers rate">
                <BarList
                  items={['5', '4', '3', '2', '1'].map((star) => ({ key: star, label: `${star} star${star === '1' ? '' : 's'}`, value: data.distribution[star] }))}
                  valueFormat={count}
                  onSelect={(item) => setFilter('rating', item.key)}
                />
              </Card>
              <Card title="Lowest rated partners">
                <DataTable dense rows={data.lowest_rated} rowKey="partner_id" onRowClick={(row) => inspect('partner', row.partner_id)}
                  empty="No ratings yet." columns={[
                    { key: 'name', header: 'Partner' },
                    { key: 'average', header: 'Average', align: 'right', render: (row) => `${row.average.toFixed(2)}★` },
                    { key: 'reviews', header: 'Reviews', align: 'right' }
                  ]} />
              </Card>
            </div>

            <FilterRow>
              <Chip active={!filters.rating && !filters.max_rating} onClick={() => { setFilter('rating', ''); setFilter('max_rating', ''); }}>All</Chip>
              {[5, 4, 3, 2, 1].map((star) => (
                <Chip key={star} active={String(filters.rating) === String(star)} onClick={() => setFilter('rating', String(star))}>{`${star}★`}</Chip>
              ))}
              <Chip active={filters.max_rating === '2'} onClick={() => setFilter('max_rating', filters.max_rating === '2' ? '' : '2')}>2★ and below</Chip>
              <Chip active={filters.with_text} onClick={() => setFilter('with_text', !filters.with_text)}>With a comment</Chip>
              <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Words, customer, partner, service" className="w-72" />
              <Field label="From" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
              <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
            </FilterRow>

            <Card>
              <DataTable
                rows={data.items}
                onRowClick={(row) => inspect('booking', row.booking_id)}
                empty="No reviews match."
                columns={[
                  { key: 'rating', header: 'Rating', render: (row) => <Stars value={row.rating} /> },
                  { key: 'feedback', header: 'Comment', render: (row) => <span className="text-sm">{row.feedback || <span className="text-slate-400">No comment</span>}</span> },
                  { key: 'partner', header: 'Partner', render: (row) => row.partner.name },
                  { key: 'customer', header: 'Customer', render: (row) => row.customer.name },
                  { key: 'service', header: 'Service' },
                  { key: 'when', header: 'When', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </Card>
          </>
        )}
      </Loaded>
    </>
  );
}
