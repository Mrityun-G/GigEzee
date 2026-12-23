import React, { Suspense, lazy, useMemo, useState } from 'react';
import { loadOrReload } from '../../lib/chunkReload';
import { useGoogleMaps } from '../../lib/googleMaps';
import { COLORS } from '../locationMarks';
import { useResource } from '../hooks';
import { useInspect } from '../context';
import {
  Card, Chip, DataTable, FilterRow, Loaded, Notice, PageHeader, Segmented, StatTile
} from '../ui';
import { bookingStatus, count, dateTime } from '../format';

// Only the map in use is downloaded
const GoogleMapView = lazy(loadOrReload(() => import('../LocationsGoogleMap')));
const OsmMapView = lazy(loadOrReload(() => import('../LocationsOsmMap')));

const PERIODS = [
  { value: 30, label: '30 days' },
  { value: 90, label: '90 days' },
  { value: 365, label: '1 year' }
];

const LegendKey = ({ color, label, ring }) => (
  <span className="inline-flex items-center gap-1.5 text-xs text-slate-600">
    <span
      className="inline-block w-3 h-3 rounded-full"
      style={{ background: ring ? 'transparent' : color, border: ring ? `1.5px solid ${color}` : '2px solid #ffffff', boxShadow: '0 0 0 1px rgba(0,0,0,0.08)' }}
      aria-hidden="true"
    />
    {label}
  </span>
);

export default function Locations({ section }) {
  const inspect = useInspect();
  const provider = useGoogleMaps();
  const Map = provider === 'ready' ? GoogleMapView : OsmMapView;
  const [days, setDays] = useState(90);
  const [layers, setLayers] = useState({ partners: true, radius: true, bookings: true, emergencies: true });
  const resource = useResource('/admin/locations', { days });

  const toggle = (name) => setLayers((previous) => ({ ...previous, [name]: !previous[name] }));

  const points = useMemo(() => {
    const data = resource.data;
    if (!data) return [];
    return [
      ...data.partners.map((point) => [point.lat, point.lng]),
      ...data.bookings.map((point) => [point.lat, point.lng]),
      ...data.emergencies.map((point) => [point.lat, point.lng])
    ];
  }, [resource.data]);

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Where partners work and how far they travel, where bookings come from, and the areas no partner reaches yet."
        actions={<Segmented label="Bookings from the last" options={PERIODS} value={days} onChange={setDays} />}
      />

      <Loaded resource={resource} label="Loading the map…">
        {(data) => (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <StatTile label="Partners on the map" value={count(data.coverage.partners_with_location)} sub={`${count(data.coverage.online_now)} online now`} />
              <StatTile label="Partners with no location" value={count(data.coverage.partners_without_location)} sub="They haven't shared it yet"
                tone={data.coverage.partners_without_location ? 'serious' : undefined} />
              <StatTile label="Average travel radius" value={data.coverage.average_radius_km ? `${data.coverage.average_radius_km} km` : '—'} />
              <StatTile label="Bookings no partner reaches" value={count(data.coverage.bookings_outside_every_radius)}
                sub={`of the last ${count(data.coverage.bookings_checked)} with a location`} tone={data.coverage.bookings_outside_every_radius ? 'serious' : undefined} />
            </div>

            <Card
              title="Map"
              subtitle={`${count(data.partners.length)} partners · ${count(data.bookings.length)} bookings with a location · ${count(data.emergencies.length)} open emergencies`}
            >
              <FilterRow>
                <Chip active={layers.partners} onClick={() => toggle('partners')}>Partners</Chip>
                <Chip active={layers.radius} onClick={() => toggle('radius')}>How far they travel</Chip>
                <Chip active={layers.bookings} onClick={() => toggle('bookings')}>Bookings</Chip>
                <Chip active={layers.emergencies} onClick={() => toggle('emergencies')}>Emergencies</Chip>
              </FilterRow>
              <div className="flex flex-wrap gap-4 mb-3">
                <LegendKey color={COLORS.online} label="Partner, online" />
                <LegendKey color={COLORS.offline} label="Partner, offline" />
                <LegendKey color={COLORS.online} ring label="Travel radius" />
                <LegendKey color={COLORS.booking} label="Booking" />
                <LegendKey color={COLORS.emergency} label="Open emergency" />
              </div>

              <div className="rounded-2xl overflow-hidden border border-slate-200" style={{ height: 520 }}>
                {provider === 'loading' ? null : (
                  <Suspense fallback={null}>
                    <Map data={data} layers={layers} points={points} />
                  </Suspense>
                )}
              </div>
              {!points.length && (
                <Notice tone="info" className="mt-3">
                  Nothing has a location yet. Partners share theirs when they go online, and bookings carry the customer&apos;s.
                </Notice>
              )}
            </Card>

            <div className="grid xl:grid-cols-2 gap-4">
              <Card title="Bookings no partner reaches" subtitle="Recent bookings outside every active partner's travel radius: where to recruit.">
                <DataTable
                  rows={data.uncovered_bookings}
                  onRowClick={(row) => inspect('booking', row.id)}
                  empty="Every recent booking is within some partner's radius."
                  columns={[
                    { key: 'service', header: 'Service', render: (row) => <span className="font-semibold">{row.service}</span> },
                    { key: 'where', header: 'Where', render: (row) => <span className="font-mono text-xs">{`${row.lat.toFixed(4)}, ${row.lng.toFixed(4)}`}</span> },
                    { key: 'status', header: 'Status', render: (row) => bookingStatus(row.status).label },
                    { key: 'when', header: 'When', render: (row) => dateTime(row.created_at) }
                  ]}
                  dense
                />
              </Card>

              <Card title="Areas by PIN code" subtitle="From the addresses customers typed">
                <DataTable
                  rows={data.areas}
                  rowKey="pincode"
                  empty="No addresses with a PIN code yet."
                  columns={[
                    { key: 'pincode', header: 'PIN code', render: (row) => <span className="font-mono font-semibold">{row.pincode}</span> },
                    { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => count(row.bookings) },
                    { key: 'top', header: 'Most booked', render: (row) => <span className="text-xs">{row.top_services.join(', ')}</span> }
                  ]}
                  dense
                />
              </Card>
            </div>
          </div>
        )}
      </Loaded>
    </>
  );
}
