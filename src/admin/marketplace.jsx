import React, { useState } from 'react';
import {
  Ban, Camera, CircleCheck, Flag, Gavel, History, ImageOff, KeyRound, PlayCircle, RotateCcw, Search, ShieldQuestion,
  UserCheck
} from 'lucide-react';
import { adminFetch, mediaUrl, openSignedLink } from './api';
import { announceChange, useResource } from './hooks';
import { useNavigate, useStaff } from './context';
import {
  Badge, Button, Card, DataTable, EmptyState, KeyValue, Loaded, Notice, PermissionNote, StatusBadge, SubHeading,
  useDialog, useToast
} from './ui';
import {
  accountStatus, bytes, dateTime, evidenceStatus, lifecycleStatus, otpOutcome, sentence, stageState
} from './format';

// Runs a staff action with a toast, then reloads
export const useStaffAction = (reload) => {
  const toast = useToast();

  return async (path, body, success, method = 'POST') => {
    try {
      const result = await adminFetch(path, { method, body });
      toast(success, 'good');
      reload?.();
      announceChange();
      return result || true;
    } catch (error) {
      toast(error.message, 'critical');
      return null;
    }
  };
};

// ---------------------------------------------------------------------------
// A customer's account: suspend or restore
// ---------------------------------------------------------------------------

export const AccountControls = ({ user, isStaff, onChanged }) => {
  const { can } = useStaff();
  const ask = useDialog();
  const act = useStaffAction(onChanged);
  const suspended = user.account_status === 'SUSPENDED';

  const change = async () => {
    const answer = await ask({
      title: suspended ? `Restore ${user.name}?` : `Suspend ${user.name}?`,
      message: suspended
        ? 'They can book and use GigEzee again straight away.'
        : 'They can still sign in, read their bookings and pay what they owe, but can\'t book or change anything.',
      confirmLabel: suspended ? 'Restore account' : 'Suspend account',
      tone: suspended ? 'primary' : 'danger',
      input: { label: suspended ? 'Why it is restored' : 'Reason (the customer sees it)', required: true, minLength: 5, multiline: true }
    });

    if (answer) {
      act(`/admin/users/${user.id}/${suspended ? 'restore' : 'suspend'}`, { reason: answer.text },
        suspended ? 'Account restored.' : 'Account suspended.');
    }
  };

  return (
    <Card title="Account status" className="mb-4">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge value={user.account_status || 'ACTIVE'} table={accountStatus} />
        {suspended && (
          <p className="text-sm text-slate-600 flex-1 min-w-0">
            {`${user.suspension_reason || 'No reason given'} · by ${user.suspended_by || 'staff'} on ${dateTime(user.suspended_at)}`}
          </p>
        )}
        <div className="flex-1" />
        {isStaff ? <PermissionNote>Staff accounts are managed under Admin Users</PermissionNote>
          : user.deleted ? null
            : can('customers') ? (
              <Button size="sm" variant={suspended ? 'good' : 'danger'} icon={suspended ? UserCheck : Ban} onClick={change}>
                {suspended ? 'Restore' : 'Suspend'}
              </Button>
            ) : <PermissionNote>Your role can&apos;t suspend accounts</PermissionNote>}
      </div>
    </Card>
  );
};

// ---------------------------------------------------------------------------
// A booking: lifecycle, verification, timeline and staff interventions
// ---------------------------------------------------------------------------

const TIMELINE_DOT = {
  status: '#1b2a5e', verification: '#2a78d6', evidence: '#eda100', payment: '#0ca30c',
  refund: '#ec835a', payout: '#1baf7a', complaint: '#d03b3b', booking: '#898781'
};

export const Timeline = ({ bookingId }) => {
  const resource = useResource(`/admin/bookings/${bookingId}/timeline`);

  return (
    <Loaded resource={resource} label="Loading the timeline…">
      {(data) => (
        data.events.length ? (
          <ol className="relative border-l border-slate-200 ml-2 space-y-3">
            {data.events.map((event, index) => (
              <li key={`${event.at}-${index}`} className="ml-4">
                <span className="absolute -left-[5px] mt-1.5 w-2.5 h-2.5 rounded-full ring-2 ring-white" aria-hidden="true"
                  style={{ background: TIMELINE_DOT[event.kind] || '#898781' }} />
                <p className="text-sm font-semibold text-[#0b1c30]">{event.title}</p>
                {event.text && <p className="text-xs text-slate-600 break-words">{event.text}</p>}
                <p className="text-[11px] text-slate-500">{`${dateTime(event.at)}${event.actor ? ` · ${String(event.actor).toLowerCase()}` : ''}`}</p>
              </li>
            ))}
          </ol>
        ) : <EmptyState title="Nothing recorded yet." />
      )}
    </Loaded>
  );
};

