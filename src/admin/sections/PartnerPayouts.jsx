import React, { useState } from 'react';
import { Ban, CircleCheck, Send } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, FilterRow, Loaded, Modal, Notice, PageHeader, Pagination, PermissionNote,
  SearchInput, StatTile, StatusBadge, useDialog, useToast
} from '../ui';
import { ExportButtons } from './Payments';
import { count, dateTime, payoutStatus, rupees, withdrawalStatus } from '../format';

const Jobs = ({ withdrawal, onClose }) => {
  const resource = useResource(withdrawal ? `/admin/withdrawals/${withdrawal.id}/jobs` : null);
  const inspect = useInspect();

  return (
    <Modal open={Boolean(withdrawal)} onClose={onClose} title="Jobs this payout covers" width={720}>
      <Loaded resource={resource}>
        {(rows) => (
          <DataTable
            dense
            rows={rows}
            rowKey="booking_id"
            onRowClick={(row) => { onClose(); inspect('booking', row.booking_id); }}
            empty="No jobs linked."
            columns={[
              { key: 'service', header: 'Job', render: (row) => <div><p className="font-semibold">{row.service}</p><p className="text-xs text-slate-500">{dateTime(row.paid_at)}</p></div> },
              { key: 'method', header: 'Paid', render: (row) => (row.method === 'CASH' ? 'Cash to partner' : 'Online') },
              { key: 'paid', header: 'Customer paid', align: 'right', render: (row) => rupees(row.amount_paid) },
              { key: 'share', header: 'Partner share', align: 'right', render: (row) => rupees(row.partner_share) },
              { key: 'status', header: 'Transfer', render: (row) => <StatusBadge value={row.payout_status} table={payoutStatus} /> }
            ]}
          />
        )}
      </Loaded>
    </Modal>
  );
};

