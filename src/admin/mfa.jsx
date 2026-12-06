import React, { useEffect, useState } from 'react';
import { KeyRound, ShieldCheck, Smartphone } from 'lucide-react';
import { adminFetch } from './api';
import { Badge, Button, Card, CopyButton, Field, Input, LoadingBlock, Modal, Notice, useToast } from './ui';

// Two-step verification for staff (backend/app/staff_mfa.py): a 6-digit code
// from an authenticator app (Google Authenticator, Microsoft Authenticator,
// 1Password...) on top of the Firebase sign-in.

const digitsOnly = (value) => value.replace(/\D/g, '').slice(0, 6);

// The setup key in groups of four, as authenticator apps show it
const grouped = (secret) => (secret || '').replace(/(.{4})/g, '$1 ').trim();

export const CodeForm = ({ onSubmit, busy, error, label = 'Code from your authenticator app', submitLabel = 'Continue' }) => {
  const [code, setCode] = useState('');

  const submit = (event) => {
    event.preventDefault();
    if (code.length === 6) onSubmit(code);
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      {error && <Notice tone="critical">{error}</Notice>}
      <Field label={label}>
        <Input
          autoFocus
          inputMode="numeric"
          autoComplete="one-time-code"
          placeholder="123456"
          value={code}
          onChange={(event) => setCode(digitsOnly(event.target.value))}
          className="tracking-[0.4em] text-center text-lg font-semibold"
          aria-label={label}
        />
      </Field>
      <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={code.length !== 6 || busy}>
        {submitLabel}
      </Button>
    </form>
  );
};

/** Adds an authenticator: shows the key, then checks the first code. */
export const SetupPanel = ({ onDone, required = false }) => {
  const [setup, setSetup] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;

    adminFetch('/admin/mfa/setup', { method: 'POST', quiet: true })
      .then((data) => { if (!cancelled) setSetup(data); })
      .catch((failure) => { if (!cancelled) setError(failure.message); });

    return () => { cancelled = true; };
  }, []);

  const confirm = async (code) => {
    setBusy(true);
    setError('');

    try {
      await adminFetch('/admin/mfa/confirm', { method: 'POST', body: { code }, quiet: true });
      onDone();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  };

  if (!setup && !error) return <LoadingBlock label="Preparing your key…" />;

  return (
    <div className="space-y-4">
      {required && (
        <Notice tone="warning" title="Two-step verification is required">
          Your role needs a code from an authenticator app at every sign-in. Set it up now to continue.
        </Notice>
      )}
      {setup && (
        <>
          <ol className="text-sm text-slate-600 list-decimal pl-5 space-y-1">
            <li>Open an authenticator app on your phone (Google Authenticator, Microsoft Authenticator, 1Password…).</li>
            <li>Add an account with this setup key, or open the link on your phone.</li>
            <li>Enter the 6-digit code it shows.</li>
          </ol>
          <div className="rounded-[14px] border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs font-semibold text-slate-500 mb-1">Setup key ({setup.issuer})</p>
            <p className="font-mono text-sm break-all text-[#0b1c30] select-all">{grouped(setup.secret)}</p>
            <div className="flex flex-wrap gap-2 mt-2">
              <CopyButton value={setup.secret} label="Copy key" />
              <a href={setup.otpauth_uri} className="inline-flex items-center gap-1 text-xs font-semibold text-[#1c5cab] hover:underline">
                <Smartphone size={14} aria-hidden="true" /> Open in authenticator app
              </a>
            </div>
            <p className="text-xs text-slate-500 mt-2">Time-based, 6 digits, every 30 seconds. Keep this key private.</p>
          </div>
        </>
      )}
      <CodeForm onSubmit={confirm} busy={busy} error={error} submitLabel="Turn on two-step verification" />
    </div>
  );
};

/** The "your two-step verification" card on the staff page. */
export const MyTwoStepCard = () => {
  const toast = useToast();
  const [status, setStatus] = useState(null);
  const [mode, setMode] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = () => adminFetch('/admin/mfa', { quiet: true }).then(setStatus).catch(() => setStatus(null));

  useEffect(() => { load(); }, []);

  const turnOff = async (code) => {
    setBusy(true);
    setError('');

    try {
      await adminFetch('/admin/mfa/disable', { method: 'POST', body: { code }, quiet: true });
      toast('Two-step verification turned off.', 'good');
      setMode(null);
      load();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  };

  if (!status) return null;

  return (
    <Card
      title="Your two-step verification"
      subtitle="A code from an authenticator app at every sign-in, so a stolen password alone can't open the portal."
      actions={status.enabled
        ? (!status.required && <Button size="sm" variant="ghost" onClick={() => { setError(''); setMode('off'); }}>Turn off</Button>)
        : <Button size="sm" variant="primary" icon={KeyRound} onClick={() => setMode('setup')}>Set up</Button>}
    >
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {status.enabled
          ? <Badge tone="good" icon={ShieldCheck}>On</Badge>
          : <Badge tone="warning">Off</Badge>}
        <span className="text-slate-600">
          {status.required
            ? 'Required for your role.'
            : status.level === 1 ? 'Required for Super Admins; optional for your role.' : 'Optional; strongly recommended.'}
        </span>
      </div>

      <Modal open={mode === 'setup'} onClose={() => setMode(null)} title="Set up two-step verification">
        {mode === 'setup' && (
          <SetupPanel onDone={() => { toast('Two-step verification is on.', 'good'); setMode(null); load(); }} />
        )}
      </Modal>
      <Modal open={mode === 'off'} onClose={() => setMode(null)} title="Turn off two-step verification">
        <p className="text-sm text-slate-600 mb-3">Enter a current code to confirm it's you.</p>
        <CodeForm onSubmit={turnOff} busy={busy} error={error} submitLabel="Turn off" />
      </Modal>
    </Card>
  );
};