export const VerificationRecord = ({ data, onOverride }) => (
  <>
    <div className="grid sm:grid-cols-2 gap-3">
      {[['ARRIVAL', 'Arrival', data.arrival], ['COMPLETION', 'Completion', data.completion]].map(([stage, label, state]) => (
        <div key={stage} className="rounded-2xl border border-slate-200 p-3">
          <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{`${label} code`}</p>
          <div className="flex items-center gap-2 mt-1">
            <StatusBadge value={state} table={stageState} />
            <div className="flex-1" />
            {onOverride && data.mode === 'SERVER' && !['VERIFIED', 'OVERRIDDEN'].includes(state) && (
              <Button size="sm" icon={KeyRound} onClick={() => onOverride(stage)}>Override</Button>
            )}
          </div>
        </div>
      ))}
    </div>
    {data.mode !== 'SERVER' && (
      <Notice tone="info" className="mt-3">
        This booking was made by an older app, which checked the codes on the phone. There is no server record of its codes.
      </Notice>
    )}
    {data.attempts.length > 0 && (
      <>
        <SubHeading>Every code sent and tried</SubHeading>
        <DataTable
          dense
          rows={data.attempts}
          columns={[
            { key: 'when', header: 'When', render: (row) => <span className="whitespace-nowrap text-xs">{dateTime(row.created_at)}</span> },
            { key: 'stage', header: 'Stage', render: (row) => sentence(row.stage) },
            { key: 'outcome', header: 'Outcome', render: (row) => <StatusBadge value={row.outcome} table={otpOutcome} /> },
            { key: 'by', header: 'By', render: (row) => row.actor_email || (row.actor ? `${row.actor.name} (${sentence(row.actor_role)})` : sentence(row.actor_role)) },
            { key: 'detail', header: 'Detail', render: (row) => <span className="text-xs text-slate-600">{row.detail || '—'}</span> }
          ]}
        />
        <p className="text-xs text-slate-500 mt-2">Codes are never stored or shown, only that they were sent and how each try went.</p>
      </>
    )}
  </>
);

