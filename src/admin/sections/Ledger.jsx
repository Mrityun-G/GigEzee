import React, { useState } from 'react';
import { DatabaseBackup, Plus, Scale } from 'lucide-react';
import { adminFetch } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useStaff } from '../context';
import {
  Badge, Button, Card, DataTable, Field, FilterRow, Input, Loaded, Modal, Notice, PageHeader, Pagination,
  PermissionNote, SearchInput, Select, StatTile, useDialog, useToast
} from '../ui';
import { ExportButtons } from './Payments';
import { count, dateTime, rupees, sentence } from '../format';

const Adjustment = ({ open, onClose, accounts, onDone }) => {
  const toast = useToast();
  const [form, setForm] = useState({ debit_account: 'GATEWAY', credit_account: 'PLATFORM_COMMISSION', amount: '', reason: '', partner_id: '', booking_id: '' });
  const [busy, setBusy] = useState(false);
  const set = (key) => (event) => setForm((previous) => ({ ...previous, [key]: event.target.value }));
  const needsPartner = [form.debit_account, form.credit_account].includes('PARTNER_PAYABLE');

  const save = async () => {
    setBusy(true);

    try {
      const result = await adminFetch('/admin/ledger/adjustments', {
        method: 'POST',
        body: { ...form, amount: Number(form.amount), partner_id: form.partner_id || null, booking_id: form.booking_id || null }
      });
      toast(`Posted ${result.journal_ref}.`, 'good');
      onDone();
      onClose();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Post an adjustment"
      width={560}
      footer={(
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={busy} onClick={save} disabled={!Number(form.amount) || form.reason.trim().length < 5}>Post</Button>
        </>
      )}
    >
      <p className="text-sm text-slate-600 mb-3">
        The ledger is never edited. A mistake is corrected with a new journal that debits one account and credits another by the same amount. It is recorded with your name.
      </p>
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="Debit"><Select value={form.debit_account} onChange={set('debit_account')}>{accounts.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}</Select></Field>
        <Field label="Credit"><Select value={form.credit_account} onChange={set('credit_account')}>{accounts.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}</Select></Field>
        <Field label="Amount (₹)"><Input type="number" min="0.01" step="0.01" value={form.amount} onChange={set('amount')} /></Field>
        <Field label="Booking ID (optional)"><Input value={form.booking_id} onChange={set('booking_id')} /></Field>
        {needsPartner && <Field label="Partner ID" className="sm:col-span-2"><Input value={form.partner_id} onChange={set('partner_id')} placeholder="Required when a partner's balance changes" /></Field>}
        <Field label="Reason" className="sm:col-span-2"><Input value={form.reason} onChange={set('reason')} maxLength={500} /></Field>
      </div>
    </Modal>
  );
};

export default function Ledger({ section }) {
  const { can } = useStaff();
  const toast = useToast();
  const ask = useDialog();
  const inspect = useInspect();
  const [adjusting, setAdjusting] = useState(false);
  const summary = useResource('/admin/ledger/summary');
  const [filters, setFilter] = usePagedFilters({ account: '', entry_type: '', q: '', from: '', to: '' });
  const q = useDebounced(filters.q);
  const lines = useResource('/admin/ledger', {
    account: filters.account, entry_type: filters.entry_type, q, from: filters.from, to: filters.to, page: filters.page, page_size: 50
  });

  const reload = () => {
    summary.reload();
    lines.reload();
  };

  const backfill = async () => {
    try {
      const preview = await adminFetch('/admin/ledger/backfill', { method: 'POST', body: { dry_run: true } });
      const total = preview.online_payments + preview.cash_payments + preview.withdrawals;

      if (!total) {
        toast('Everything is already in the ledger.', 'good');
        return;
      }

      const ok = await ask({
        title: 'Post historical money to the ledger?',
        message: `${count(preview.online_payments)} online payments, ${count(preview.cash_payments)} cash payments and ${count(preview.withdrawals)} paid withdrawals from before the ledger existed. Running it again posts nothing twice.`,
        confirmLabel: 'Post them'
      });

      if (ok) {
        await adminFetch('/admin/ledger/backfill', { method: 'POST', body: { dry_run: false } });
        toast('Historical money posted.', 'good');
        reload();
      }
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Every rupee as double-entry journals: each payment, payout, refund and correction debits one account and credits another by the same amount. Lines can't be edited or deleted; corrections are new journals."
        actions={(
          <>
            <ExportButtons kind="ledger" from={filters.from} to={filters.to} />
            {can('ledger') && <Button size="sm" icon={DatabaseBackup} onClick={backfill}>Backfill history</Button>}
            {can('ledger') && <Button size="sm" variant="primary" icon={Plus} onClick={() => setAdjusting(true)}>Adjustment</Button>}
          </>
        )}
      />

      <Loaded resource={summary}>
        {(data) => (
          <>
            {data.unbalanced.length > 0 ? (
              <Notice tone="critical" className="mb-4" title="Some journals don't balance">{data.unbalanced.map((row) => row.journal_ref).join(', ')}</Notice>
            ) : (
              <Notice tone="good" className="mb-4">{`All ${count(data.journals)} journals balance: total debits equal total credits.`}</Notice>
            )}
            <div className="grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3 mb-4">
              {data.accounts.map((account) => (
                <StatTile key={account.account} icon={Scale} label={account.label} value={rupees(account.balance, { compact: true })}
                  sub={`Dr ${rupees(account.debit, { compact: true })} · Cr ${rupees(account.credit, { compact: true })}`}
                  onClick={() => setFilter('account', account.account)} />
              ))}
            </div>
            {data.partners.length > 0 && (
              <Card title="What GigEzee owes each partner" subtitle="Partner payable by partner, largest first" className="mb-4">
                <DataTable dense rows={data.partners} rowKey="partner_id" onRowClick={(row) => inspect('partner', row.partner_id)} columns={[
                  { key: 'name', header: 'Partner', render: (row) => row.name || row.partner_id },
                  { key: 'owed', header: 'Owed', align: 'right', render: (row) => (row.owed < 0 ? <span className="text-[#9b2020]">{`${rupees(-row.owed)} owed to GigEzee`}</span> : rupees(row.owed)) }
                ]} />
              </Card>
            )}
          </>
        )}
      </Loaded>

      <FilterRow>
        <Select value={filters.account} onChange={(event) => setFilter('account', event.target.value)} className="w-auto" aria-label="Account">
          <option value="">Every account</option>
          {(lines.data?.accounts || []).map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
        </Select>
        <Select value={filters.entry_type} onChange={(event) => setFilter('entry_type', event.target.value)} className="w-auto" aria-label="Type">
          <option value="">Every type</option>
          {(lines.data?.entry_types || []).map((type) => <option key={type} value={type}>{sentence(type)}</option>)}
        </Select>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Journal reference or description" className="w-72" />
        <Field label="From" className="w-36"><Input type="date" value={filters.from} onChange={(event) => setFilter('from', event.target.value)} /></Field>
        <Field label="To" className="w-36"><Input type="date" value={filters.to} onChange={(event) => setFilter('to', event.target.value)} /></Field>
      </FilterRow>

      <Card>
        <Loaded resource={lines}>
          {(data) => (
            <>
              <DataTable
                dense
                rows={data.items}
                onRowClick={(row) => row.booking_id && inspect('booking', row.booking_id)}
                empty="No ledger lines match."
                columns={[
                  { key: 'when', header: 'Posted', render: (row) => <span className="text-xs whitespace-nowrap">{dateTime(row.created_at)}</span> },
                  { key: 'journal', header: 'Journal', render: (row) => <span className="font-mono text-[11px]">{row.journal_ref}</span> },
                  { key: 'type', header: 'Type', render: (row) => <Badge tone="neutral" icon={null}>{sentence(row.entry_type)}</Badge> },
                  { key: 'account', header: 'Account', render: (row) => row.account_label },
                  { key: 'debit', header: 'Debit', align: 'right', render: (row) => (row.debit ? rupees(row.debit) : '') },
                  { key: 'credit', header: 'Credit', align: 'right', render: (row) => (row.credit ? rupees(row.credit) : '') },
                  { key: 'desc', header: 'Description', render: (row) => <span className="text-xs text-slate-600">{row.description}</span> },
                  { key: 'by', header: 'By', render: (row) => <span className="text-xs text-slate-500">{row.created_by}</span> }
                ]}
              />
              <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.page_size} onPage={(page) => setFilter('page', page)} />
            </>
          )}
        </Loaded>
      </Card>

      {!can('ledger') && <div className="mt-3"><PermissionNote>Your role can read the ledger but not post to it.</PermissionNote></div>}
      <Adjustment open={adjusting} onClose={() => setAdjusting(false)} accounts={lines.data?.accounts || []} onDone={reload} />
    </>
  );
}
