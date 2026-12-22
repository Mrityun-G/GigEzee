import React, { useRef, useState } from 'react';
import { ArrowLeft, Camera, CircleCheck, Flag, Upload } from 'lucide-react';
import { adminFetch } from '../api';
import { attachEvidence } from '../../lib/evidenceUpload';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useNavigate, useRoute } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, Field, FilterRow, Input, KeyValue, Loaded, Notice, PageHeader, Pagination,
  PermissionNote, SearchInput, Select, StatusBadge, SubHeading, useDialog, useToast
} from '../ui';
import { EvidenceGallery, Timeline, VerificationRecord, useStaffAction } from '../marketplace';
import {
  complaintStatus, count, dateTime, disputeStatus, evidenceStatus, lifecycleStatus, paymentStatus, payoutStatus,
  refundStatus, rupees, sentence, shortId, transactionStatus
} from '../format';

const STATUS_ORDER = ['PENDING_REVIEW', 'FLAGGED', 'MORE_REQUESTED', 'REJECTED', 'APPROVED', 'NONE'];

const Counts = ({ evidence }) => (
  <span className="text-xs tabular text-slate-600 whitespace-nowrap">
    {`${evidence.BEFORE} before · ${evidence.DURING} during · ${evidence.AFTER} after`}
    {evidence.COMPLAINT ? ` · ${evidence.COMPLAINT} complaint` : ''}
  </span>
);

const AdminUpload = ({ bookingId, onDone }) => {
  const toast = useToast();
  const file = useRef(null);
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);

  const send = async () => {
    const chosen = file.current?.files?.[0];

    if (!chosen || notes.trim().length < 3) {
      toast('Choose a photo or video and say what it is.', 'critical');
      return;
    }

    const form = new FormData();
    form.append('notes', notes.trim());
    setBusy(true);

    try {
      await attachEvidence(form, chosen, 'evidence', (details) =>
        adminFetch(`/admin/evidence/bookings/${bookingId}/upload-link`, { method: 'POST', body: details }));
      await adminFetch(`/admin/evidence/bookings/${bookingId}/upload`, { method: 'POST', form });
      toast('Added to the case.', 'good');
      setNotes('');
      file.current.value = '';
      onDone();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid sm:grid-cols-[1fr_2fr_auto] gap-2 items-end">
      <Field label="File">
        <input ref={file} type="file" accept="image/jpeg,image/png,image/webp,video/mp4,video/webm,video/quicktime"
          className="text-sm w-full" />
      </Field>
      <Field label="What it shows and where it came from">
        <Input value={notes} onChange={(event) => setNotes(event.target.value)} placeholder="e.g. Photo the customer emailed on 2 Dec" />
      </Field>
      <Button icon={Upload} loading={busy} onClick={send}>Add</Button>
    </div>
  );
};

