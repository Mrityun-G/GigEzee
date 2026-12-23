import React, { useState } from 'react';
import {
  Ban, BadgeCheck, CircleCheck, ExternalLink, FileText, MessageSquare, Phone, Radio,
  RotateCcw, ShieldAlert, Star, TriangleAlert, UserCheck, Users
} from 'lucide-react';
import { adminFetch, mediaUrl, openProtectedFile } from './api';
import { announceChange, useResource } from './hooks';
import { useInspect, useStaff } from './context';
import { AccountControls, BookingControls } from './marketplace';
import {
  Avatar, Badge, Button, Card, CopyButton, DataTable, EmptyState, ErrorState, JsonView, KeyValue,
  LinkButton, LoadingBlock, Mono, Notice, PermissionNote, Refreshing, StatTile, StatusBadge, SubHeading,
  Tabs, useDialog, useToast
} from './ui';
import {
  PORTALS, RELATIONS, bookingStatus, bytes, complaintStatus, count, dateOnly, dateTime, deviceName,
  emergencyStatus, partnerStatus, paymentStatus, payoutStatus, percent, providerLabel, rupees,
  sentence, shortId, timeAgo, urgencyLabel, verificationStatus, withdrawalStatus
} from './format';

const TITLES = {
  user: 'Customer account',
  partner: 'Partner',
  booking: 'Booking',
  diagnosis: 'AI diagnosis',
  emergency: 'Emergency request',
  jobRequest: 'Find a partner'
};

export const inspectorTitle = (type) => TITLES[type] || 'Details';

// Runs a staff action, says how it went and reloads the panel
const useAct = (reload) => {
  const toast = useToast();
  const ask = useDialog();

  const act = async (path, body, success, method = 'POST') => {
    try {
      await adminFetch(path, { method, body });
      toast(success, 'good');
      reload();
      // The list behind the panel shows the change too
      announceChange();
      return true;
    } catch (error) {
      toast(error.message, 'critical');
      return false;
    }
  };

  return { act, ask };
};

const Shell = ({ resource, children }) => {
  if (resource.loading) return <LoadingBlock />;
  if (resource.error && !resource.data) return <ErrorState error={resource.error} onRetry={resource.reload} />;
  if (!resource.data) return null;
  return <Refreshing active={resource.refreshing}>{children(resource.data)}</Refreshing>;
};

const Head = ({ avatar, name, lines, badges, children }) => (
  <div className="flex items-start gap-4 mb-5">
    {avatar !== undefined && <Avatar src={avatar} name={name} size={56} />}
    <div className="min-w-0 flex-1">
      <h2 className="text-xl font-extrabold text-[#0b1c30] break-words">{name}</h2>
      {lines?.filter(Boolean).map((line, index) => (
        <p key={index} className="text-sm text-slate-600 break-words">{line}</p>
      ))}
      {badges && <div className="flex flex-wrap gap-1.5 mt-2">{badges}</div>}
      {children}
    </div>
  </div>
);

const Stars = ({ rating }) => (
  <span className="inline-flex items-center gap-1 font-semibold">
    <Star size={13} className="text-[#eda100]" fill="#eda100" aria-hidden="true" />
    {rating}
  </span>
);

const signInColumns = [
  { key: 'when', header: 'When', render: (row) => dateTime(row.created_at) },
  { key: 'method', header: 'Method', render: (row) => providerLabel(row.provider) },
  { key: 'app', header: 'App', render: (row) => PORTALS[row.portal] || row.portal || '—' },
  { key: 'device', header: 'Device', render: (row) => <span title={row.user_agent || ''}>{deviceName(row.user_agent)}</span> },
  { key: 'verified', header: 'Email', render: (row) => (row.email_verified ? 'Verified' : 'Not verified') }
];

const DAYS = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun']];

const workingHoursText = (hours) => {
  if (!hours) return 'No fixed hours (bookable 8 AM to 8 PM)';
  const working = DAYS.filter(([key]) => hours[key]).map(([key, label]) => `${label} ${hours[key].start}–${hours[key].end}`);
  return working.length ? working.join(', ') : 'No working days set';
};

// ---------------------------------------------------------------------------
// Customer / user
// ---------------------------------------------------------------------------