export default function PartnerPayouts({ section }) {
  const route = useRoute();
  const { can } = useStaff();
  const toast = useToast();
  const ask = useDialog();
  const inspect = useInspect();
  const [viewing, setViewing] = useState(null);
  const [filters, setFilter] = usePagedFilters({ status: route.query.status || 'OPEN', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/withdrawals', { status: filters.status, q, page: filters.page, page_size: 25 }, { followChanges: false });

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
    const ok = await ask({
      title: `Pay ${rupees(row.amount)} to ${row.partner.name}?`,
      message: row.method === 'ROUTE'
        ? 'Each job\'s share is transferred from its payment to the partner\'s verified bank account through Razorpay Route.'
        : 'RazorpayX sends it to the partner\'s account now.',
      confirmLabel: 'Approve and pay'
    });
    if (ok) act(`/payouts/admin/withdrawals/${row.id}/approve`, undefined, 'Approved and sent.');
  };

  const markPaid = async (row) => {
    const answer = await ask({
      title: `Mark ${rupees(row.amount)} as paid?`,
      message: `Pay ${row.method === 'UPI' ? `UPI ${row.upi_id}` : `${row.account_holder}, account ${row.account_number}, IFSC ${row.ifsc}`} from GigEzee's bank first, then enter the bank reference.`,
      confirmLabel: 'Mark paid',
      input: { label: 'Bank reference (UTR)', required: true, minLength: 6 }
    });
    if (answer) act(`/payouts/admin/withdrawals/${row.id}/paid`, { utr: answer.text }, 'Marked paid; posted to the ledger.');
  };

  const reject = async (row) => {
    const answer = await ask({
      title: 'Reject this withdrawal?',
      message: 'The jobs go back to the partner\'s balance and they can ask again.',
      confirmLabel: 'Reject',
      tone: 'danger',
      input: { label: 'Reason (the partner sees it)', required: true, minLength: 3, multiline: true }
    });
    if (answer) act(`/payouts/admin/withdrawals/${row.id}/reject`, { reason: answer.text }, 'Rejected.');
  };

  const summary = resource.data?.summary || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Customer → payment gateway → verified payment → partner earnings in the ledger → approved payout → partner's bank. Jobs under investigation are held out of every payout."
        actions={<ExportButtons kind="withdrawals" />}
      />

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        <StatTile label="Waiting for finance" value={count(summary.REQUESTED?.count)} sub={rupees(summary.REQUESTED?.amount)}
          tone={summary.REQUESTED?.count ? 'serious' : undefined} onClick={() => setFilter('status', 'REQUESTED')} />
        <StatTile label="Being paid" value={count(summary.PROCESSING?.count)} sub={rupees(summary.PROCESSING?.amount)} onClick={() => setFilter('status', 'PROCESSING')} />
        <StatTile label="Paid" value={count(summary.PAID?.count)} sub={rupees(summary.PAID?.amount)} onClick={() => setFilter('status', 'PAID')} />
        <StatTile label="Failed or rejected" value={count((summary.FAILED?.count || 0) + (summary.REJECTED?.count || 0))}
          onClick={() => setFilter('status', 'FAILED')} />
        <StatTile label="Jobs held" value={count(resource.data?.held_jobs)} sub="Under investigation" tone={resource.data?.held_jobs ? 'serious' : undefined} />
      </div>

      {resource.data?.approval_required && (
        <Notice tone="info" className="mb-4">Every withdrawal waits for a finance admin before any money moves (Platform Settings).</Notice>
      )}
      {resource.data && !resource.data.can_pay && <div className="mb-3"><PermissionNote>Your role sees payouts with bank numbers hidden and can&apos;t pay them.</PermissionNote></div>}

      <FilterRow>
        {[['OPEN', 'Open'], ['REQUESTED', 'Waiting'], ['PROCESSING', 'Being paid'], ['PAID', 'Paid'], ['FAILED', 'Failed'], ['REJECTED', 'Rejected'], ['', 'All']].map(([value, label]) => (
          <Chip key={label} active={filters.status === value} onClick={() => setFilter('status', value)}>{label}</Chip>
        ))}
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Partner, phone, UTR or UPI ID" className="w-72" />
      </FilterRow>

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                empty="No withdrawals here."
                columns={[
                  { key: 'partner', header: 'Partner', render: (row) => <button type="button" className="text-left" onClick={() => inspect('partner', row.partner.id)}><p className="font-semibold hover:underline">{row.partner.name}</p><p className="text-xs text-slate-500">{row.partner.phone}</p></button> },
                  { key: 'amount', header: 'Amount', align: 'right', render: (row) => <span className="font-semibold">{rupees(row.amount)}</span> },
                  {
                    key: 'to', header: 'Paid to', render: (row) => (
                      <div className="text-xs">
                        <p className="font-semibold">{row.method === 'ROUTE' ? 'Verified bank (Route)' : row.method === 'UPI' ? 'UPI' : 'Bank transfer'}</p>
                        <p className="text-slate-500">{row.method === 'UPI' ? row.upi_id : `${row.account_holder || ''} ${row.account_number || (row.account_last4 ? `••••${row.account_last4}` : '')} ${row.ifsc || ''}`}</p>
                      </div>
                    )
                  },
                  {
                    key: 'status', header: 'Status', render: (row) => (
                      <div className="flex flex-col items-start gap-1">
                        <StatusBadge value={row.status} table={withdrawalStatus} />
                        {row.utr && <span className="text-[11px] font-mono text-slate-500">{`UTR ${row.utr}`}</span>}
                        {row.rejection_reason && <span className="text-[11px] text-[#9b2020]">{row.rejection_reason}</span>}
                        {row.status === 'PAID' && (row.in_ledger ? <Badge tone="good">In ledger</Badge> : <Badge tone="warning">Not in ledger</Badge>)}
                      </div>
                    )
                  },
                  { key: 'jobs', header: 'Jobs', align: 'right', render: (row) => <button type="button" className="text-[#1c5cab] font-semibold hover:underline" onClick={() => setViewing(row)}>{row.jobs}</button> },
                  { key: 'when', header: 'Asked', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.requested_at)}</span> },
                  {
                    key: 'actions', header: '', render: (row) => (row.status === 'REQUESTED' && can('finance') ? (
                      <div className="flex flex-wrap gap-1">
                        <Button size="sm" variant="good" icon={Send} onClick={() => approve(row)}>Approve</Button>
                        <Button size="sm" icon={CircleCheck} onClick={() => markPaid(row)}>Paid by hand</Button>
                        <Button size="sm" variant="ghost" icon={Ban} onClick={() => reject(row)}>Reject</Button>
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

      <Jobs withdrawal={viewing} onClose={() => setViewing(null)} />
    </>
  );
}
