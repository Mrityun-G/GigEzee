import React, { useCallback, useEffect, useState } from 'react';
import { authorizedFetch } from '../lib/authorizedFetch';

// The partner's side of a job whose codes are issued and checked by the
// server (order.otpMode === 'server'):
//
//   I have arrived -> customer's arrival code -> before-service photos and
//   notes -> start work -> during/after photos and notes -> ask for the
//   completion code -> customer's completion code -> job complete.
//
// Every step is checked by the server, which then updates the live order,
// so the customer's phone moves on at the same moment.

const jobPath = (orderId, path) => `/jobs/${encodeURIComponent(orderId)}/${path}`;

const CATEGORIES = {
  BEFORE: [
    ['PROBLEM', 'The problem'],
    ['DAMAGED_EQUIPMENT', 'Damaged equipment'],
    ['AFFECTED_AREA', 'Affected area'],
    ['ADDITIONAL', 'Something else'],
    ['VIDEO_EXPLANATION', 'Video of the issue']
  ],
  DURING: [
    ['REPAIR_PROCESS', 'The repair'],
    ['REPLACED_COMPONENT', 'Part being replaced'],
    ['ADDITIONAL_DAMAGE', 'More damage found'],
    ['WORK_PROGRESS', 'Progress'],
    ['INSPECTION_VIDEO', 'Inspection video']
  ],
  AFTER: [
    ['FINAL_RESULT', 'Finished result'],
    ['FINAL_EQUIPMENT', 'Repaired equipment'],
    ['REPLACED_PARTS', 'Old parts removed'],
    ['OTHER', 'Something else']
  ]
};

const PROBLEM_CATEGORIES = [
  ['CUSTOMER_MISCONDUCT', 'Customer was abusive or unsafe'],
  ['PAYMENT_ISSUE', 'Problem with payment'],
  ['INCORRECT_PRICING', 'Dispute over the price'],
  ['MISSING_EQUIPMENT', 'Equipment or access missing'],
  ['OTHER', 'Something else']
];

// Phone photos are 3-8 MB; the evidence only needs to be clear
const shrinkPhoto = (file) => new Promise((resolve) => {
  if (!file.type.startsWith('image/')) {
    resolve(file);
    return;
  }

  const url = URL.createObjectURL(file);
  const image = new Image();

  image.onload = () => {
    URL.revokeObjectURL(url);
    const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => resolve(blob ? new File([blob], 'photo.jpg', { type: 'image/jpeg' }) : file), 'image/jpeg', 0.82);
  };
  image.onerror = () => {
    URL.revokeObjectURL(url);
    resolve(file);
  };
  image.src = url;
});

// Location is attached only if the partner's phone already allows it
const currentPosition = () => new Promise((resolve) => {
  if (!navigator.geolocation) {
    resolve(null);
    return;
  }

  navigator.geolocation.getCurrentPosition(
    (position) => resolve(position.coords),
    () => resolve(null),
    { enableHighAccuracy: true, timeout: 5000, maximumAge: 60000 }
  );
});

