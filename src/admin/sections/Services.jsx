import React, { useState } from 'react';
import { MapPin, Pencil, Plus, Star, Users } from 'lucide-react';
import { adminFetch } from '../api';
import { useResource } from '../hooks';
import { useNavigate, useStaff } from '../context';
import {
  Badge, Button, Card, DataTable, Field, Input, Loaded, Modal, Notice, PageHeader, PermissionNote,
  StatTile, Textarea, useToast
} from '../ui';
import { compact, count, rupees } from '../format';

const BLANK = {
  title: '', category: '', description: '', price: '', duration_minutes: '', tag: '',
  sort_order: 0, requires_police_verification: false, is_active: true
};

const ServiceForm = ({ service, onClose, onSaved }) => {
  const toast = useToast();
  const creating = !service.id;
  const [draft, setDraft] = useState({
    ...BLANK,
    ...service,
    price: service.price ?? '',
    duration_minutes: service.duration_minutes ?? ''
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const set = (name, value) => setDraft((previous) => ({ ...previous, [name]: value }));

  const save = async () => {
    setError('');

    const values = {
      title: draft.title.trim(),
      category: (draft.category || '').trim() || draft.title.trim(),
      description: (draft.description || '').trim() || null,
      price: Number(draft.price),
      duration_minutes: draft.duration_minutes === '' ? null : Number(draft.duration_minutes),
      tag: (draft.tag || '').trim() || null,
      sort_order: Number(draft.sort_order) || 0,
      requires_police_verification: Boolean(draft.requires_police_verification)
    };

    if (!values.title) return setError('Give the service a name.');
    if (!Number.isFinite(values.price) || values.price < 0) return setError('Enter a price of ₹0 or more.');

    setSaving(true);

    try {
      if (creating) {
        await adminFetch('/services/', { method: 'POST', body: values });
        toast(`${values.title} added.`, 'good');
      } else {
        // Only what changed, so the audit trail shows exactly that
        const changes = Object.fromEntries(
          Object.entries({ ...values, is_active: Boolean(draft.is_active) })
            .filter(([key, value]) => value !== service[key])
        );

        if (Object.keys(changes).length) {
          await adminFetch(`/services/${service.id}`, { method: 'PATCH', body: changes });
          toast(`${values.title} saved.`, 'good');
        }
      }

      onSaved();
      onClose();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={creating ? 'Add a service' : `Edit ${service.title}`}
      width={560}
      footer={(
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={saving} onClick={save}>{creating ? 'Add service' : 'Save changes'}</Button>
        </>
      )}
    >
      {error && <Notice tone="critical" className="mb-3">{error}</Notice>}
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Name" className="sm:col-span-2">
          <Input value={draft.title} maxLength={80} onChange={(event) => set('title', event.target.value)} />
        </Field>
        <Field label="Category" hint="Home tiles match partners by category. Usually the same as the name.">
          <Input value={draft.category} maxLength={80} onChange={(event) => set('category', event.target.value)} />
        </Field>
        <Field label="Tag" hint="Short label on the tile, e.g. Popular">
          <Input value={draft.tag || ''} maxLength={30} onChange={(event) => set('tag', event.target.value)} />
        </Field>
        <Field label="Price (₹)" hint="Partners can set their own price on top of this">
          <Input type="number" min="0" step="1" value={draft.price} onChange={(event) => set('price', event.target.value)} />
        </Field>
        <Field label="Usual duration (minutes)">
          <Input type="number" min="15" max="1440" step="15" value={draft.duration_minutes} onChange={(event) => set('duration_minutes', event.target.value)} />
        </Field>
        <Field label="Order on Home" hint="Lowest first">
          <Input type="number" value={draft.sort_order} onChange={(event) => set('sort_order', event.target.value)} />
        </Field>
        <Field label="Description" className="sm:col-span-2">
          <Textarea value={draft.description || ''} maxLength={500} onChange={(event) => set('description', event.target.value)} />
        </Field>
        <label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input type="checkbox" className="mt-1" checked={draft.requires_police_verification}
            onChange={(event) => set('requires_police_verification', event.target.checked)} />
          <span>
            <span className="font-semibold">Needs police verification</span>
            <span className="block text-xs text-slate-500">Only partners with an approved police certificate are offered (e.g. Child Care).</span>
          </span>
        </label>
        {!creating && (
          <label className="flex items-start gap-2 text-sm sm:col-span-2">
            <input type="checkbox" className="mt-1" checked={draft.is_active} onChange={(event) => set('is_active', event.target.checked)} />
            <span>
              <span className="font-semibold">Shown to customers</span>
              <span className="block text-xs text-slate-500">Switching it off hides the tile; past bookings keep it.</span>
            </span>
          </label>
        )}
      </div>
    </Modal>
  );
};

export default function Services({ section }) {
  const { can } = useStaff();
  const navigate = useNavigate();
  const resource = useResource('/admin/services');
  const [editing, setEditing] = useState(null);

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="The services customers can book: categories, prices, durations, which partners offer them and how they sell. Service areas are on the Location Management page."
        actions={(
          <>
            <Button icon={MapPin} onClick={() => navigate('locations')}>Service areas</Button>
            {can('services')
              ? <Button variant="primary" icon={Plus} onClick={() => setEditing({})}>Add a service</Button>
              : <PermissionNote>Your role can&apos;t change services</PermissionNote>}
          </>
        )}
      />

      <Loaded resource={resource}>
        {(data) => {
          const active = data.items.filter((item) => item.is_active);

          return (
            <>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
                <StatTile label="Services on Home" value={count(active.length)} sub={`${count(data.items.length - active.length)} switched off`} />
                <StatTile label="Partner listings" value={compact(data.items.reduce((sum, item) => sum + item.partners, 0))} sub="Across all services" />
                <StatTile label="Bookings" value={compact(data.items.reduce((sum, item) => sum + item.bookings, 0))} sub="All time" />
                <StatTile label="Collected" value={rupees(data.items.reduce((sum, item) => sum + item.collected, 0), { compact: true })} sub="All time" />
              </div>

              <Card>
                <DataTable
                  rows={data.items}
                  columns={[
                    {
                      key: 'title', header: 'Service', render: (row) => (
                        <div>
                          <p className="font-semibold">{row.title}</p>
                          <p className="text-xs text-slate-500">{row.category !== row.title ? row.category : row.tag || ''}</p>
                        </div>
                      )
                    },
                    {
                      key: 'state', header: 'Shown', render: (row) => (
                        <div className="flex flex-col gap-1 items-start">
                          {row.is_active ? <Badge tone="good">On Home</Badge> : <Badge tone="neutral">Off</Badge>}
                          {row.requires_police_verification && <Badge tone="info" icon={null}>Police check needed</Badge>}
                        </div>
                      )
                    },
                    { key: 'price', header: 'Price', align: 'right', render: (row) => rupees(row.price) },
                    {
                      key: 'range', header: 'Partners charge', align: 'right', render: (row) => (row.partner_price_low != null
                        ? (row.partner_price_low === row.partner_price_high ? rupees(row.partner_price_low) : `${rupees(row.partner_price_low)}–${rupees(row.partner_price_high)}`)
                        : 'Base price')
                    },
                    { key: 'duration', header: 'Duration', align: 'right', render: (row) => (row.duration_minutes ? `${row.duration_minutes} min` : '—') },
                    { key: 'partners', header: 'Partners', align: 'right', render: (row) => `${count(row.partners)} (${count(row.partners_online)} online)` },
                    { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => `${count(row.completed)} / ${count(row.bookings)}` },
                    { key: 'collected', header: 'Collected', align: 'right', render: (row) => rupees(row.collected) },
                    {
                      key: 'rating', header: 'Rating', align: 'right', render: (row) => (row.average_rating ? (
                        <span className="inline-flex items-center gap-1">
                          <Star size={12} className="text-[#eda100]" fill="#eda100" aria-hidden="true" />
                          {`${row.average_rating.toFixed(1)} (${count(row.reviews)})`}
                        </span>
                      ) : '—')
                    },
                    {
                      key: 'actions', header: '', render: (row) => (
                        <div className="flex gap-1 justify-end">
                          <Button size="sm" variant="ghost" icon={Users} onClick={() => navigate('partners', { service_id: row.id })}>Partners</Button>
                          {can('services') && <Button size="sm" icon={Pencil} onClick={() => setEditing(row)}>Edit</Button>}
                        </div>
                      )
                    }
                  ]}
                />
              </Card>
            </>
          );
        }}
      </Loaded>

      {editing && <ServiceForm service={editing} onClose={() => setEditing(null)} onSaved={resource.reload} />}
    </>
  );
}
