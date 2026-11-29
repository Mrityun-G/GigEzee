import React from 'react';
import { Ban, CircleCheck, ExternalLink, FileText, RefreshCw } from 'lucide-react';
import { adminFetch, openProtectedFile } from '../api';
import { useResource } from '../hooks';
import { useInspect, useStaff } from '../context';
import {
  Badge, Button, Card, DataTable, EmptyState, Loaded, PageHeader, PermissionNote, StatTile, StatusBadge,
  useDialog, useToast
} from '../ui';
import { complaintStatus, count, dateOnly, dateTime, sentence, timeAgo } from '../format';

const ID_KINDS = [['aadhaar', 'Aadhaar'], ['pan', 'PAN card'], ['voter_id', 'Voter ID']];

export default function TrustSafety({ section }) {
  const { can } = useStaff();
  const inspect = useInspect();
  const toast = useToast();
  const ask = useDialog();
  const resource = useResource('/admin/escalations');

  const act = async (path, body, success) => {
    try {
      await adminFetch(path, { method: 'POST', body });
      toast(success, 'good');
      resource.reload();
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  const open = (path) => openProtectedFile(path).catch((error) => toast(error.message, 'critical'));

  const decide = async (partner, kind, status) => {
    const what = kind === 'id' ? 'ID documents' : 'police certificate';
    const path = `/admin/partners/${partner.id}/${kind === 'id' ? 'id-verification' : 'police-verification'}`;

    if (status === 'REJECTED') {
      const answer = await ask({
        title: `Reject ${partner.name}'s ${what}?`,
        message: 'They see this reason and can upload again.',
        confirmLabel: 'Reject',
        tone: 'danger',
        input: { label: 'Reason', required: true, minLength: 3, multiline: true }
      });
      if (answer) act(path, { status, reason: answer.text }, `${partner.name}'s ${what} rejected.`);
      return;
    }

    const ok = await ask({ title: `Approve ${partner.name}'s ${what}?`, confirmLabel: 'Approve' });
    if (ok) act(path, { status }, `${partner.name}'s ${what} approved.`);
  };

  const overturn = async (escalation) => {
    const answer = await ask({
      title: `Overturn ${escalation.partner_name}'s ${escalation.severity.toLowerCase()}?`,
      message: 'It stops counting against their reliability and suspension.',
      confirmLabel: 'Overturn',
      input: { label: 'Why', required: true, minLength: 3, multiline: true }
    });
    if (answer) act(`/admin/escalations/${escalation.id}/overturn`, { note: answer.text }, 'Overturned.');
  };

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Keeping customers safe: partner ID and police checks, complaints that need GigEzee to decide, warnings and strikes, and every partner's standing."
        actions={<Button icon={RefreshCw} loading={resource.refreshing} onClick={resource.reload}>Refresh</Button>}
      />

      <Loaded resource={resource}>
        {(data) => {
          const waiting = data.complaints.filter((item) => item.status === 'NEEDS_REVIEW');
          const activeStrikes = data.escalations.filter((item) => item.status === 'ACTIVE' && item.severity === 'STRIKE');
          const standing = [...data.partners].sort((a, b) => a.reliability_score - b.reliability_score);

          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <StatTile label="Complaints waiting for GigEzee" value={count(waiting.length)} tone={waiting.length ? 'serious' : undefined}
                  sub={`${count(data.complaints.length)} still open`} />
                <StatTile label="ID checks to review" value={count(data.id_verifications.length)} />
                <StatTile label="Police certificates to review" value={count(data.police_verifications.length)} />
                <StatTile label="Active strikes" value={count(activeStrikes.length)}
                  sub={`${count(data.partners.filter((p) => p.suspended).length)} suspended · ${count(data.partners.filter((p) => p.deactivated).length)} deactivated`} />
              </div>

              <Card title="ID checks waiting" subtitle="Aadhaar, PAN and Voter ID. Approving gives the partner the Verified tick customers see.">
                {data.id_verifications.length ? (
                  <ul className="divide-y divide-slate-100">
                    {data.id_verifications.map((partner) => (
                      <li key={partner.id} className="py-3 flex flex-wrap items-center gap-3">
                        <button type="button" className="font-semibold text-[#1c5cab] hover:underline" onClick={() => inspect('partner', partner.id)}>
                          {partner.name}
                        </button>
                        <div className="flex flex-wrap gap-1.5 flex-1">
                          {ID_KINDS.map(([kind, label]) => (partner.documents?.[kind] ? (
                            can('documents') ? (
                              <Button key={kind} size="sm" icon={FileText} onClick={() => open(`/partners/${partner.id}/id-documents/${kind}/file`)}>{label}</Button>
                            ) : <Badge key={kind} tone="neutral" icon={FileText}>{label}</Badge>
                          ) : <Badge key={kind} tone="warning">{`${label} missing`}</Badge>))}
                        </div>
                        {can('partners') ? (
                          <div className="flex gap-1.5">
                            <Button size="sm" variant="good" icon={CircleCheck} onClick={() => decide(partner, 'id', 'VERIFIED')}>Approve</Button>
                            <Button size="sm" icon={Ban} onClick={() => decide(partner, 'id', 'REJECTED')}>Reject</Button>
                          </div>
                        ) : <PermissionNote>Your role can&apos;t approve partners</PermissionNote>}
                      </li>
                    ))}
                  </ul>
                ) : <EmptyState title="No ID documents waiting." />}
              </Card>

              <Card title="Police certificates waiting" subtitle="Needed for services where the partner is alone with someone, such as Child Care.">
                {data.police_verifications.length ? (
                  <ul className="divide-y divide-slate-100">
                    {data.police_verifications.map((partner) => (
                      <li key={partner.id} className="py-3 flex flex-wrap items-center gap-3">
                        <button type="button" className="font-semibold text-[#1c5cab] hover:underline" onClick={() => inspect('partner', partner.id)}>
                          {partner.name}
                        </button>
                        <span className="text-xs text-slate-500 flex-1">
                          {partner.has_certificate ? `${partner.file_name} · uploaded ${dateOnly(partner.uploaded_at)}` : 'No certificate uploaded'}
                        </span>
                        {partner.has_certificate && can('documents') && (
                          <Button size="sm" icon={ExternalLink} onClick={() => open(`/partners/${partner.id}/police-certificate`)}>Open certificate</Button>
                        )}
                        {can('partners') && partner.has_certificate && (
                          <div className="flex gap-1.5">
                            <Button size="sm" variant="good" icon={CircleCheck} onClick={() => decide(partner, 'police', 'VERIFIED')}>Approve</Button>
                            <Button size="sm" icon={Ban} onClick={() => decide(partner, 'police', 'REJECTED')}>Reject</Button>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : <EmptyState title="No police certificates waiting." />}
              </Card>

              <Card title="Open complaints" subtitle="Open one to read both sides and uphold or dismiss it.">
                <DataTable
                  rows={data.complaints}
                  onRowClick={(row) => inspect('booking', row.booking_id)}
                  empty="No open complaints."
                  columns={[
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={complaintStatus} /> },
                    { key: 'reason', header: 'Problem', render: (row) => <span className="font-semibold">{row.reason_label}</span> },
                    { key: 'customer', header: 'Customer', render: (row) => row.customer_name },
                    { key: 'partner', header: 'Partner', render: (row) => row.partner_name },
                    { key: 'service', header: 'Service', render: (row) => row.service_title },
                    { key: 'due', header: 'Reply due', render: (row) => (row.status === 'OPEN' ? timeAgo(row.respond_by) : '—') },
                    { key: 'raised', header: 'Raised', render: (row) => dateTime(row.created_at) }
                  ]}
                />
              </Card>

              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="Warnings and strikes" subtitle="Latest 100. Overturned ones don't count.">
                  <DataTable
                    rows={data.escalations}
                    empty="None yet."
                    columns={[
                      { key: 'partner', header: 'Partner', render: (row) => <button type="button" className="font-semibold text-[#1c5cab] hover:underline" onClick={() => inspect('partner', row.partner_id)}>{row.partner_name}</button> },
                      { key: 'severity', header: 'Type', render: (row) => <Badge tone={row.severity === 'STRIKE' ? 'critical' : 'warning'}>{sentence(row.severity)}</Badge> },
                      { key: 'why', header: 'Why', render: (row) => <span className="text-xs">{row.source_label}</span> },
                      { key: 'when', header: 'When', render: (row) => dateOnly(row.created_at) },
                      {
                        key: 'state', header: '', render: (row) => (row.status !== 'ACTIVE'
                          ? <span className="text-xs text-slate-500">Overturned</span>
                          : can('trust') ? <Button size="sm" onClick={() => overturn(row)}>Overturn</Button> : null)
                      }
                    ]}
                    dense
                  />
                </Card>

                <Card title="Partner standing" subtitle="Least reliable first. Reliability is 100 minus points for recent warnings and strikes.">
                  <DataTable
                    rows={standing}
                    onRowClick={(row) => inspect('partner', row.id)}
                    empty="No partners yet."
                    columns={[
                      { key: 'name', header: 'Partner', render: (row) => <span className="font-semibold">{row.name}</span> },
                      { key: 'score', header: 'Reliability', align: 'right', render: (row) => count(row.reliability_score) },
                      {
                        key: 'state', header: 'Status', render: (row) => (row.deactivated
                          ? <Badge tone="critical">Deactivated</Badge>
                          : row.suspended ? <Badge tone="serious">{`Suspended until ${dateOnly(row.suspended_until)}`}</Badge>
                            : <Badge tone="good">Active</Badge>)
                      }
                    ]}
                    dense
                  />
                </Card>
              </div>
            </div>
          );
        }}
      </Loaded>
    </>
  );
}
