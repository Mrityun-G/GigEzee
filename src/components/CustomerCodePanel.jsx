import React, { useEffect, useRef, useState } from 'react';
import { authorizedFetch } from '../lib/authorizedFetch';
import { useSecondsLeft } from '../lib/useSecondsLeft';

// The customer's arrival and completion codes, for bookings whose codes are
// issued and checked by the server (order.otpMode === 'server').
//
// The server keeps only a hash of each code, so a code can't be "looked up"
// again: asking for it issues a fresh one, shown here once and never saved
// on the phone or in Firebase. It may also arrive by SMS.

const jobPath = (orderId, path) => `/jobs/${encodeURIComponent(orderId)}/${path}`;

const toMillis = (value) => {
  const time = value ? Date.parse(value) : NaN;
  return Number.isNaN(time) ? null : time;
};

const CodeBox = ({ code, expiresAt, onRenew, busy }) => {
  const secondsLeft = useSecondsLeft(code ? expiresAt : null);
  const expired = code && secondsLeft === 0;

  return (
    <div className="flex items-center justify-between gap-3 bg-white rounded-xl px-3 py-2 border border-slate-100 shadow-xs">
      {code && !expired ? (
        <>
          <span className="text-xl tracking-[0.35em] text-[#a14000] font-extrabold font-mono" aria-live="polite">{code}</span>
          <span className="text-[11px] text-slate-500 text-right">
            {`Works for ${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')}`}
          </span>
        </>
      ) : (
        <>
          <span className="text-xs text-slate-600">{expired ? 'That code has expired.' : 'Your code appears here.'}</span>
          <button
            type="button"
            onClick={onRenew}
            disabled={busy}
            className="shrink-0 px-3 py-2 rounded-xl bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-200 text-white text-xs font-bold"
          >
            {busy ? 'Getting code…' : expired ? 'Get a new code' : 'Show my code'}
          </button>
        </>
      )}
    </div>
  );
};

export const CustomerCodePanel = ({ order, helperName, smsCodes, showToast }) => {
  const orderId = order.orderId;
  const step = Number(order.currentStep || 0);
  const arrivalVerified = Boolean(order.verified?.arrivalAt);
  const completionRequested = Boolean(order.completionRequestedAt);
  const stage = step < 4 ? 'arrival' : step === 4 ? 'completion' : null;

  const [code, setCode] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [problemSaved, setProblemSaved] = useState(false);
  const autoShown = useRef('');

  // A new stage never shows the last stage's code
  useEffect(() => {
    setCode(null);
  }, [stage, orderId]);

  const fetchCode = async () => {
    if (!stage || busy) return;
    setBusy(true);

    try {
      const result = await authorizedFetch(jobPath(orderId, `${stage}/code`), { method: 'POST' });
      setCode({ value: result.code, expiresAt: toMillis(result.expires_at) });
    } catch (error) {
      showToast?.(error.message || 'Couldn\'t get your code. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  // Show the code by itself the moment the partner asks for it
  useEffect(() => {
    const trigger = stage === 'arrival' && order.arrivalRequestedAt && !arrivalVerified
      ? `arrival-${order.arrivalRequestedAt}`
      : stage === 'completion' && completionRequested
        ? `completion-${order.completionRequestedAt}`
        : '';

    if (trigger && autoShown.current !== trigger && !code) {
      autoShown.current = trigger;
      fetchCode();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage, order.arrivalRequestedAt, order.completionRequestedAt, arrivalVerified, completionRequested]);

  const saveProblem = async () => {
    if (!problem.trim()) return;

    try {
      await authorizedFetch(jobPath(orderId, 'notes'), {
        method: 'POST',
        body: JSON.stringify({ problem_description: problem.trim() })
      });
      setProblemSaved(true);
      showToast?.(`${helperName} will see your description.`);
    } catch (error) {
      showToast?.(error.message);
    }
  };

  if (!stage) return null;

  if (stage === 'arrival') {
    return (
      <div className="bg-[#dce9ff]/70 rounded-2xl p-3 flex flex-col gap-2 border border-slate-200/60">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-full bg-[#ffdbcc] text-[#a14000] flex items-center justify-center shrink-0">
            <span className="material-symbols-outlined text-[18px]">{arrivalVerified ? 'verified' : 'lock'}</span>
          </div>
          <div className="min-w-0">
            <p className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">Arrival code</p>
            <p className="text-xs text-[#0b1c30] font-medium">
              {arrivalVerified
                ? `Verified. ${helperName} is photographing the problem before starting.`
                : order.arrivalRequestedAt
                  ? `${helperName} says they are at your door. Check it is them, then share this code.`
                  : `Share this code only when ${helperName} is at your door. Never share it on a call.`}
            </p>
          </div>
        </div>

        {!arrivalVerified && (
          <>
            <CodeBox code={code?.value} expiresAt={code?.expiresAt} onRenew={fetchCode} busy={busy} />
            {smsCodes && <p className="text-[11px] text-slate-500">We also send it by SMS to your registered number when they arrive.</p>}
          </>
        )}

        {!arrivalVerified && !problemSaved && (
          <div className="flex items-center gap-2">
            <input
              value={problem}
              onChange={(event) => setProblem(event.target.value.slice(0, 500))}
              placeholder="Describe the problem for your partner (optional)"
              className="flex-1 min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
            />
            <button type="button" onClick={saveProblem} disabled={!problem.trim()}
              className="shrink-0 px-3 py-2 rounded-xl bg-[#0b1c30] disabled:bg-slate-200 text-white text-xs font-bold">
              Save
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="bg-white rounded-2xl p-4 shadow-sm border border-slate-100 flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <div className="w-9 h-9 rounded-full bg-[#6ffbbe]/40 text-[#006c49] flex items-center justify-center shrink-0">
          <span className="material-symbols-outlined text-[18px]">task_alt</span>
        </div>
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-[#0b1c30]">Confirm the work is done</h3>
          <p className="text-[11px] text-slate-500">
            {completionRequested
              ? `${helperName} says the work is finished. Check it and the photos first; give them this code only if you are satisfied.`
              : `When ${helperName} finishes, they will ask for your completion code. It appears here.`}
          </p>
        </div>
      </div>
      {completionRequested && (
        <>
          <CodeBox code={code?.value} expiresAt={code?.expiresAt} onRenew={fetchCode} busy={busy} />
          <p className="text-[11px] text-slate-500">
            Not happy? Don&apos;t share the code. Use chat, or report a problem from your billing history.
          </p>
        </>
      )}
    </div>
  );
};