const Case = ({ bookingId, onBack }) => {
  const resource = useResource(`/admin/evidence/bookings/${bookingId}`, undefined, { followChanges: false });
  const inspect = useInspect();
  const navigate = useNavigate();
  const ask = useDialog();
  const act = useStaffAction(resource.reload);

  const reviewAll = async (action) => {
    const answer = action === 'APPROVE_ALL' ? await ask({
      title: 'Approve every file waiting for review?',
      message: 'Files already rejected or flagged stay as they are. Approval never changes the booking, its payment or the payout.',
      confirmLabel: 'Approve'
    }) : await ask({
      title: action === 'FLAG' ? 'Flag this booking\'s evidence?' : 'Ask the partner for more evidence?',
      message: action === 'FLAG' ? 'Open an investigation too if the payout should be held.' : 'The partner is told what you write.',
      confirmLabel: 'Save',
      tone: 'danger',
      input: { label: action === 'FLAG' ? 'What looks wrong' : 'What is needed', required: true, minLength: 3, multiline: true }
    });

    if (answer) {
      act(`/admin/evidence/bookings/${bookingId}/review`, { action, note: answer === true ? null : answer.text }, 'Review saved.');
    }
  };

  return (
    <>
      <Button variant="ghost" icon={ArrowLeft} onClick={onBack} className="mb-3">All bookings</Button>
      <Loaded resource={resource} label="Opening the case…">
        {(data) => (
          <>
            <Card
              title={`${data.booking.service} · ${shortId(data.booking.id)}`}
              subtitle={`${data.booking.category} · booked ${dateTime(data.booking.created_at)} for ${dateTime(data.booking.booking_time)}`}
              actions={(
                <>
                  <Button size="sm" onClick={() => inspect('booking', data.booking.id)}>Open booking</Button>
                  {data.can_review && (
                    <>
                      <Button size="sm" variant="good" icon={CircleCheck} onClick={() => reviewAll('APPROVE_ALL')}>Approve all</Button>
                      <Button size="sm" icon={Camera} onClick={() => reviewAll('REQUEST_MORE')}>Request more</Button>
                      <Button size="sm" variant="danger" icon={Flag} onClick={() => reviewAll('FLAG')}>Flag</Button>
                    </>
                  )}
                </>
              )}
            >
              <div className="flex flex-wrap gap-2 mb-3">
                <StatusBadge value={data.booking.lifecycle_status} table={lifecycleStatus} />
                <StatusBadge value={data.report.evidence_status || 'NONE'} table={evidenceStatus} />
                {data.report.under_investigation && <Badge tone="critical">Under investigation · payout held</Badge>}
                <Badge tone="neutral" icon={null}>{data.booking.mode === 'SERVER' ? 'Server codes' : 'App codes (older booking)'}</Badge>
              </div>
              {!data.can_review && <PermissionNote>Your role can see this case but not open or review the files.</PermissionNote>}
              {data.report.evidence_review_note && (
                <Notice tone="info" className="mt-2">{`Last review by ${data.report.evidence_reviewed_by}: ${data.report.evidence_review_note}`}</Notice>
              )}
            </Card>

            <div className="grid lg:grid-cols-2 gap-4 mt-4">
              <Card title="1. Customer and booking">
                <KeyValue items={[
                  ['Customer', data.customer ? <button type="button" className="text-[#1c5cab] font-semibold hover:underline" onClick={() => inspect('user', data.customer.id)}>{data.customer.name}</button> : '—'],
                  ['Phone', data.customer?.phone],
                  ['Account', sentence(data.customer?.account_status)],
                  ['Address', data.booking.address],
                  ['Bill', rupees(data.booking.total_amount)],
                  ['Booked through', data.booking.source === 'PHONE' ? 'Phone call' : 'App']
                ]} />
              </Card>
              <Card title="2. Partner">
                <KeyValue items={[
                  ['Partner', data.partner ? <button type="button" className="text-[#1c5cab] font-semibold hover:underline" onClick={() => inspect('partner', data.partner.id)}>{data.partner.name}</button> : '—'],
                  ['Phone', data.partner?.phone],
                  ['ID check', sentence(data.partner?.id_check_status)],
                  ['Verified tick', data.partner?.verified ? 'Yes' : 'No']
                ]} />
              </Card>
            </div>

            <Card title="3. The problem as described" className="mt-4">
              <KeyValue columns={1} items={[
                ['Customer said', data.report.problem_description || 'Not described'],
                ["Partner's inspection notes", data.report.inspection_notes || '—'],
                ["Partner's completion notes", data.report.completion_notes || '—']
              ]} />
            </Card>

            <Card title="4–6. Photos and videos" subtitle="Links last five minutes and every file you open is recorded." className="mt-4">
              <EvidenceGallery evidence={data.evidence} canReview={data.can_review} onChanged={resource.reload} />
              {data.can_review && (
                <>
                  <SubHeading>Add to the case</SubHeading>
                  <AdminUpload bookingId={data.booking.id} onDone={resource.reload} />
                </>
              )}
            </Card>

            <Card title="7–8. Arrival and completion verification" className="mt-4">
              <VerificationRecord data={data.verification} />
            </Card>

            <div className="grid lg:grid-cols-2 gap-4 mt-4">
              <Card title="9. Payment">
                <KeyValue items={[
                  ['Status', <StatusBadge value={data.payment.status} table={paymentStatus} />],
                  ['Method', data.payment.method === 'CASH' ? 'Cash' : 'Online'],
                  ['Paid', data.payment.paid_at ? `${rupees(data.payment.amount_paid)} on ${dateTime(data.payment.paid_at)}` : 'Not yet'],
                  ['Razorpay payment', data.payment.razorpay_payment_id || '—'],
                  ['GigEzee share', rupees(data.payment.trust_fee + data.payment.commission)],
                  ['GST', rupees(data.payment.gst)]
                ]} />
                {data.payment.transactions.length > 0 && (
                  <DataTable dense rows={data.payment.transactions} rowKey="ref" columns={[
                    { key: 'ref', header: 'Attempt', render: (row) => <span className="font-mono text-xs">{row.ref}</span> },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={transactionStatus} /> },
                    { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) }
                  ]} />
                )}
                {data.payment.refunds.map((refund) => (
                  <p key={refund.ref} className="text-xs text-slate-600 mt-2">
                    {`Refund ${refund.ref}: ${rupees(refund.amount)} · `}
                    <StatusBadge value={refund.status} table={refundStatus} />
                  </p>
                ))}
              </Card>
              <Card title="10. Partner payout">
                <KeyValue items={[
                  ["Partner's share", data.payout.partner_share != null ? rupees(data.payout.partner_share) : 'Not paid yet'],
                  ['Where it is', data.payout.status === 'IN_BALANCE' ? 'In their balance' : data.payout.status === 'NOT_PAID_YET' ? 'Customer hasn\'t paid' : <StatusBadge value={data.payout.status} table={payoutStatus} />],
                  ['Held', data.payout.held ? 'Yes, under investigation' : 'No'],
                  ['Transfer', data.payout.transfer_id || '—']
                ]} />
              </Card>
            </div>

            <div className="grid lg:grid-cols-2 gap-4 mt-4">
              <Card title="11. Customer feedback">
                {data.feedback
                  ? <p className="text-sm"><span className="font-bold">{`${data.feedback.rating}★ `}</span>{data.feedback.feedback || 'No comment.'}</p>
                  : <p className="text-sm text-slate-500">No rating yet.</p>}
              </Card>
              <Card title="12. Complaints" actions={<Button size="sm" onClick={() => navigate('disputes')}>All disputes</Button>}>
                {data.complaints.customer && (
                  <div className="mb-3">
                    <p className="text-sm font-semibold">{`Customer: ${sentence(data.complaints.customer.category || data.complaints.customer.reason)} `}
                      <StatusBadge value={data.complaints.customer.status} table={complaintStatus} />
                    </p>
                    <p className="text-xs text-slate-600">{data.complaints.customer.description}</p>
                  </div>
                )}
                {data.complaints.partner && (
                  <div className="mb-3">
                    <p className="text-sm font-semibold">{`Partner: ${data.complaints.partner.category_label} `}
                      <StatusBadge value={data.complaints.partner.status} table={disputeStatus} />
                    </p>
                    <p className="text-xs text-slate-600">{data.complaints.partner.description}</p>
                  </div>
                )}
                {!data.complaints.customer && !data.complaints.partner && <p className="text-sm text-slate-500">No complaints.</p>}
                {data.complaints.history.length > 0 && (
                  <ul className="text-xs text-slate-600 space-y-1 mt-2">
                    {data.complaints.history.map((row, index) => (
                      <li key={index}>{`${dateTime(row.at)} · ${row.actor}: ${sentence(row.action)}${row.note ? ` · ${row.note}` : ''}`}</li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>

            <Card title="Complete booking timeline" className="mt-4">
              <Timeline bookingId={data.booking.id} />
            </Card>
          </>
        )}
      </Loaded>
    </>
  );
};

export default function ServiceEvidence({ section }) {
  const route = useRoute();
  const [open, setOpen] = useState(route.query.open || null);
  const [filters, setFilter] = usePagedFilters({
    q: '', booking_id: '', phone: '', category: '', evidence_status: route.query.status ?? 'PENDING_REVIEW', from: '', to: '',
    has_evidence: route.query.has_evidence || ''
  });
  const q = useDebounced(filters.q);
  const phone = useDebounced(filters.phone);
  const bookingId = useDebounced(filters.booking_id);

  const resource = useResource('/admin/evidence/bookings', {
    q, phone, booking_id: bookingId, category: filters.category, evidence_status: filters.evidence_status,
    has_evidence: filters.has_evidence, from: filters.from, to: filters.to, page: filters.page, page_size: 25
  }, { enabled: !open });

  return (
    <>
      <PageHeader
        number={section.number}
        title="Service Evidence Verification"
        description="Every job's before, during and after photos and videos with its verification, payment and complaint record. Reviewing evidence never changes a booking, its payment or its payout; open an investigation to hold a payout."
      />

      {open ? (
        <Case bookingId={open} onBack={() => setOpen(null)} />
      ) : (
        <>
          <FilterRow>
            <Chip active={!filters.evidence_status} onClick={() => setFilter('evidence_status', '')}>Any status</Chip>
            {STATUS_ORDER.map((status) => (
              <Chip key={status} active={filters.evidence_status === status}
                count={resource.data?.status_counts?.[status]} onClick={() => setFilter('evidence_status', status)}>
                {evidenceStatus(status).label}
              </Chip>
            ))}
          </FilterRow>
          <FilterRow>
            <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Customer or partner name, order ID" className="w-72" />
            <Input value={filters.booking_id} onChange={(event) => setFilter('booking_id', event.target.value)} placeholder="Booking ID" className="w-56" aria-label="Booking ID" />
            <Input value={filters.phone} onChange={(event) => setFilter('phone', event.target.value)} placeholder="Phone number" className="w-40" aria-label="Phone number" />
            <Select value={filters.category} onChange={(event) => setFilter('category', event.target.value)} className="w-auto" aria-label="Service category">
              <option value="">Any category</option>
              {(resource.data?.categories || []).map((category) => <option key={category} value={category}>{category}</option>)}
            </Select>
            <Select value={filters.has_evidence} onChange={(event) => setFilter('has_evidence', event.target.value)} className="w-auto" aria-label="Has evidence">
              <option value="">With or without files</option>
              <option value="true">Has files</option>
              <option value="false">No files</option>
            </Select>
            <Field label="Booked from" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
            <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
          </FilterRow>

          <Card>
            <Loaded resource={resource}>
              {(data) => (
                <>
                  <DataTable
                    rows={data.items}
                    onRowClick={(row) => setOpen(row.id)}
                    empty="No bookings match."
                    columns={[
                      {
                        key: 'booking', header: 'Booking', render: (row) => (
                          <div>
                            <p className="font-semibold">{row.service}</p>
                            <p className="text-xs text-slate-500">{`${row.category} · ${shortId(row.id)}`}</p>
                          </div>
                        )
                      },
                      { key: 'customer', header: 'Customer', render: (row) => <div><p>{row.customer.name}</p><p className="text-xs text-slate-500">{row.customer.phone}</p></div> },
                      { key: 'partner', header: 'Partner', render: (row) => <div><p>{row.partner.name}</p><p className="text-xs text-slate-500">{row.partner.phone}</p></div> },
                      { key: 'when', header: 'For', render: (row) => <span className="whitespace-nowrap text-xs">{dateTime(row.booking_time)}</span> },
                      { key: 'lifecycle', header: 'Booking', render: (row) => <StatusBadge value={row.lifecycle_status} table={lifecycleStatus} /> },
                      { key: 'files', header: 'Files', render: (row) => <Counts evidence={row.evidence} /> },
                      {
                        key: 'review', header: 'Evidence', render: (row) => (
                          <div className="flex flex-col items-start gap-1">
                            <StatusBadge value={row.evidence_status} table={evidenceStatus} />
                            {row.under_investigation && <Badge tone="critical">Investigating</Badge>}
                          </div>
                        )
                      }
                    ]}
                  />
                  <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
                  <p className="text-xs text-slate-500 mt-2">{`${count(data.total)} bookings.`}</p>
                </>
              )}
            </Loaded>
          </Card>
        </>
      )}
    </>
  );
}