export const BookingControls = ({ bookingId, onChanged }) => {
  const { can } = useStaff();
  const ask = useDialog();
  const navigate = useNavigate();
  const resource = useResource(`/admin/bookings/${bookingId}/verification`);
  const [showTimeline, setShowTimeline] = useState(false);
  const reload = () => {
    resource.reload();
    onChanged?.();
  };
  const act = useStaffAction(reload);

  const changeStatus = async (data) => {
    const choices = [
      { value: 'DISPUTED', label: 'Mark as disputed' },
      ...(data.lifecycle_status === 'DISPUTED' ? [{ value: 'CLEAR_DISPUTE', label: 'Clear the dispute' }] : []),
      { value: 'CANCELLED', label: 'Cancel the booking' },
      ...(can('verification_override') ? [{ value: 'COMPLETED', label: 'Complete it by hand (override)' }] : [])
    ];
    const answer = await ask({
      title: 'Change the booking status',
      message: 'Every change is recorded with your name, the time and your reason, and shows on the booking\'s timeline.',
      choiceLabel: 'New status',
      choices,
      confirmLabel: 'Change status',
      input: { label: 'Reason', required: true, minLength: 10, multiline: true }
    });

    if (answer) {
      act(`/admin/bookings/${bookingId}/status`, { status: answer.choice, reason: answer.text }, 'Status changed.');
    }
  };

  const override = async (stage) => {
    const answer = await ask({
      title: `Override the ${stage.toLowerCase()} code?`,
      message: 'Use only when the customer genuinely can\'t give the code (lost phone, a dispute you have checked). It is recorded as a staff override, never as a code match.',
      confirmLabel: 'Override',
      tone: 'danger',
      input: { label: 'What you checked and why', required: true, minLength: 10, multiline: true }
    });

    if (answer) {
      act(`/admin/bookings/${bookingId}/verification/${stage}/override`, { reason: answer.text }, 'Override recorded.');
    }
  };

  const investigation = async (open) => {
    const answer = await ask({
      title: open ? 'Put this booking under investigation?' : 'Close the investigation?',
      message: open
        ? 'The partner\'s payout for this job is held until the investigation closes.'
        : 'The payout hold is released.',
      confirmLabel: open ? 'Open investigation' : 'Close investigation',
      tone: open ? 'danger' : 'primary',
      input: { label: open ? 'What is being investigated' : 'Outcome', required: true, minLength: 5, multiline: true }
    });

    if (answer) {
      act(`/admin/bookings/${bookingId}/investigation`, { open, note: answer.text },
        open ? 'Investigation opened; payout held.' : 'Investigation closed.');
    }
  };

  return (
    <Loaded resource={resource} label="Loading the verification record…">
      {(data) => (
        <Card
          title="Lifecycle and verification"
          subtitle={data.mode === 'SERVER' ? 'Codes issued and checked by the server' : 'Codes checked by the app (older booking)'}
          className="mb-4"
          actions={(
            <>
              <Button size="sm" icon={History} onClick={() => setShowTimeline((value) => !value)}>
                {showTimeline ? 'Hide timeline' : 'Full timeline'}
              </Button>
              <Button size="sm" icon={Camera} onClick={() => navigate('evidence', { open: bookingId })}>Evidence</Button>
            </>
          )}
        >
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <StatusBadge value={data.lifecycle_status} table={lifecycleStatus} />
            {data.report.under_investigation && <Badge tone="critical" icon={ShieldQuestion}>Under investigation · payout held</Badge>}
            {data.report.evidence_status && data.report.evidence_status !== 'NONE' && (
              <StatusBadge value={data.report.evidence_status} table={evidenceStatus} />
            )}
          </div>

          <VerificationRecord data={data} onOverride={can('verification_override') ? override : null} />

          {(data.report.problem_description || data.report.inspection_notes || data.report.completion_notes) && (
            <>
              <SubHeading>Notes from the job</SubHeading>
              <KeyValue columns={1} items={[
                ['Customer described the problem', data.report.problem_description],
                ["Partner's inspection", data.report.inspection_notes],
                ["Partner's completion notes", data.report.completion_notes]
              ]} />
            </>
          )}

          {data.report.investigation_reason && (
            <Notice tone={data.report.under_investigation ? 'critical' : 'neutral'} className="mt-3"
              title={data.report.under_investigation ? 'Under investigation' : 'Investigation closed'}>
              {`${data.report.investigation_reason} (opened by ${data.report.investigation_opened_by} on ${dateTime(data.report.investigation_opened_at)})`}
              {data.report.investigation_outcome && ` · Outcome: ${data.report.investigation_outcome}`}
            </Notice>
          )}

          <div className="flex flex-wrap gap-2 mt-4">
            {can('bookings') && <Button size="sm" icon={Gavel} onClick={() => changeStatus(data)}>Change status</Button>}
            {(can('bookings') || can('trust') || can('evidence')) && (
              data.report.under_investigation
                ? <Button size="sm" icon={CircleCheck} onClick={() => investigation(false)}>Close investigation</Button>
                : <Button size="sm" variant="danger" icon={Search} onClick={() => investigation(true)}>Investigate</Button>
            )}
            {(can('refunds') || can('trust')) && (
              <Button size="sm" icon={RotateCcw} onClick={() => navigate('refunds', { booking: bookingId })}>Raise a refund</Button>
            )}
          </div>

          {showTimeline && (
            <>
              <SubHeading>Timeline</SubHeading>
              <Timeline bookingId={bookingId} />
            </>
          )}
        </Card>
      )}
    </Loaded>
  );
};

// ---------------------------------------------------------------------------
// Evidence: thumbnails behind short-lived links, and review actions
// ---------------------------------------------------------------------------

const STAGE_TITLES = {
  BEFORE: 'Before service: the problem',
  DURING: 'During service: the work',
  AFTER: 'After service: the result',
  COMPLAINT: 'Added to a complaint',
  ADMIN_REVIEW: 'Added by GigEzee staff'
};