const Section = ({ icon, title, hint, children }) => (
  <section className="bg-white rounded-2xl p-4 shadow-xs border border-slate-100 space-y-3">
    <div className="flex items-center gap-2">
      <div className="w-9 h-9 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
        <span className="material-symbols-outlined text-[18px]">{icon}</span>
      </div>
      <div className="min-w-0">
        <p className="text-xs font-bold text-[#0b1c30]">{title}</p>
        {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
      </div>
    </div>
    {children}
  </section>
);

const primary = 'w-full py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-bold active:scale-95 transition-all';
const field = 'w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-sm text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40';

const CodeEntry = ({ label, onVerify, busy }) => {
  const [code, setCode] = useState('');

  return (
    <div className="flex items-center gap-2">
      <input
        value={code}
        onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
        placeholder="6-digit code"
        inputMode="numeric"
        autoComplete="one-time-code"
        aria-label={label}
        className={`${field} flex-1 font-mono tracking-widest`}
      />
      <button
        type="button"
        disabled={code.length !== 6 || busy}
        onClick={async () => {
          if (await onVerify(code)) setCode('');
        }}
        className="shrink-0 px-4 py-2.5 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-bold"
      >
        {busy ? 'Checking…' : 'Verify'}
      </button>
    </div>
  );
};

const EvidenceUploader = ({ orderId, stage, count, onUploaded, onFinalPhoto, showToast }) => {
  const [category, setCategory] = useState(CATEGORIES[stage][0][0]);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setCategory(CATEGORIES[stage][0][0]);
  }, [stage]);

  const upload = async (event) => {
    const chosen = event.target.files?.[0];
    event.target.value = '';

    if (!chosen) return;

    setBusy(true);

    try {
      const [file, coords] = await Promise.all([shrinkPhoto(chosen), currentPosition()]);
      const form = new FormData();
      form.append('file', file, file.name || 'evidence');
      form.append('stage', stage);
      form.append('category', category);
      form.append('captured_at', String(chosen.lastModified || Date.now()));
      if (note.trim()) form.append('notes', note.trim());
      if (coords) {
        form.append('latitude', String(coords.latitude));
        form.append('longitude', String(coords.longitude));
        form.append('accuracy', String(coords.accuracy || ''));
      }

      const result = await authorizedFetch(jobPath(orderId, 'evidence'), { method: 'POST', body: form, timeoutMs: 180000 });
      setNote('');
      showToast?.('Saved to the job record.');
      onUploaded(result.state);

      // The first finished-result photo is also the photo on the customer's bill
      if (stage === 'AFTER' && category === 'FINAL_RESULT' && file.type.startsWith('image/')) {
        onFinalPhoto?.(file);
      }
    } catch (error) {
      showToast?.(error.message || 'Couldn\'t upload. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <select value={category} onChange={(event) => setCategory(event.target.value)} className={`${field} flex-1`} aria-label="What it shows">
          {CATEGORIES[stage].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <span className="shrink-0 self-center text-[11px] font-bold text-slate-500">{`${count} saved`}</span>
      </div>
      <input value={note} onChange={(event) => setNote(event.target.value.slice(0, 300))} placeholder="Note (optional)" className={field} />
      <label className={`${primary} block text-center cursor-pointer ${busy ? 'opacity-60 pointer-events-none' : ''}`}>
        {busy ? 'Uploading…' : 'Take photo or video'}
        <input type="file" accept="image/*,video/*" capture="environment" className="hidden" onChange={upload} />
      </label>
    </div>
  );
};

export const PartnerJobPanel = ({ order, showToast, onFinalPhoto }) => {
  const orderId = order.orderId;
  const step = Number(order.currentStep || 0);
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState('');
  const [inspection, setInspection] = useState('');
  const [completion, setCompletion] = useState('');

  const load = useCallback(async () => {
    try {
      setState(await authorizedFetch(jobPath(orderId, 'verification')));
    } catch {
      // The booking may not have reached the server yet; the order listener retries
    }
  }, [orderId]);

  // Reload whenever the live order moves (the server writes these fields)
  useEffect(() => {
    load();
  }, [load, step, order.arrivalRequestedAt, order.completionRequestedAt, order.verified?.arrivalAt, order.verified?.completionAt]);

  useEffect(() => {
    if (state?.notes?.inspection_notes) setInspection((value) => value || state.notes.inspection_notes);
    if (state?.notes?.completion_notes) setCompletion((value) => value || state.notes.completion_notes);
  }, [state?.notes?.inspection_notes, state?.notes?.completion_notes]);

  const call = async (name, path, body, success) => {
    setBusy(name);

    try {
      const result = await authorizedFetch(jobPath(orderId, path), {
        method: 'POST',
        body: JSON.stringify(body || {})
      });
      setState(result);
      if (success) showToast?.(success);
      return true;
    } catch (error) {
      showToast?.(error.message || 'Something went wrong. Please try again.');
      await load();
      return false;
    } finally {
      setBusy('');
    }
  };

  if (!state) {
    return (
      <Section icon="hourglass_top" title="Loading the job…" hint="If this stays here, check your connection." />
    );
  }

  const arrived = Boolean(state.arrival.verified_at);
  const started = Boolean(state.started_at);
  const completionAsked = Boolean(state.completion.requested_at);
  const needBefore = Math.max(0, state.requirements.before - state.evidence.BEFORE);
  const needAfter = Math.max(0, state.requirements.after - state.evidence.AFTER);

  return (
    <div className="space-y-3">
      {!arrived && step < 4 && (
        <Section
          icon="pin"
          title="Arrival"
          hint={state.arrival.requested_at
            ? `The customer has been told you're here${state.sms_available ? ' and sent a code by SMS' : ''}. Ask them for the 6-digit code.`
            : 'At the door, tap "I have arrived". The customer gets a code to give you.'}
        >
          <button type="button" className={primary} disabled={Boolean(busy)}
            onClick={() => call('arrive', 'arrival/request', null, 'The customer has been told you have arrived.')}>
            {busy === 'arrive' ? 'Telling the customer…' : state.arrival.requested_at ? 'Send the code again' : 'I have arrived'}
          </button>
          <CodeEntry label="Customer's arrival code" busy={busy === 'verify-arrival'}
            onVerify={(code) => call('verify-arrival', 'arrival/verify', { code }, 'Arrival verified. Photograph the problem before starting.')} />
        </Section>
      )}

      {arrived && !started && (
        <Section
          icon="photo_camera"
          title="Before you start: record the problem"
          hint={needBefore ? `Add at least ${needBefore} more photo${needBefore === 1 ? '' : 's'} of the problem, then your inspection notes.` : 'Add your inspection notes, then start the work.'}
        >
          <EvidenceUploader orderId={orderId} stage="BEFORE" count={state.evidence.BEFORE} onUploaded={setState} showToast={showToast} />
          {state.notes.problem_description && (
            <p className="text-[11px] text-slate-600 bg-[#f8f9ff] rounded-xl px-3 py-2">{`Customer said: ${state.notes.problem_description}`}</p>
          )}
          <textarea value={inspection} onChange={(event) => setInspection(event.target.value.slice(0, 1000))}
            placeholder="What you found (required)" rows={3} className={field} />
          <button type="button" className={primary} disabled={Boolean(busy) || needBefore > 0 || !inspection.trim()}
            onClick={() => call('start', 'start', { inspection_notes: inspection.trim() }, 'Work started.')}>
            {busy === 'start' ? 'Starting…' : 'Start work'}
          </button>
        </Section>
      )}

      {started && !state.completion.verified_at && (
        <>
          {!completionAsked && (
            <Section icon="construction" title="During the work" hint="Photograph the repair, any part you replace and any new damage you find.">
              <EvidenceUploader orderId={orderId} stage="DURING" count={state.evidence.DURING} onUploaded={setState} showToast={showToast} />
            </Section>
          )}

          <Section
            icon="task_alt"
            title={completionAsked ? 'Finish the job' : 'When you are done'}
            hint={completionAsked
              ? `Ask the customer for their completion code${state.sms_available ? ' (sent by SMS)' : ''}. They give it once they are happy with the work.`
              : needAfter
                ? `Add at least ${needAfter} photo${needAfter === 1 ? '' : 's'} of the finished work, then your notes.`
                : 'Add your completion notes, then ask the customer for the completion code.'}
          >
            {!completionAsked && (
              <>
                <EvidenceUploader orderId={orderId} stage="AFTER" count={state.evidence.AFTER} onUploaded={setState}
                  onFinalPhoto={onFinalPhoto} showToast={showToast} />
                <textarea value={completion} onChange={(event) => setCompletion(event.target.value.slice(0, 1000))}
                  placeholder="What you did (required)" rows={3} className={field} />
              </>
            )}
            <button type="button" className={primary} disabled={Boolean(busy) || (!completionAsked && (needAfter > 0 || !completion.trim()))}
              onClick={() => call('complete', 'completion/request', { completion_notes: completion.trim() },
                'The customer has been asked to confirm.')}>
              {busy === 'complete' ? 'Asking the customer…' : completionAsked ? 'Send the code again' : 'Ask for the completion code'}
            </button>
            {completionAsked && (
              <CodeEntry label="Customer's completion code" busy={busy === 'verify-completion'}
                onVerify={(code) => call('verify-completion', 'completion/verify', { code }, 'Job complete!')} />
            )}
          </Section>
        </>
      )}

      {state.under_investigation && (
        <p className="text-[11px] font-medium text-amber-700 px-1">GigEzee is looking into this job; its payout is on hold until that finishes.</p>
      )}
    </div>
  );
};

export const PartnerReportProblem = ({ order, showToast }) => {
  const orderId = order.orderId;
  const [open, setOpen] = useState(false);
  const [existing, setExisting] = useState(undefined);
  const [category, setCategory] = useState(PROBLEM_CATEGORIES[0][0]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || existing !== undefined) return;
    authorizedFetch(jobPath(orderId, 'partner-complaint')).then(setExisting).catch(() => setExisting(null));
  }, [open, existing, orderId]);

  const send = async () => {
    setBusy(true);

    try {
      setExisting(await authorizedFetch(jobPath(orderId, 'partner-complaint'), {
        method: 'POST',
        body: JSON.stringify({ category, description: text.trim() })
      }));
      showToast?.('Sent to GigEzee. We will get back to you.');
    } catch (error) {
      showToast?.(error.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-100 shadow-xs">
      <button type="button" onClick={() => setOpen((value) => !value)} className="w-full flex items-center justify-between px-4 py-3 text-xs font-bold text-[#0b1c30]">
        <span className="flex items-center gap-2">
          <span className="material-symbols-outlined text-[18px] text-[#a14000]">report</span>
          Report a problem with this job
        </span>
        <span className="material-symbols-outlined text-[18px] text-slate-400">{open ? 'expand_less' : 'expand_more'}</span>
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-2">
          {existing ? (
            <p className="text-[11px] text-slate-600">
              {`Reported: ${existing.category_label}. Status: ${String(existing.status).toLowerCase()}.`}
              {existing.resolution_notes ? ` GigEzee: ${existing.resolution_notes}` : ''}
            </p>
          ) : existing === undefined ? (
            <p className="text-[11px] text-slate-500">Loading…</p>
          ) : (
            <>
              <select value={category} onChange={(event) => setCategory(event.target.value)} className={field} aria-label="What went wrong">
                {PROBLEM_CATEGORIES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              <textarea value={text} onChange={(event) => setText(event.target.value.slice(0, 2000))} rows={3}
                placeholder="What happened?" className={field} />
              <button type="button" className={primary} disabled={busy || text.trim().length < 5} onClick={send}>
                {busy ? 'Sending…' : 'Send to GigEzee'}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};