const UserInspector = ({ id }) => {
  const resource = useResource(`/admin/users/${id}`);
  const inspect = useInspect();
  const [tab, setTab] = useState('bookings');

  return (
    <Shell resource={resource}>
      {(data) => {
        const { user, totals, firebase } = data;

        return (
          <>
            <Head
              avatar={user.avatar}
              name={user.name}
              lines={[
                user.email && <span>{user.email}<CopyButton value={user.email} label="Copy email" /></span>,
                user.phone && <span>{user.phone}<CopyButton value={user.phone} label="Copy phone" /></span>
              ]}
              badges={(
                <>
                  <Badge tone="info" icon={null}>{user.role === 'PARTNER' ? 'Partner account' : 'Customer'}</Badge>
                  {data.staff_role && <Badge tone="brand" icon={null}>{`Staff: ${data.staff_role_label}`}</Badge>}
                  {user.deleted && <Badge tone="neutral">Deleted account</Badge>}
                  {user.kind === 'ivr' && <Badge tone="neutral" icon={Phone}>Books by phone call</Badge>}
                </>
              )}
            >
              {data.partner_id && (
                <Button size="sm" className="mt-3" icon={Users} onClick={() => inspect('partner', data.partner_id)}>
                  Open partner profile
                </Button>
              )}
            </Head>

            <AccountControls user={user} isStaff={Boolean(data.staff_role)} onChanged={resource.reload} />

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
              <StatTile label="Bookings" value={count(totals.bookings)} />
              <StatTile label="Completed" value={count(totals.completed)} />
              <StatTile label="Spent" value={rupees(totals.spent, { compact: true })} />
              <StatTile label="Unpaid bills" value={count(totals.unpaid_bills)} tone={totals.unpaid_bills ? 'serious' : undefined} />
            </div>

            <Card title="Sign-in" subtitle="Passwords are checked by Firebase and never reach GigEzee.">
              <KeyValue items={[
                ['Signs in with', user.sign_in_label],
                ['Email verified', user.email_verified ? 'Yes' : 'No'],
                ['Last sign-in', user.last_sign_in_at ? `${dateTime(user.last_sign_in_at)} (${timeAgo(user.last_sign_in_at)})` : 'Not recorded'],
                ['Account created', dateTime(user.created_at)],
                ['App language', { en: 'English', ta: 'Tamil', kn: 'Kannada' }[user.language] || user.language],
                ['Notifications', user.notifications_enabled ? 'On' : 'Off'],
                ['Firebase UID', <Mono>{user.firebase_uid}</Mono>],
                ['GigEzee user ID', <Mono>{user.id}</Mono>]
              ]} />

              <SubHeading>Firebase&apos;s own record</SubHeading>
              {firebase.available && firebase.account ? (
                <KeyValue items={[
                  ['Sign-in methods', firebase.account.providers.map(providerLabel).join(', ') || '—'],
                  ['Email verified', firebase.account.email_verified ? 'Yes' : 'No'],
                  ['Created in Firebase', dateTime(firebase.account.created_at)],
                  ['Last Firebase sign-in', dateTime(firebase.account.last_sign_in_at)],
                  ['Login disabled', firebase.account.disabled ? 'Yes' : 'No'],
                  ['Phone on the login', firebase.account.phone_number || '—']
                ]} />
              ) : (
                <p className="text-sm text-slate-500">
                  {firebase.available ? 'No Firebase account for this user (phone-call customers have none).' : firebase.reason}
                </p>
              )}

              <SubHeading>Sign-in history</SubHeading>
              <DataTable columns={signInColumns} rows={data.sign_ins} empty="No sign-ins recorded yet. They're recorded from now on." dense />
            </Card>

            <div className="mt-4">
              <Tabs
                value={tab}
                onChange={setTab}
                tabs={[
                  { value: 'bookings', label: 'Bookings', count: data.bookings.length },
                  { value: 'reviews', label: 'Reviews', count: data.reviews.length },
                  { value: 'complaints', label: 'Complaints', count: data.complaints.length },
                  { value: 'notifications', label: 'Notifications', count: data.notifications.total },
                  { value: 'emergencies', label: 'Emergencies', count: data.emergencies.length },
                  { value: 'ai', label: 'AI photos', count: data.diagnoses.length },
                  { value: 'family', label: 'Booked for', count: data.booked_for.length },
                  { value: 'errors', label: 'App errors', count: data.client_errors.length }
                ]}
              />

              {tab === 'bookings' && (
                <DataTable
                  rows={data.bookings}
                  onRowClick={(row) => inspect('booking', row.id)}
                  columns={[
                    { key: 'service', header: 'Service', render: (row) => <span className="font-semibold">{row.service}</span> },
                    { key: 'partner', header: 'Partner', render: (row) => row.partner_name },
                    { key: 'when', header: 'When', render: (row) => dateTime(row.booking_time) },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={bookingStatus} /> },
                    { key: 'payment', header: 'Payment', render: (row) => <StatusBadge value={row.payment_status} table={paymentStatus} /> },
                    { key: 'total', header: 'Bill', align: 'right', render: (row) => rupees(row.total_amount) }
                  ]}
                  empty="No bookings yet."
                />
              )}

              {tab === 'reviews' && (
                <DataTable
                  rows={data.reviews}
                  onRowClick={(row) => inspect('booking', row.booking_id)}
                  columns={[
                    { key: 'rating', header: 'Rating', render: (row) => <Stars rating={row.rating} /> },
                    { key: 'partner', header: 'Partner', render: (row) => row.partner_name },
                    { key: 'service', header: 'Service', render: (row) => row.service },
                    { key: 'feedback', header: 'What they wrote', render: (row) => row.feedback || '—' },
                    { key: 'when', header: 'When', render: (row) => dateOnly(row.created_at) }
                  ]}
                  empty="No reviews yet."
                />
              )}

              {tab === 'complaints' && (
                <DataTable
                  rows={data.complaints}
                  onRowClick={(row) => inspect('booking', row.booking_id)}
                  columns={[
                    { key: 'reason', header: 'Reason', render: (row) => sentence(row.reason) },
                    { key: 'service', header: 'Service', render: (row) => row.service },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={complaintStatus} /> },
                    { key: 'when', header: 'Raised', render: (row) => dateOnly(row.created_at) }
                  ]}
                  empty="No complaints."
                />
              )}

              {tab === 'notifications' && (
                <>
                  <p className="text-xs text-slate-500 mb-2">{`${count(data.notifications.total)} in all, ${count(data.notifications.unread)} unread. Latest 20:`}</p>
                  <DataTable
                    rows={data.notifications.latest}
                    columns={[
                      { key: 'title', header: 'Notification', render: (row) => <span className="font-semibold">{row.title}</span> },
                      { key: 'app', header: 'App', render: (row) => (row.target === 'partner' ? 'Partner app' : 'Customer app') },
                      { key: 'read', header: 'Read', render: (row) => (row.unread ? <Badge tone="warning">Unread</Badge> : <Badge tone="good">Read</Badge>) },
                      { key: 'when', header: 'Sent', render: (row) => timeAgo(row.created_at) }
                    ]}
                    empty="No notifications."
                  />
                </>
              )}

              {tab === 'emergencies' && (
                <DataTable
                  rows={data.emergencies}
                  onRowClick={(row) => inspect('emergency', row.id)}
                  columns={[
                    { key: 'type', header: 'Service', render: (row) => row.service_type },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={emergencyStatus} /> },
                    { key: 'when', header: 'Raised', render: (row) => dateTime(row.created_at) }
                  ]}
                  empty="No emergency requests."
                />
              )}

              {tab === 'ai' && (
                <DataTable
                  rows={data.diagnoses}
                  onRowClick={(row) => inspect('diagnosis', row.id)}
                  columns={[
                    { key: 'photo', header: 'Photo', render: (row) => <img src={mediaUrl(row.photo_path)} alt="" className="w-12 h-12 rounded-[10px] object-cover bg-slate-100" loading="lazy" /> },
                    { key: 'service', header: 'Suggested', render: (row) => row.service_title || 'No service matched' },
                    { key: 'urgency', header: 'Urgency', render: (row) => <StatusBadge value={row.urgency} table={urgencyLabel} /> },
                    { key: 'booked', header: 'Booked', render: (row) => (row.booked ? 'Yes' : 'No') },
                    { key: 'when', header: 'When', render: (row) => dateTime(row.created_at) }
                  ]}
                  empty="No AI photo diagnoses."
                />
              )}

              {tab === 'family' && (
                <DataTable
                  rows={data.booked_for}
                  rowKey={(row) => `${row.relation}-${row.name}`}
                  columns={[
                    { key: 'name', header: 'Name', render: (row) => <span className="font-semibold">{row.name}</span> },
                    { key: 'relation', header: 'Who', render: (row) => RELATIONS[row.relation] || sentence(row.relation) },
                    { key: 'bookings', header: 'Bookings', align: 'right', render: (row) => count(row.bookings) },
                    { key: 'last', header: 'Last booked', render: (row) => dateOnly(row.last_at) }
                  ]}
                  empty="They have only booked for themselves."
                />
              )}

              {tab === 'errors' && (
                <DataTable
                  rows={data.client_errors}
                  columns={[
                    { key: 'message', header: 'Error', render: (row) => <span className="font-mono text-xs">{row.message}</span> },
                    { key: 'screen', header: 'Screen', render: (row) => row.screen || '—' },
                    { key: 'times', header: 'Times', align: 'right', render: (row) => count(row.times_seen) },
                    { key: 'last', header: 'Last seen', render: (row) => timeAgo(row.last_seen) }
                  ]}
                  empty="No app errors from this account."
                />
              )}
            </div>
          </>
        );
      }}
    </Shell>
  );
};

// ---------------------------------------------------------------------------
// Partner
// ---------------------------------------------------------------------------

