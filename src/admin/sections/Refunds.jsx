import React, { useEffect, useState } from 'react';
import { Ban, CircleCheck, Plus, RefreshCw } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Button, Card, Chip, DataTable, Field, FilterRow, Input, Loaded, Modal, Notice, PageHeader, Pagination,
  PermissionNote, SearchInput, StatTile, StatusBadge, Textarea, useDialog, useToast
} from '../ui';
import { ExportButtons } from './Payments';
import { count, dateTime, refundStatus, rupees, shortId } from '../format';

const NewRefund = ({ open, onClose, initialBooking, onDone }) => {
  const toast = useToast();
  const [form, setForm] = useState({ booking_id: '', amount: '', recover_from_partner: '0', reason: '' });
  const [busy, setBusy] = useState(false);
  const set = (key) => (event) => setForm((previous) => ({ ...previous, [key]: event.target.value }));

  useEffect(() => {
    if (open) setForm((previous) => ({ ...previous, booking_id: initialBooking || previous.booking_id }));
  }, [open, initialBooking]);

  const save = async () => {
    setBusy(true);

    try {
      const refund = await adminFetch('/admin/refunds', {
        method: 'POST',
        body: {
          booking_id: form.booking_id.trim(),
          amount: Number(form.amount),
          recover_from_partner: Number(form.recover_from_partner || 0),
          reason: form.reason.trim()
        }
      });
      toast(`Refund ${refund.refund_ref} raised. A finance admin approves it.`, 'good');
      setForm({ booking_id: '', amount: '', recover_from_partner: '0', reason: '' });
      onDone();
      onClose();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Raise a refund" width={560} footer={(
      <>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" loading={busy} disabled={!form.booking_id || !Number(form.amount) || form.reason.trim().length < 5} onClick={save}>Raise refund</Button>
      </>
    )}>
      <p className="text-sm text-slate-600 mb-3">
        Online payments are refunded through Razorpay to the customer&apos;s original method once a finance admin approves. Cash payments are paid back by hand and recorded with the bank reference.
      </p>
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Booking ID" className="sm:col-span-2"><Input value={form.booking_id} onChange={set('booking_id')} /></Field>
        <Field label="Refund amount (₹)"><Input type="number" min="1" step="0.01" value={form.amount} onChange={set('amount')} /></Field>
        <Field label="Recover from partner (₹)" hint="Comes off their earnings; the rest GigEzee absorbs.">
          <Input type="number" min="0" step="0.01" value={form.recover_from_partner} onChange={set('recover_from_partner')} />
        </Field>
        <Field label="Reason" className="sm:col-span-2"><Textarea value={form.reason} onChange={set('reason')} maxLength={1000} /></Field>
      </div>
    </Modal>
  );
};