export const EvidenceGallery = ({ evidence, canReview, onChanged }) => {
  const ask = useDialog();
  const toast = useToast();
  const act = useStaffAction(onChanged);

  const review = async (item, action) => {
    const needsNote = action !== 'APPROVE';
    const answer = needsNote ? await ask({
      title: { REJECT: 'Reject this file?', REQUEST_MORE: 'Ask the partner for more?', FLAG: 'Flag as suspicious?' }[action],
      message: action === 'FLAG' ? 'Flagging doesn\'t change the booking or payment. Open an investigation to hold the payout.' : 'The partner is told what you write.',
      confirmLabel: 'Save',
      tone: action === 'APPROVE' ? 'primary' : 'danger',
      input: { label: 'Reason', required: true, minLength: 3, multiline: true }
    }) : true;

    if (answer) {
      act(`/admin/evidence/${item.id}/review`, { action, note: needsNote ? answer.text : null }, 'Review saved.');
    }
  };

  const open = async (item) => {
    try {
      await openSignedLink(`/admin/evidence/${item.id}/url`);
    } catch (error) {
      toast(error.message, 'critical');
    }
  };

  return (
    <div className="space-y-5">
      {Object.entries(STAGE_TITLES).map(([stage, title]) => {
        const items = evidence[stage] || [];

        if (!items.length && (stage === 'COMPLAINT' || stage === 'ADMIN_REVIEW')) return null;

        return (
          <div key={stage}>
            <h4 className="text-xs font-bold uppercase tracking-[0.12em] text-slate-500 mb-2">{`${title} (${items.length})`}</h4>
            {!items.length ? (
              <p className="text-sm text-slate-500">Nothing uploaded at this stage.</p>
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                {items.map((item) => (
                  <figure key={item.id} className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
                    <button
                      type="button"
                      onClick={() => (canReview ? open(item) : null)}
                      className="block w-full aspect-[4/3] bg-slate-100"
                      aria-label={`Open ${item.category.replace(/_/g, ' ').toLowerCase()}`}
                    >
                      {item.purged_at ? (
                        <span className="flex h-full items-center justify-center text-xs text-slate-500 gap-1">
                          <ImageOff size={14} aria-hidden="true" />
                          Removed after retention
                        </span>
                      ) : !item.url ? (
                        <span className="flex h-full items-center justify-center text-xs text-slate-500">Hidden for your role</span>
                      ) : item.file_type === 'VIDEO' ? (
                        <span className="flex h-full items-center justify-center text-sm font-semibold text-[#1b2a5e] gap-1.5">
                          <PlayCircle size={18} aria-hidden="true" />
                          Play video
                        </span>
                      ) : (
                        <img src={mediaUrl(item.url)} alt={item.notes || item.category} className="w-full h-full object-cover" loading="lazy" />
                      )}
                    </button>
                    <figcaption className="p-2.5 space-y-1">
                      <div className="flex flex-wrap items-center gap-1">
                        <StatusBadge value={item.status} table={evidenceStatus} />
                        {item.withdrawn_at && (
                          <Badge tone="warning" title={`Taken back ${dateTime(item.withdrawn_at)}. It no longer counts towards the job's photos.`}>
                            Removed by uploader
                          </Badge>
                        )}
                        {item.edited_at && (
                          <Badge tone="info" icon={null} title={`Label or note changed ${dateTime(item.edited_at)}`}>Edited</Badge>
                        )}
                      </div>
                      <p className="text-xs font-semibold text-[#0b1c30]">{sentence(item.category)}</p>
                      {item.notes && <p className="text-xs text-slate-600 break-words">{item.notes}</p>}
                      <p className="text-[11px] text-slate-500">
                        {`${sentence(item.uploader_role)} · ${dateTime(item.created_at)} · ${bytes(item.size_bytes)}`}
                        {item.latitude != null && ` · at ${item.latitude.toFixed(4)}, ${item.longitude.toFixed(4)}`}
                      </p>
                      {item.review_note && <p className="text-[11px] text-[#9b2020]">{`${item.reviewed_by}: ${item.review_note}`}</p>}
                      {canReview && !item.purged_at && (
                        <div className="flex flex-wrap gap-1 pt-1">
                          <Button size="sm" variant="ghost" icon={CircleCheck} onClick={() => review(item, 'APPROVE')}>Approve</Button>
                          <Button size="sm" variant="ghost" icon={Ban} onClick={() => review(item, 'REJECT')}>Reject</Button>
                          <Button size="sm" variant="ghost" icon={Camera} onClick={() => review(item, 'REQUEST_MORE')}>More</Button>
                          <Button size="sm" variant="ghost" icon={Flag} onClick={() => review(item, 'FLAG')}>Flag</Button>
                        </div>
                      )}
                    </figcaption>
                  </figure>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};