const PartnerInspector = ({ id }) => {
  const resource = useResource(`/admin/partners/${id}`);
  const { can } = useStaff();
  const inspect = useInspect();
  const { act, ask } = useAct(resource.reload);
  const toast = useToast();
  const [tab, setTab] = useState('jobs');

  const decide = async (partner, kind, status) => {
    const path = `/admin/partners/${partner.id}/${kind === 'id' ? 'id-verification' : 'police-verification'}`;
    const what = kind === 'id' ? 'ID documents' : 'police certificate';

    if (status === 'REJECTED') {
      const answer = await ask({
        title: `Reject the ${what}?`,
        message: 'The partner sees this reason and can upload again.',
        confirmLabel: 'Reject',
        tone: 'danger',
        input: { label: 'Reason', required: true, minLength: 3, multiline: true }
      });
      if (!answer) return;
      act(path, { status, reason: answer.text }, `The ${what} were rejected.`);
    } else {
      const ok = await ask({
        title: `Approve the ${what}?`,
        message: kind === 'id'
          ? 'Customers will see the Verified Partner tick on this partner.'
          : 'They can then be booked for services that need police verification, such as Child Care.',
        confirmLabel: 'Approve'
      });
      if (ok) act(path, { status }, `The ${what} were approved.`);
    }
  };

  const deactivate = async (partner) => {
    const answer = await ask({
      title: 'Deactivate this partner?',
      message: 'Customers can no longer book them until they are reactivated. Jobs they already accepted can be finished.',
      confirmLabel: 'Deactivate',
      tone: 'danger',
      input: { label: 'Why (the partner sees this)', required: true, minLength: 3, multiline: true }
    });
    if (answer) act(`/admin/partners/${partner.id}/deactivate`, { reason: answer.text }, 'Partner deactivated.');
  };

  const reactivate = async (partner) => {
    const ok = await ask({ title: 'Reactivate this partner?', message: 'Customers will be able to book them again.', confirmLabel: 'Reactivate' });
    if (ok) act(`/admin/partners/${partner.id}/reactivate`, undefined, 'Partner reactivated.');
  };

  const escalate = async (partner) => {
    const answer = await ask({
      title: 'Add a warning or strike',
      message: 'Strikes lower their reliability score; too many in the window suspends them.',
      confirmLabel: 'Add to their record',
      tone: 'danger',
      choiceLabel: 'Severity',
      choices: [
        { value: '', label: 'Usual rule (first one is a warning)' },
        { value: 'WARNING', label: 'Warning' },
        { value: 'STRIKE', label: 'Strike' }
      ],
      input: { label: 'What happened', required: true, minLength: 3, multiline: true }
    });
    if (answer) {
      act('/admin/escalations', { partner_id: partner.id, reason: answer.text, severity: answer.choice || null }, 'Added to their record.');
    }
  };

  const overturn = async (escalation) => {
    const answer = await ask({
      title: `Overturn this ${escalation.severity.toLowerCase()}?`,
      confirmLabel: 'Overturn',
      input: { label: 'Why', required: true, minLength: 3, multiline: true }
    });
    if (answer) act(`/admin/escalations/${escalation.id}/overturn`, { note: answer.text }, 'Overturned.');
  };

  const openDocument = (document) => {
    openProtectedFile(document.path).catch((error) => toast(error.message, 'critical'));
  };

  return (
    <Shell resource={resource}>
      {(data) => {
        const { partner, user, earnings } = data;

        return (
          <>
            <Head
              avatar={user.avatar}
              name={user.name}
              lines={[
                user.phone && <span>{user.phone}<CopyButton value={user.phone} label="Copy phone" /></span>,
                user.email && <span>{user.email}<CopyButton value={user.email} label="Copy email" /></span>
              ]}
              badges={(
                <>
                  <StatusBadge value={partner.status} table={partnerStatus} />
                  {partner.present ? <Badge tone="good" icon={Radio}>Online now</Badge> : <Badge tone="neutral">Offline</Badge>}
                  {partner.is_verified && <Badge tone="good" icon={BadgeCheck}>Verified tick</Badge>}
                  <Badge tone={verificationStatus(partner.id_check_status).tone}>{`ID: ${verificationStatus(partner.id_check_status).label}`}</Badge>
                  <Badge tone={verificationStatus(partner.police_verification_status).tone}>{`Police: ${verificationStatus(partner.police_verification_status).label}`}</Badge>
                </>
              )}
            >
              <div className="flex flex-wrap gap-2 mt-3">
                <Button size="sm" icon={UserCheck} onClick={() => inspect('user', partner.user_id)}>Account & sign-ins</Button>
                {can('partners') && partner.id_check_status === 'UNDER_REVIEW' && (
                  <>
                    <Button size="sm" variant="good" icon={CircleCheck} onClick={() => decide(partner, 'id', 'VERIFIED')}>Approve ID</Button>
                    <Button size="sm" icon={Ban} onClick={() => decide(partner, 'id', 'REJECTED')}>Reject ID</Button>
                  </>
                )}
                {can('partners') && partner.police_verification_status === 'UNDER_REVIEW' && (
                  <>
                    <Button size="sm" variant="good" icon={CircleCheck} onClick={() => decide(partner, 'police', 'VERIFIED')}>Approve police check</Button>
                    <Button size="sm" icon={Ban} onClick={() => decide(partner, 'police', 'REJECTED')}>Reject police check</Button>
                  </>
                )}
                {can('trust') && <Button size="sm" icon={TriangleAlert} onClick={() => escalate(partner)}>Warning / strike</Button>}
                {can('partners') && (partner.status === 'DEACTIVATED'
                  ? <Button size="sm" variant="good" icon={RotateCcw} onClick={() => reactivate(partner)}>Reactivate</Button>
                  : <Button size="sm" variant="danger" icon={Ban} onClick={() => deactivate(partner)}>Deactivate</Button>)}
              </div>
              {partner.deactivation_reason && (
                <Notice tone="critical" className="mt-3" title="Deactivated">{partner.deactivation_reason}</Notice>
              )}
              {partner.id_rejection_reason && <Notice tone="serious" className="mt-3" title="ID documents rejected">{partner.id_rejection_reason}</Notice>}
              {partner.police_rejection_reason && <Notice tone="serious" className="mt-3" title="Police certificate rejected">{partner.police_rejection_reason}</Notice>}
            </Head>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
              <StatTile label="Rating" value={partner.reviews_count ? `${partner.rating.toFixed(1)}★` : '—'} sub={`${count(partner.reviews_count)} reviews`} />
              <StatTile label="Completion rate" value={percent(partner.completion_rate)} />
              <StatTile label="Reliability" value={count(partner.reliability_score)} sub="100 = no strikes" tone={partner.reliability_score < 60 ? 'serious' : undefined} />
              <StatTile label="Their share earned" value={rupees(earnings.partner_share, { compact: true })} sub={`${count(earnings.paid_jobs)} paid jobs`} />
            </div>

            <Card title="Documents" subtitle="Only staff can open these; customers never see them.">
              {data.documents.length ? (
                <ul className="divide-y divide-slate-100">
                  {data.documents.map((document) => (
                    <li key={document.document_type} className="flex items-center gap-3 py-2">
                      <FileText size={16} className="text-slate-400 shrink-0" aria-hidden="true" />
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-semibold">{document.label}</p>
                        <p className="text-xs text-slate-500 truncate">{`${document.file_name} · ${bytes(document.size_bytes)} · uploaded ${dateOnly(document.uploaded_at)}`}</p>
                      </div>
                      {can('documents')
                        ? <Button size="sm" icon={ExternalLink} onClick={() => openDocument(document)}>Open</Button>
                        : <PermissionNote>Your role can&apos;t open documents</PermissionNote>}
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-slate-500">Nothing uploaded yet.</p>}
              {data.missing_documents.length > 0 && (
                <p className="text-xs text-slate-500 mt-2">{`Still missing: ${data.missing_documents.join(', ')}`}</p>
              )}
            </Card>

            <Card title="Profile" className="mt-4">
              <KeyValue items={[
                ['Joined', dateTime(user.created_at)],
                ['Signs in with', user.sign_in_label],
                ['Experience', `${count(partner.experience_years)} years`],
                ['Vehicle', [partner.vehicle, partner.vehicle_number].filter(Boolean).join(' · ') || '—'],
                ['Travels up to', `${partner.service_radius_km} km`],
                ['Location', partner.latitude != null ? `${partner.latitude.toFixed(4)}, ${partner.longitude.toFixed(4)}` : 'Not shared yet'],
                ['Last seen', partner.last_seen_at ? timeAgo(partner.last_seen_at) : 'Never'],
                ['Suspended until', partner.suspended_until ? dateTime(partner.suspended_until) : '—'],
                ['Working hours', workingHoursText(partner.working_hours)],
                ['Days off', partner.days_off?.length ? partner.days_off.map(dateOnly).join(', ') : 'None coming up']
              ]} />
            </Card>

            <Card title="Services they offer" className="mt-4">
              <DataTable
                rows={data.skills}
                columns={[
                  { key: 'service', header: 'Service', render: (row) => <span className="font-semibold">{row.service}</span> },
                  { key: 'price', header: 'Their price', align: 'right', render: (row) => rupees(row.price) },
                  { key: 'base', header: 'Catalogue price', align: 'right', render: (row) => rupees(row.base_price) },
                  { key: 'exp', header: 'Experience', align: 'right', render: (row) => `${row.experience_years || 0} yrs` },
                  { key: 'active', header: 'Listed', render: (row) => (row.active ? <Badge tone="good">Listed</Badge> : <Badge tone="neutral">Off</Badge>) },
                  { key: 'police', header: 'Needs police check', render: (row) => (row.requires_police_verification ? 'Yes' : 'No') }
                ]}
                empty="No services listed, so they don't appear in search."
              />
            </Card>

            <Card title="Money" className="mt-4">
              <KeyValue columns={3} items={[
                ['Customers paid', rupees(earnings.customers_paid)],
                ['Their share', rupees(earnings.partner_share)],
                ['GigEzee commission', rupees(earnings.commission)],
                ['Cash jobs', count(earnings.cash_jobs)],
                ['Payout account', sentence(data.payout_account.status)],
                ['Bank', data.payout_account.bank_last4 ? `${data.payout_account.beneficiary_name || ''} ••••${data.payout_account.bank_last4} (${data.payout_account.ifsc || ''})` : '—']
              ]} />
              {Object.keys(earnings.by_payout_status).length > 0 && (
                <>
                  <SubHeading>Where their share is</SubHeading>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(earnings.by_payout_status).map(([status, amount]) => (
                      <Badge key={status} tone={payoutStatus(status).tone}>{`${payoutStatus(status).label}: ${rupees(amount)}`}</Badge>
                    ))}
                  </div>
                </>
              )}
              <SubHeading>Withdrawals</SubHeading>
              <DataTable
                rows={data.withdrawals}
                columns={[
                  { key: 'amount', header: 'Amount', align: 'right', render: (row) => rupees(row.amount) },
                  { key: 'to', header: 'To', render: (row) => (row.method === 'UPI' ? row.upi_id : `Bank ••••${row.account_last4 || ''}`) },
                  { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={withdrawalStatus} /> },
                  { key: 'utr', header: 'UTR', render: (row) => row.utr || '—' },
                  { key: 'when', header: 'Asked', render: (row) => dateTime(row.requested_at) }
                ]}
                empty="No withdrawals yet."
                dense
              />
            </Card>

            <div className="mt-4">
              <Tabs
                value={tab}
                onChange={setTab}
                tabs={[
                  { value: 'jobs', label: 'Jobs', count: data.jobs.length },
                  { value: 'reviews', label: 'Reviews', count: data.reviews.length },
                  { value: 'complaints', label: 'Complaints', count: data.complaints.length },
                  { value: 'record', label: 'Warnings & strikes', count: data.escalations.length },
                  { value: 'sign-ins', label: 'Sign-ins', count: data.sign_ins.length }
                ]}
              />

              {tab === 'jobs' && (
                <DataTable
                  rows={data.jobs}
                  onRowClick={(row) => inspect('booking', row.id)}
                  columns={[
                    { key: 'service', header: 'Service', render: (row) => <span className="font-semibold">{row.service}</span> },
                    { key: 'customer', header: 'Customer', render: (row) => row.customer_name },
                    { key: 'when', header: 'When', render: (row) => dateTime(row.booking_time) },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={bookingStatus} /> },
                    { key: 'payout', header: 'Their share', render: (row) => (row.payout_status ? <StatusBadge value={row.payout_status} table={payoutStatus} /> : '—') },
                    { key: 'total', header: 'Bill', align: 'right', render: (row) => rupees(row.total_amount) }
                  ]}
                  empty="No jobs yet."
                />
              )}

              {tab === 'reviews' && (
                <DataTable
                  rows={data.reviews}
                  onRowClick={(row) => inspect('booking', row.booking_id)}
                  columns={[
                    { key: 'rating', header: 'Rating', render: (row) => <Stars rating={row.rating} /> },
                    { key: 'customer', header: 'Customer', render: (row) => row.customer_name },
                    { key: 'feedback', header: 'What they wrote', render: (row) => row.feedback || '—' },
                    { key: 'when', header: 'When', render: (row) => dateOnly(row.created_at) }
                  ]}
                  empty="No reviews yet."
                />
              )}

              {tab === 'complaints' && (
                <DataTable
                  rows={data.complaints}
                  onRowClick={(row) => inspect('booking', row.booking_id)}
                  columns={[
                    { key: 'reason', header: 'Reason', render: (row) => sentence(row.reason) },
                    { key: 'customer', header: 'Customer', render: (row) => row.customer_name },
                    { key: 'status', header: 'Status', render: (row) => <StatusBadge value={row.status} table={complaintStatus} /> },
                    { key: 'when', header: 'Raised', render: (row) => dateOnly(row.created_at) }
                  ]}
                  empty="No complaints."
                />
              )}

              {tab === 'record' && (
                <DataTable
                  rows={data.escalations}
                  columns={[
                    { key: 'severity', header: 'Type', render: (row) => <Badge tone={row.severity === 'STRIKE' ? 'critical' : 'warning'}>{sentence(row.severity)}</Badge> },
                    { key: 'reason', header: 'Why', render: (row) => row.reason },
                    { key: 'status', header: 'Status', render: (row) => (row.status === 'ACTIVE' ? 'Counts' : `Overturned${row.overturn_note ? `: ${row.overturn_note}` : ''}`) },
                    { key: 'when', header: 'When', render: (row) => dateOnly(row.created_at) },
                    {
                      key: 'actions', header: '', render: (row) => (can('trust') && row.status === 'ACTIVE'
                        ? <Button size="sm" onClick={() => overturn(row)}>Overturn</Button> : null)
                    }
                  ]}
                  empty="A clean record."
                />
              )}

              {tab === 'sign-ins' && (
                <DataTable columns={signInColumns} rows={data.sign_ins} empty="No sign-ins recorded yet." dense />
              )}
            </div>
          </>
        );
      }}
    </Shell>
  );
};

// ---------------------------------------------------------------------------
// Booking: everything linked to one job
// ---------------------------------------------------------------------------

const PersonCard = ({ title, person, onOpen, extra }) => (
  <div className="rounded-2xl border border-slate-200 bg-white p-3.5">
    <p className="text-[11px] font-bold uppercase tracking-wide text-slate-500 mb-2">{title}</p>
    {person ? (
      <div className="flex items-center gap-2.5">
        <Avatar src={person.avatar} name={person.name} size={36} />
        <div className="min-w-0 flex-1">
          {onOpen ? <LinkButton onClick={onOpen}>{person.name}</LinkButton> : <p className="font-semibold">{person.name}</p>}
          <p className="text-xs text-slate-500 truncate">{[person.phone, person.email].filter(Boolean).join(' · ')}</p>
          {extra}
        </div>
      </div>
    ) : <p className="text-sm text-slate-500">—</p>}
  </div>
);

const ChatTranscript = ({ bookingId }) => {
  const resource = useResource(`/admin/bookings/${bookingId}/chat`, undefined, { followChanges: false });

  return (
    <Shell resource={resource}>
      {(data) => (data.items.length ? (
        <ol className="space-y-2 max-h-96 overflow-y-auto admin-scroll pr-1">
          {data.items.map((message) => (
            <li key={message.id} className={message.sender === 'partner' ? 'flex justify-end' : 'flex'}>
              <div className={message.sender === 'partner' ? 'max-w-[80%] rounded-2xl bg-[#e8f0fb] px-3 py-2' : 'max-w-[80%] rounded-2xl bg-white border border-slate-200 px-3 py-2'}>
                <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                  {`${message.sender === 'partner' ? 'Partner' : 'Customer'} · ${message.ts ? dateTime(new Date(message.ts).toISOString()) : message.time || ''}`}
                </p>
                {message.type === 'video' && message.video_url && (
                  <a href={message.video_url} target="_blank" rel="noreferrer" className="text-sm text-[#1c5cab] font-semibold">Video clip</a>
                )}
                {message.type === 'call' && (
                  <p className="text-sm">{`Video call: ${message.call_result || 'ended'}${message.duration_sec ? ` (${Math.round(message.duration_sec / 60)} min)` : ''}`}</p>
                )}
                {message.text && <p className="text-sm whitespace-pre-wrap break-words">{message.text}</p>}
              </div>
            </li>
          ))}
        </ol>
      ) : <EmptyState title="No messages in this chat." />)}
    </Shell>
  );
};

const LiveOrder = ({ bookingId }) => {
  const resource = useResource(`/admin/bookings/${bookingId}/live`);

  return (
    <Shell resource={resource}>
      {(data) => (
        <>
          <p className="text-xs text-slate-500 mb-2">The order as Firebase has it right now. Arrival and completion codes are left out.</p>
          <JsonView value={data.order} />
        </>
      )}
    </Shell>
  );
};

const BookingInspector = ({ id }) => {
  const resource = useResource(`/admin/bookings/${id}`);
  const { can } = useStaff();
  const inspect = useInspect();
  const { act, ask } = useAct(resource.reload);
  const [firebasePanel, setFirebasePanel] = useState(null);

  const decideComplaint = async (complaint, decision) => {
    const answer = await ask({
      title: decision === 'UPHOLD' ? 'Uphold the complaint?' : 'Dismiss the complaint?',
      message: decision === 'UPHOLD'
        ? 'The partner gets a warning or strike on their record.'
        : 'The complaint closes with no penalty for the partner.',
      confirmLabel: decision === 'UPHOLD' ? 'Uphold' : 'Dismiss',
      tone: decision === 'UPHOLD' ? 'danger' : 'primary',
      ...(decision === 'UPHOLD' ? {
        choiceLabel: 'Penalty',
        choices: [
          { value: '', label: 'Usual rule (first one is a warning)' },
          { value: 'WARNING', label: 'Warning' },
          { value: 'STRIKE', label: 'Strike' }
        ]
      } : {}),
      input: { label: 'Note for the record (optional)', multiline: true }
    });

    if (answer) {
      act(`/admin/complaints/${complaint.id}/decide`, { decision, severity: answer.choice || null, note: answer.text || '' },
        decision === 'UPHOLD' ? 'Complaint upheld.' : 'Complaint dismissed.');
    }
  };

  return (
    <Shell resource={resource}>
      {(data) => {
        const { booking, detail, payment, payout } = data;
        const split = payment.split;
        const tax = (payment.cgst || 0) + (payment.sgst || 0);

        return (
          <>
            <Head
              name={data.service?.title || 'Booking'}
              lines={[
                `Booked ${dateTime(booking.created_at)} · for ${dateTime(booking.booking_time)}`,
                booking.address
              ]}
              badges={(
                <>
                  <StatusBadge value={booking.status} table={bookingStatus} />
                  {detail?.step_label && detail.step_label !== bookingStatus(booking.status).label && (
                    <Badge tone="neutral" icon={null}>{detail.step_label}</Badge>
                  )}
                  <StatusBadge value={payment.status} table={paymentStatus} />
                  <Badge tone="neutral" icon={null}>{payment.method === 'CASH' ? 'Cash' : 'Online'}</Badge>
                  {detail?.source === 'PHONE' && <Badge tone="info" icon={Phone}>Phone booking</Badge>}
                </>
              )}
            >
              <p className="text-xs text-slate-500 mt-2">
                {'Booking '}<Mono>{booking.id}</Mono><CopyButton value={booking.id} label="Copy booking ID" />
                {detail?.firebase_order_id && (
                  <>{' · Firebase order '}<Mono>{detail.firebase_order_id}</Mono><CopyButton value={detail.firebase_order_id} label="Copy order ID" /></>
                )}
              </p>
            </Head>

            <BookingControls bookingId={booking.id} onChanged={resource.reload} />

            <div className="grid sm:grid-cols-2 gap-3 mb-4">
              <PersonCard title="Customer" person={data.customer} onOpen={() => inspect('user', data.customer.id)} />
              <PersonCard title="Partner" person={data.partner} onOpen={() => inspect('partner', data.partner.id)} />
              {data.booked_for && (
                <PersonCard
                  title={`Booked for ${RELATIONS[data.booked_for.relation]?.toLowerCase() || 'someone else'}`}
                  person={{ name: data.booked_for.name, phone: data.booked_for.phone }}
                  extra={(
                    <p className="text-xs text-slate-600 mt-1">
                      {[data.booked_for.age != null && `Age ${data.booked_for.age}`, data.booked_for.address, data.booked_for.notes].filter(Boolean).join(' · ')}
                    </p>
                  )}
                />
              )}
            </div>

            <Card title="The bill and who gets what">
              <KeyValue columns={3} items={[
                ['Service price', rupees(split.service_price)],
                ['Extra parts', rupees(split.extras)],
                ['Trust fee', rupees(split.trust_fee)],
                ['GST', tax ? `${rupees(tax)} (${payment.gst_percent}%)` : 'None'],
                ['Total bill', <span className="font-bold">{rupees(booking.total_amount)}</span>],
                ['Paid', payment.status === 'PAID' ? `${rupees(payment.amount_paid)} on ${dateTime(payment.paid_at)}` : 'Not yet'],
                ['GigEzee keeps', `${rupees(split.gigezee_share)} (trust fee + ${split.commission_percent}% commission)`],
                ['Partner gets', rupees(split.partner_payout)],
                ['Split', payment.split_saved ? 'Saved at payment' : 'What it will be once paid'],
                ['Razorpay order', payment.razorpay_order_id ? <Mono>{payment.razorpay_order_id}</Mono> : '—'],
                ['Razorpay payment', payment.razorpay_payment_id ? <Mono>{payment.razorpay_payment_id}</Mono> : '—'],
                ['GSTIN on the bill', payment.gstin || '—']
              ]} />

              {payout && (
                <>
                  <SubHeading>The partner&apos;s share</SubHeading>
                  <KeyValue columns={3} items={[
                    ['Status', <StatusBadge value={payout.status} table={payoutStatus} />],
                    ['Sent', payout.sent_at ? dateTime(payout.sent_at) : '—'],
                    ['In their bank', payout.settled_at ? dateTime(payout.settled_at) : '—'],
                    ['Razorpay transfer', payout.razorpay_transfer_id ? <Mono>{payout.razorpay_transfer_id}</Mono> : '—'],
                    ['Bank reference (UTR)', payout.utr || '—'],
                    ['Withdrawn as', payout.withdrawal ? `${rupees(payout.withdrawal.amount)} withdrawal, ${withdrawalStatus(payout.withdrawal.status).label.toLowerCase()}` : '—']
                  ]} />
                  {payout.error && <Notice tone="critical" className="mt-3">{payout.error}</Notice>}
                </>
              )}

              {data.extra_charges.length > 0 && (
                <>
                  <SubHeading>Extra parts</SubHeading>
                  <DataTable
                    rows={data.extra_charges}
                    columns={[
                      { key: 'item', header: 'Part', render: (row) => row.item },
                      { key: 'amount', header: 'Cost', align: 'right', render: (row) => rupees(row.amount) },
                      { key: 'status', header: 'Customer said', render: (row) => sentence(row.status) },
                      { key: 'photo', header: 'Photo', render: (row) => (row.photo_url ? <a href={mediaUrl(row.photo_url)} target="_blank" rel="noreferrer" className="text-[#1c5cab] font-semibold">View</a> : '—') }
                    ]}
                    dense
                  />
                </>
              )}
            </Card>

            <Card title="What happened" className="mt-4">
              <ol className="relative border-l border-slate-200 ml-2 space-y-3">
                {data.timeline.map((event) => (
                  <li key={`${event.label}-${event.at}`} className="ml-4">
                    <span className="absolute -left-[5px] mt-1.5 w-2.5 h-2.5 rounded-full bg-[#2a78d6] ring-2 ring-white" aria-hidden="true" />
                    <p className="text-sm text-[#0b1c30]">{event.label}</p>
                    <p className="text-xs text-slate-500">{dateTime(event.at)}</p>
                  </li>
                ))}
              </ol>
            </Card>

            {(data.review || data.complaint || data.escalations.length > 0) && (
              <Card title="Rating, complaint and penalties" className="mt-4">
                {data.review && (
                  <div className="mb-3">
                    <Stars rating={data.review.rating} />
                    <span className="text-sm text-slate-600 ml-2">{data.review.feedback || 'No comment.'}</span>
                  </div>
                )}
                {data.complaint && (
                  <div className="rounded-2xl border border-slate-200 p-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-semibold">{sentence(data.complaint.reason)}</p>
                      <StatusBadge value={data.complaint.status} table={complaintStatus} />
                    </div>
                    <KeyValue items={[
                      ['Customer wrote', data.complaint.description || '—'],
                      ["Partner's reply", data.complaint.partner_response || '—'],
                      ['Reply due', dateTime(data.complaint.respond_by)],
                      ['GigEzee note', data.complaint.admin_note || '—']
                    ]} />
                    {['OPEN', 'RESPONDED', 'NEEDS_REVIEW'].includes(data.complaint.status) && (
                      can('trust') ? (
                        <div className="flex gap-2 mt-3">
                          <Button size="sm" variant="danger" icon={ShieldAlert} onClick={() => decideComplaint(data.complaint, 'UPHOLD')}>Uphold</Button>
                          <Button size="sm" onClick={() => decideComplaint(data.complaint, 'DISMISS')}>Dismiss</Button>
                        </div>
                      ) : <div className="mt-3"><PermissionNote>Your role can&apos;t decide complaints</PermissionNote></div>
                    )}
                  </div>
                )}
                {data.escalations.map((escalation) => (
                  <Notice key={escalation.id} tone={escalation.severity === 'STRIKE' ? 'critical' : 'warning'} className="mt-3"
                    title={`${sentence(escalation.severity)}${escalation.status === 'OVERTURNED' ? ' (overturned)' : ''}`}>
                    {escalation.reason}
                  </Notice>
                ))}
              </Card>
            )}

            {(data.photos.length > 0 || detail?.repair_photo_url || data.diagnosis) && (
              <Card title="Photos and AI" className="mt-4">
                <div className="flex flex-wrap gap-3">
                  {data.photos.map((photo) => (
                    <a key={photo.id} href={mediaUrl(photo.path)} target="_blank" rel="noreferrer" className="block">
                      <img src={mediaUrl(photo.path)} alt={`${photo.label} photo`} className="w-28 h-28 rounded-[12px] object-cover bg-slate-100" loading="lazy" />
                      <p className="text-xs text-slate-500 mt-1">{photo.label === 'repair' ? 'Finished repair' : 'Part'}</p>
                    </a>
                  ))}
                  {!data.photos.length && detail?.repair_photo_url && (
                    <a href={mediaUrl(detail.repair_photo_url)} target="_blank" rel="noreferrer">
                      <img src={mediaUrl(detail.repair_photo_url)} alt="Finished repair" className="w-28 h-28 rounded-[12px] object-cover bg-slate-100" loading="lazy" />
                    </a>
                  )}
                </div>
                {data.diagnosis && (
                  <div className="mt-3 flex items-center gap-3 rounded-2xl border border-slate-200 p-3">
                    <img src={mediaUrl(data.diagnosis.photo_path)} alt="" className="w-14 h-14 rounded-[10px] object-cover bg-slate-100" loading="lazy" />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-semibold">{`GigEzee AI suggested ${data.diagnosis.service_title || 'no service'}`}</p>
                      <p className="text-xs text-slate-500 truncate">{data.diagnosis.member_note || 'No note'}</p>
                    </div>
                    <Button size="sm" onClick={() => inspect('diagnosis', data.diagnosis.id)}>Open</Button>
                  </div>
                )}
              </Card>
            )}

            {detail?.firebase_order_id && (
              <Card title="Live order and chat" subtitle="Read from Firebase when you ask; nothing is copied here." className="mt-4">
                <div className="flex flex-wrap gap-2 mb-3">
                  <Button size="sm" icon={Radio} onClick={() => setFirebasePanel('live')}>Live order</Button>
                  {can('communications')
                    ? <Button size="sm" icon={MessageSquare} onClick={() => setFirebasePanel('chat')}>Customer ↔ partner chat</Button>
                    : <PermissionNote>Your role can&apos;t read chats</PermissionNote>}
                </div>
                {firebasePanel === 'live' && <LiveOrder bookingId={booking.id} />}
                {firebasePanel === 'chat' && <ChatTranscript bookingId={booking.id} />}
              </Card>
            )}
          </>
        );
      }}
    </Shell>
  );
};

// ---------------------------------------------------------------------------
// AI diagnosis
// ---------------------------------------------------------------------------

const DiagnosisInspector = ({ id }) => {
  const resource = useResource(`/admin/ai/${id}`);
  const inspect = useInspect();
  const [raw, setRaw] = useState(false);

  return (
    <Shell resource={resource}>
      {(data) => {
        const result = data.result || {};

        return (
          <>
            <div className="grid sm:grid-cols-[220px_minmax(0,1fr)] gap-5 mb-4">
              <a href={mediaUrl(data.photo_path)} target="_blank" rel="noreferrer">
                <img src={mediaUrl(data.photo_path)} alt="The photo the member sent" className="w-full aspect-square rounded-2xl object-cover bg-slate-100" />
              </a>
              <div>
                <h2 className="text-xl font-extrabold text-[#0b1c30]">{result.appliance || 'Photo diagnosis'}</h2>
                <div className="flex flex-wrap gap-1.5 mt-2">
                  <Badge tone="info" icon={null}>{result.service_title || data.result?.service_title || 'No service matched'}</Badge>
                  <StatusBadge value={result.urgency} table={urgencyLabel} />
                  {result.confidence && <Badge tone="neutral" icon={null}>{`${sentence(result.confidence)} confidence`}</Badge>}
                  {data.fake && <Badge tone="warning">Canned test answer</Badge>}
                </div>
                <KeyValue items={[
                  ['Member', data.member ? <LinkButton onClick={() => inspect('user', data.member.id)}>{data.member.name}</LinkButton> : '—'],
                  ['When', dateTime(data.created_at)],
                  ['Language', { en: 'English', ta: 'Tamil', kn: 'Kannada' }[data.language] || data.language],
                  ['Photo', `${data.photo_type} · ${bytes(data.photo_size_bytes)}`],
                  ['Booked', data.booking ? <LinkButton onClick={() => inspect('booking', data.booking.id)}>{`Yes: ${bookingStatus(data.booking.status).label}`}</LinkButton> : 'No booking yet'],
                  ['What they said', data.member_note || '—']
                ]} />
              </div>
            </div>

            {result.safety_warning && <Notice tone="critical" title="Safety warning shown">{result.safety_warning}</Notice>}
            {result.photo_problem && <Notice tone="warning" title="Photo problem" className="mt-3">{result.photo_problem}</Notice>}

            <Card title="What the AI said" className="mt-4">
              <SubHeading>Likely causes</SubHeading>
              <ul className="space-y-2">
                {(result.likely_causes || []).map((cause) => (
                  <li key={cause.cause} className="rounded-[12px] border border-slate-200 p-3">
                    <div className="flex items-center gap-2">
                      <p className="font-semibold text-sm">{cause.cause}</p>
                      <Badge tone={cause.likelihood === 'high' ? 'serious' : cause.likelihood === 'medium' ? 'warning' : 'neutral'} icon={null}>
                        {`${sentence(cause.likelihood)} likelihood`}
                      </Badge>
                    </div>
                    <p className="text-xs text-slate-600 mt-0.5">{cause.why}</p>
                  </li>
                ))}
              </ul>
              {result.questions_for_member?.length > 0 && (
                <>
                  <SubHeading>Questions for the member</SubHeading>
                  <ul className="list-disc pl-5 text-sm space-y-1">
                    {result.questions_for_member.map((question) => <li key={question}>{question}</li>)}
                  </ul>
                </>
              )}
              <SubHeading>Summary for the partner</SubHeading>
              <p className="text-sm">{result.summary_for_partner || '—'}</p>

              <button type="button" onClick={() => setRaw((value) => !value)} className="text-xs font-semibold text-[#1c5cab] mt-4">
                {raw ? 'Hide the raw answer' : 'Show the raw answer'}
              </button>
              {raw && <div className="mt-2"><JsonView value={result} /></div>}
            </Card>
          </>
        );
      }}
    </Shell>
  );
};

// ---------------------------------------------------------------------------
// Emergency
// ---------------------------------------------------------------------------

const EmergencyInspector = ({ id }) => {
  const resource = useResource(`/admin/emergencies/${id}`);
  const nearby = useResource(`/admin/emergencies/${id}/nearby-partners`);
  const { can } = useStaff();
  const inspect = useInspect();
  const reloadBoth = () => {
    resource.reload();
    nearby.reload();
  };
  const { act, ask } = useAct(reloadBoth);

  const setStatus = async (status) => {
    const answer = await ask({
      title: `Mark it ${emergencyStatus(status).label.toLowerCase()}?`,
      confirmLabel: 'Save',
      input: { label: 'Note (optional)', multiline: true }
    });
    if (answer) act(`/admin/emergencies/${id}/status`, { status, note: answer.text || null }, 'Emergency updated.');
  };

  const assign = async (partner) => {
    const ok = await ask({
      title: `Send ${partner.name}?`,
      message: partner.phone ? `Call them on ${partner.phone} to tell them.` : 'Contact them to tell them.',
      confirmLabel: 'Assign'
    });
    if (ok) act(`/emergency/${id}/assign/${partner.id}`, undefined, `${partner.name} assigned.`, 'PATCH');
  };

  return (
    <Shell resource={resource}>
      {(data) => (
        <>
          <Head
            name={`${data.service_type} emergency`}
            lines={[`Raised ${dateTime(data.created_at)}${data.minutes_open != null ? ` · open for ${data.minutes_open} min` : ''}`, data.address]}
            badges={(
              <>
                <StatusBadge value={data.status} table={emergencyStatus} />
                <Badge tone={data.priority === 'HIGH' ? 'critical' : 'warning'}>{`${sentence(data.priority)} priority`}</Badge>
              </>
            )}
          >
            {can('emergency') && !['RESOLVED', 'CANCELLED'].includes(data.status) && (
              <div className="flex flex-wrap gap-2 mt-3">
                <Button size="sm" onClick={() => setStatus('IN_PROGRESS')}>In progress</Button>
                <Button size="sm" variant="good" onClick={() => setStatus('RESOLVED')}>Resolved</Button>
                <Button size="sm" onClick={() => setStatus('CANCELLED')}>Cancel</Button>
              </div>
            )}
          </Head>

          <Card title="Details">
            <KeyValue items={[
              ['Customer', data.customer ? <LinkButton onClick={() => inspect('user', data.customer.id)}>{data.customer.name}</LinkButton> : '—'],
              ['Customer phone', data.customer?.phone || '—'],
              ['What they said', data.description || '—'],
              ['Location', data.latitude != null ? `${data.latitude.toFixed(5)}, ${data.longitude.toFixed(5)}` : 'Not shared'],
              ['Assigned partner', data.assigned_partner ? <LinkButton onClick={() => inspect('partner', data.assigned_partner.id)}>{data.assigned_partner.name}</LinkButton> : 'Nobody yet'],
              ['Last update', dateTime(data.updated_at)]
            ]} />
          </Card>

          <Card title="Partners who could go" subtitle="Online partners offering this service first, then nearest." className="mt-4">
            <Shell resource={nearby}>
              {(list) => (
                <DataTable
                  rows={list.items}
                  columns={[
                    { key: 'name', header: 'Partner', render: (row) => <LinkButton onClick={() => inspect('partner', row.id)}>{row.name}</LinkButton> },
                    { key: 'online', header: 'Online', render: (row) => (row.present ? <Badge tone="good">Online</Badge> : <Badge tone="neutral">Offline</Badge>) },
                    { key: 'distance', header: 'Distance', align: 'right', render: (row) => (row.distance_km != null ? `${row.distance_km} km` : '—') },
                    { key: 'skills', header: 'Offers', render: (row) => (row.matches_service ? <Badge tone="info" icon={null}>This service</Badge> : <span className="text-xs text-slate-500">{row.skills.slice(0, 2).join(', ') || '—'}</span>) },
                    {
                      key: 'assign', header: '', render: (row) => (can('emergency') && !['RESOLVED', 'CANCELLED'].includes(data.status)
                        ? <Button size="sm" onClick={() => assign(row)}>Assign</Button> : null)
                    }
                  ]}
                  empty="No partners can take jobs right now."
                  dense
                />
              )}
            </Shell>
          </Card>
        </>
      )}
    </Shell>
  );
};

// ---------------------------------------------------------------------------
// A request no partner nearby took
// ---------------------------------------------------------------------------

const ANSWERS = {
  DECLINED: <Badge tone="serious">Said no</Badge>,
  NO_ANSWER: <Badge tone="warning">Didn&apos;t answer</Badge>
};

const JobRequestInspector = ({ id }) => {
  const [done, setDone] = useState('');
  const resource = useResource(`/admin/job-requests/${id}`, undefined, { enabled: !done });
  const { can } = useStaff();
  const inspect = useInspect();
  const { act, ask } = useAct(resource.reload);

  const link = async (data, partner) => {
    const ok = await ask({
      title: `Link ${partner.name} to ${data.customer?.name || 'the customer'}?`,
      message: `${partner.phone ? `Call ${partner.name} on ${partner.phone} first to check they can go.` : `Check with ${partner.name} first that they can go.`} It becomes an accepted booking straight away, and both of them are told.`,
      confirmLabel: 'Link them'
    });

    if (ok && await act(`/admin/job-requests/${id}/assign`, { partner_id: partner.id }, `${partner.name} is linked to ${data.customer?.name || 'the customer'}.`)) {
      setDone(`${partner.name} is linked to ${data.customer?.name || 'the customer'}. The booking is now in Bookings.`);
    }
  };

  const giveUp = async () => {
    const answer = await ask({
      title: 'Close without a partner?',
      message: 'The customer is told that nobody could be found for this time.',
      confirmLabel: 'Close request',
      input: { label: 'Note for the audit log (optional)', multiline: true }
    });

    if (answer && await act(`/admin/job-requests/${id}/close`, { note: answer.text || null }, 'Request closed.')) {
      setDone('This request is closed, and the customer has been told.');
    }
  };

  if (done) return <EmptyState title={done} />;

  return (
    <Shell resource={resource}>
      {(data) => (
        <>
          <Head
            name={data.service}
            lines={[`Wanted for ${dateTime(data.scheduled_at)}`, data.address]}
            badges={<Badge tone="critical">Needs a partner</Badge>}
          >
            {can('bookings') && (
              <div className="flex flex-wrap gap-2 mt-3">
                <Button size="sm" onClick={giveUp}>Close without a partner</Button>
              </div>
            )}
          </Head>

          <Card title="Details">
            <KeyValue items={[
              ['Customer', data.customer ? <LinkButton onClick={() => inspect('user', data.customer.id)}>{data.customer.name}</LinkButton> : '—'],
              ['Customer phone', data.customer?.phone || '—'],
              ...(data.booked_for ? [['Booked for', [data.booked_for.name, data.booked_for.phone].filter(Boolean).join(' · ')]] : []),
              ['Takes about', `${data.duration_minutes} min`],
              ['Bill', rupees(data.total_amount)],
              ['Asked', dateTime(data.created_at)],
              ['Closes by itself', dateTime(data.closes_at)]
            ]} />
          </Card>

          <Card title="Partners who are free" subtitle="They offer this job and have nothing else at that time. Online ones first, then the nearest." className="mt-4">
            <DataTable
              rows={data.partners}
              columns={[
                {
                  key: 'name', header: 'Partner', render: (row) => (
                    <div>
                      <LinkButton onClick={() => inspect('partner', row.id)}>{row.name}</LinkButton>
                      <p className="text-xs text-slate-500">{row.phone || 'No phone number'}</p>
                    </div>
                  )
                },
                {
                  key: 'distance', header: 'Distance', align: 'right', render: (row) => (
                    <div className="whitespace-nowrap">
                      <p className="font-semibold">{row.distance_km != null ? `${row.distance_km} km` : 'Unknown'}</p>
                      <p className="text-xs text-slate-500">{`travels ${row.travels_km} km`}</p>
                    </div>
                  )
                },
                {
                  key: 'online', header: 'Now', render: (row) => (
                    <div className="flex flex-col items-start gap-1">
                      {row.present ? <Badge tone="good">Online</Badge> : <Badge tone="neutral">Offline</Badge>}
                      {ANSWERS[row.answer]}
                    </div>
                  )
                },
                {
                  key: 'link', header: '', align: 'right', render: (row) => (can('bookings')
                    ? <Button size="sm" variant="primary" onClick={() => link(data, row)}>Link</Button> : null)
                }
              ]}
              empty="No partner who offers this job is free then."
              dense
            />
            {data.partners_total > data.partners.length && (
              <p className="text-xs text-slate-500 mt-2">{`Showing the best ${data.partners.length} of ${data.partners_total}.`}</p>
            )}
          </Card>
        </>
      )}
    </Shell>
  );
};

export const Inspector = ({ type, id }) => {
  if (type === 'user') return <UserInspector id={id} />;
  if (type === 'partner') return <PartnerInspector id={id} />;
  if (type === 'booking') return <BookingInspector id={id} />;
  if (type === 'diagnosis') return <DiagnosisInspector id={id} />;
  if (type === 'jobRequest') return <JobRequestInspector id={id} />;
  if (type === 'emergency') return <EmergencyInspector id={id} />;
  return <EmptyState title="Nothing to show." />;
};

export { shortId };