export default function Refunds({ section }) {
  const route = useRoute();
  const { can } = useStaff();
  const toast = useToast();
  const ask = useDialog();
  const inspect = useInspect();
  const [creating, setCreating] = useState(Boolean(route.query.booking));
  const [filters, setFilter] = usePagedFilters({ status: 'OPEN', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/refunds', { status: filters.status, q, page: filters.page, page_size: 25 });

  const act = async (path, body, success) => {
    try {
      await adminFetch(path, { method: 'POST', body });
      toast(success, 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const approve = async (row) => {
    const answer = await ask({
      title: `Send ${rupees(row.amount)} back to ${row.customer?.name || 'the customer'}?`,
      message: row.method === 'MANUAL'
        ? 'This was a cash payment. Pay it back by hand first, then enter the bank or UPI reference.'
        : `Razorpay refunds it to the original payment. ${row.recover_from_partner ? `${rupees(row.recover_from_partner)} comes off the partner's earnings.` : 'GigEzee absorbs all of it.'}`,
      confirmLabel: 'Approve refund',
      tone: 'danger',
      input: row.method === 'MANUAL'
        ? { label: 'Bank or UPI reference', required: true, minLength: 4 }
        : { label: 'Note (optional)', multiline: true }
    });

    if (answer) {
      act(`/admin/refunds/${row.id}/approve`, row.method === 'MANUAL' ? { manual_reference: answer.text } : { note: answer.text },
        'Refund approved.');
    }
  };

  const reject = async (row) => {
    const answer = await ask({
      title: 'Reject this refund?', confirmLabel: 'Reject', tone: 'danger',
      input: { label: 'Why', required: true, minLength: 3, multiline: true }
    });
    if (answer) act(`/admin/refunds/${row.id}/reject`, { note: answer.text }, 'Refund rejected.');
  };

  const summary = resource.data?.summary || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Support or finance raises a refund; a finance admin approves it and Razorpay sends it, using GigEzee's reference so a retry is never paid twice. Every refund and partner recovery is posted to the ledger."
        actions={(
          <>
            <ExportButtons kind="refunds" />
            {(can('refunds') || can('trust')) && <Button size="sm" variant="primary" icon={Plus} onClick={() => setCreating(true)}>Raise refund</Button>}
          </>
        )}
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        <StatTile label="Waiting for approval" value={count(summary.REQUESTED?.count)} sub={rupees(summary.REQUESTED?.amount)}
          tone={summary.REQUESTED?.count ? 'serious' : undefined} onClick={() => setFilter('status', 'REQUESTED')} />
        <StatTile label="Processing" value={count(summary.PROCESSING?.count)} onClick={() => setFilter('status', 'PROCESSING')} />
        <StatTile label="Refunded" value={count(summary.PROCESSED?.count)} sub={rupees(summary.PROCESSED?.amount)} onClick={() => setFilter('status', 'PROCESSED')} />
        <StatTile label="Failed" value={count(summary.FAILED?.count)} tone={summary.FAILED?.count ? 'critical' : undefined} onClick={() => setFilter('status', 'FAILED')} />
      </div>

      {resource.data && (
        <Notice tone="info" className="mb-4">{`Refunds can be raised up to ${resource.data.refund_window_days} days after payment (Platform Settings).`}</Notice>
      )}
      {!can('refunds') && <div className="mb-3"><PermissionNote>Only a finance admin can approve and send refunds.</PermissionNote></div>}

      <FilterRow>
        {[['OPEN', 'Open'], ['REQUESTED', 'Waiting'], ['PROCESSING', 'Processing'], ['PROCESSED', 'Refunded'], ['FAILED', 'Failed'], ['REJECTED', 'Rejected'], ['', 'All']].map(([value, label]) => (
          <Chip key={label} active={filters.status === value} onClick={() => setFilter('status', value)}>{label}</Chip>
        ))}
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Reference, customer, service" className="w-72" />
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                empty="No refunds here."
                columns={[
                  { key: 'ref', header: 'Refund', render: (row) => <div><p className="font-mono text-xs font-semibold">{row.refund_ref}</p><button type="button" className="text-[11px] text-[#1c5cab] hover:underline" onClick={() => inspect('booking', row.booking_id)}>{`Booking ${shortId(row.booking_id)}`}</button></div> },
                  { key: 'customer', header: 'Customer', render: (row) => <div><p>{row.customer?.name}</p><p className="text-xs text-slate-500">{row.service}</p></div> },
                  { key: 'amount', header: 'Amount', align: 'right', render: (row) => <div><p className="font-semibold">{rupees(row.amount)}</p>{row.recover_from_partner > 0 && <p className="text-[11px] text-slate-500">{`${rupees(row.recover_from_partner)} from partner`}</p>}</div> },
                  { key: 'reason', header: 'Reason', render: (row) => <span className="text-xs text-slate-700">{row.reason}</span> },
                  {
                    key: 'status', header: 'Status', render: (row) => (
                      <div className="flex flex-col items-start gap-1">
                        <StatusBadge value={row.status} table={refundStatus} />
                        <span className="text-[11px] text-slate-500">{row.method === 'MANUAL' ? 'Cash, paid by hand' : 'Razorpay'}</span>
                        {row.failure_reason && <span className="text-[11px] text-[#9b2020]">{row.failure_reason}</span>}
                      </div>
                    )
                  },
                  { key: 'who', header: 'Raised / decided', render: (row) => <span className="text-xs text-slate-500">{`${row.requested_by}${row.decided_by ? ` → ${row.decided_by}` : ''}`}<br />{dateTime(row.created_at)}</span> },
                  {
                    key: 'actions', header: '', render: (row) => (can('refunds') ? (
                      <div className="flex flex-wrap gap-1">
                        {row.status === 'REQUESTED' && <Button size="sm" variant="good" icon={CircleCheck} onClick={() => approve(row)}>Approve</Button>}
                        {row.status === 'REQUESTED' && <Button size="sm" variant="ghost" icon={Ban} onClick={() => reject(row)}>Reject</Button>}
                        {row.status === 'PROCESSING' && <Button size="sm" icon={RefreshCw} onClick={() => act(`/admin/refunds/${row.id}/refresh`, undefined, 'Checked with Razorpay.')}>Check</Button>}
                      </div>
                    ) : null)
                  }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>

      <NewRefund open={creating} onClose={() => setCreating(false)} initialBooking={route.query.booking} onDone={resource.reload} />
    </>
  );
}
