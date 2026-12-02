import React from 'react';
import { BadgeCheck, Ban, Eye, FileText, PlayCircle } from 'lucide-react';
import { adminFetch, openProtectedFile } from '../api';
import { useDebounced, usePagedFilters, useResource } from '../hooks';
import { useInspect, useRoute, useStaff } from '../context';
import {
  Badge, Button, Card, Chip, DataTable, FilterRow, Loaded, Notice, PageHeader, Pagination, PermissionNote,
  SearchInput, StatusBadge, useDialog, useToast
} from '../ui';
import { count, dateOnly, sentence, timeAgo, verificationStage } from '../format';

const STAGES = ['DOCUMENTS_SUBMITTED', 'UNDER_REVIEW', 'VERIFIED', 'REJECTED', 'REGISTERED'];
const DOCS = [['aadhaar', 'Aadhaar'], ['pan', 'PAN'], ['voter_id', 'Voter ID'], ['police', 'Police']];

export default function PartnerVerification({ section }) {
  const route = useRoute();
  const { can } = useStaff();
  const toast = useToast();
  const ask = useDialog();
  const inspect = useInspect();
  const [filters, setFilter] = usePagedFilters({ stage: route.query.stage || 'DOCUMENTS_SUBMITTED', police: '', q: '' });
  const q = useDebounced(filters.q);
  const resource = useResource('/admin/partner-verification', { stage: filters.stage, police: filters.police, q, page: filters.page, page_size: 25 });

  const act = async (path, body, success) => {
    try {
      await adminFetch(path, { method: 'POST', body });
      toast(success, 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const decide = async (row, kind, status) => {
    const reject = status === 'REJECTED';
    const answer = await ask({
      title: `${reject ? 'Reject' : 'Approve'} ${kind === 'id' ? 'the ID documents' : 'the police certificate'} of ${row.name}?`,
      message: kind === 'id' && !reject ? 'Customers will see the Verified Partner tick.' : reject ? 'The partner sees your reason and can upload again.' : undefined,
      confirmLabel: reject ? 'Reject' : 'Approve',
      tone: reject ? 'danger' : 'primary',
      input: reject ? { label: 'Reason (the partner sees it)', required: true, minLength: 3, multiline: true } : undefined
    });

    if (answer) {
      act(`/admin/partners/${row.id}/${kind === 'id' ? 'id-verification' : 'police-verification'}`,
        { status, reason: reject ? answer.text : null }, reject ? 'Rejected.' : 'Approved.');
    }
  };

  const openDocument = async (row, kind) => {
    try {
      await openProtectedFile(kind === 'police'
        ? `/partners/${row.id}/police-certificate`
        : `/partners/${row.id}/id-documents/${kind}/file`);
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const counts = resource.data?.counts || {};

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Registered → Documents submitted → Under review → Verified or Rejected. Opening a document is recorded in the audit trail; only roles with document access can open them."
      />

      {resource.data?.police_waiting > 0 && (
        <Notice tone="warning" className="mb-4">{`${count(resource.data.police_waiting)} police certificates are waiting for review.`}</Notice>
      )}

      <FilterRow>
        {STAGES.map((stage) => (
          <Chip key={stage} active={filters.stage === stage} count={counts[stage]} onClick={() => setFilter('stage', stage)}>
            {verificationStage(stage).label}
          </Chip>
        ))}
        <Chip active={filters.police === 'UNDER_REVIEW'} onClick={() => setFilter('police', filters.police === 'UNDER_REVIEW' ? '' : 'UNDER_REVIEW')}>Police certificate waiting</Chip>
        <SearchInput value={filters.q} onChange={(value) => setFilter('q', value)} placeholder="Name, email or phone" className="w-64" />
      </FilterRow>

      {resource.data && !resource.data.can_decide && <div className="mb-3"><PermissionNote>Your role can see the queue but not approve or reject.</PermissionNote></div>}

      <Card>
        <Loaded resource={resource}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                empty="Nobody at this stage."
                columns={[
                  { key: 'name', header: 'Partner', render: (row) => <button type="button" className="text-left" onClick={() => inspect('partner', row.id)}><p className="font-semibold hover:underline">{row.name}</p><p className="text-xs text-slate-500">{row.phone || row.email}</p></button> },
                  { key: 'stage', header: 'Stage', render: (row) => <div className="flex flex-col items-start gap-1"><StatusBadge value={row.stage} table={verificationStage} />{row.review_started_by && <span className="text-[11px] text-slate-500">{`by ${row.review_started_by}`}</span>}{row.id_rejection_reason && <span className="text-[11px] text-[#9b2020]">{row.id_rejection_reason}</span>}</div> },
                  {
                    key: 'docs', header: 'Documents', render: (row) => (
                      <div className="flex flex-wrap gap-1">
                        {DOCS.map(([kind, label]) => (row.documents[kind] ? (
                          data.can_open_documents
                            ? <Button key={kind} size="sm" variant="ghost" icon={FileText} onClick={() => openDocument(row, kind)}>{label}</Button>
                            : <Badge key={kind} tone="good" icon={null}>{label}</Badge>
                        ) : <Badge key={kind} tone="neutral" icon={null}>{`No ${label}`}</Badge>))}
                      </div>
                    )
                  },
                  { key: 'police', header: 'Police', render: (row) => <span className="text-xs">{sentence(row.police_verification_status)}</span> },
                  { key: 'bank', header: 'Bank account', render: (row) => <span className="text-xs">{`${sentence(row.bank_status)}${row.bank_last4 ? ` ••••${row.bank_last4}` : ''}`}</span> },
                  { key: 'since', header: 'Registered', render: (row) => <span className="text-xs whitespace-nowrap" title={dateOnly(row.registered_at)}>{timeAgo(row.registered_at)}</span> },
                  {
                    key: 'actions', header: '', render: (row) => (data.can_decide ? (
                      <div className="flex flex-wrap gap-1">
                        {row.stage === 'DOCUMENTS_SUBMITTED' && <Button size="sm" icon={PlayCircle} onClick={() => act(`/admin/partners/${row.id}/review/start`, undefined, 'Marked as under review by you.')}>Start review</Button>}
                        {['DOCUMENTS_SUBMITTED', 'UNDER_REVIEW', 'REJECTED'].includes(row.stage) && (
                          <>
                            <Button size="sm" variant="good" icon={BadgeCheck} onClick={() => decide(row, 'id', 'VERIFIED')}>Verify ID</Button>
                            <Button size="sm" variant="ghost" icon={Ban} onClick={() => decide(row, 'id', 'REJECTED')}>Reject ID</Button>
                          </>
                        )}
                        {row.police_verification_status === 'UNDER_REVIEW' && (
                          <>
                            <Button size="sm" icon={Eye} onClick={() => decide(row, 'police', 'VERIFIED')}>Approve police</Button>
                            <Button size="sm" variant="ghost" onClick={() => decide(row, 'police', 'REJECTED')}>Reject police</Button>
                          </>
                        )}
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
    </>
  );
}
