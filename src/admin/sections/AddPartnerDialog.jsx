import React, { useState } from 'react';
import { sendPasswordResetEmail } from 'firebase/auth';
import { CircleCheck, CircleX, ShieldAlert } from 'lucide-react';
import { adminFetch } from '../api';
import { DEMO, adminAuth } from '../firebase';
import { Button, Field, Input, Modal, Notice, Select, cx } from '../ui';
import { rupees } from '../format';

// The partner's own upload routes take the same files the partner app does
const DOCUMENTS = [
  { key: 'aadhaar', label: 'Aadhaar', path: (id) => `/partners/${id}/id-documents/aadhaar` },
  { key: 'pan', label: 'PAN card', path: (id) => `/partners/${id}/id-documents/pan` },
  { key: 'voter_id', label: 'Voter ID', path: (id) => `/partners/${id}/id-documents/voter_id` },
  { key: 'police', label: 'Police clearance certificate', path: (id) => `/partners/${id}/police-verification` }
];

const ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp';
const ACCEPTED_TYPES = ACCEPT.split(',');
const MAX_BYTES = 5 * 1024 * 1024;
const RADII = [3, 5, 10, 15];

const EMPTY = {
  name: '', email: '', phone: '', experience_years: '0', service_radius_km: '5', services: {}, files: {}
};

const phoneDigits = (value) => value.replace(/\D/g, '').slice(-10);

// For a message shown inside brackets, mid-sentence
const bare = (text) => String(text || 'unknown error').replace(/[.\s]+$/, '');

function problemsWith(form) {
  const problems = {};

  if (form.name.trim().length < 2) problems.name = "Enter the partner's full name.";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) problems.email = 'Enter a valid email address.';
  if (!/^[6-9]\d{9}$/.test(phoneDigits(form.phone))) problems.phone = 'Enter a valid 10-digit mobile number.';

  const years = Number(form.experience_years);
  if (!Number.isInteger(years) || years < 0 || years > 60) problems.experience_years = 'Enter whole years, 0 to 60.';

  Object.entries(form.services).forEach(([id, price]) => {
    if (price !== '' && !(Number(price) > 0 && Number(price) <= 100000)) {
      problems[`price-${id}`] = 'Leave empty for the catalog price, or enter ₹1 to ₹1,00,000.';
    }
  });

  Object.entries(form.files).forEach(([key, file]) => {
    if (!ACCEPTED_TYPES.includes(file.type)) problems[`file-${key}`] = 'Use a PDF, JPG, PNG or WebP file.';
    else if (file.size > MAX_BYTES) problems[`file-${key}`] = 'This file is over 5 MB.';
  });

  return problems;
}

const Problem = ({ text }) => (text ? <span className="block text-[11px] text-[#b42318] mt-1">{text}</span> : null);

/**
 * Signs a partner up for them. The server makes their login; the password
 * email lets them choose a password, and documents go up through the
 * partner's own upload routes, so they land in Partner verification.
 */
export default function AddPartnerDialog({ open, onClose, services, onAdded, onOpen }) {
  const [form, setForm] = useState(EMPTY);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);

  const problems = problemsWith(form);
  const show = (key) => (touched ? problems[key] : '');
  const set = (key, value) => setForm((previous) => ({ ...previous, [key]: value }));
  const catalog = (services || []).filter((service) => service.is_active);

  const reset = () => {
    setForm(EMPTY);
    setTouched(false);
    setError('');
    setResult(null);
  };

  const close = () => {
    if (saving) return;
    reset();
    onClose();
  };

  const toggleService = (id) => setForm((previous) => {
    const chosen = { ...previous.services };
    if (id in chosen) delete chosen[id];
    else chosen[id] = '';
    return { ...previous, services: chosen };
  });

  const chooseFile = (key, file) => setForm((previous) => {
    const files = { ...previous.files };
    if (file) files[key] = file;
    else delete files[key];
    return { ...previous, files };
  });

  const submit = async (event) => {
    event.preventDefault();
    setTouched(true);
    setError('');

    if (Object.keys(problems).length) return;

    setSaving(true);
    const email = form.email.trim().toLowerCase();
    let partner;

    try {
      partner = await adminFetch('/admin/partners', {
        method: 'POST',
        body: {
          name: form.name.trim(),
          email,
          phone: phoneDigits(form.phone),
          experience_years: Number(form.experience_years),
          service_radius_km: Number(form.service_radius_km),
          services: Object.entries(form.services).map(([id, price]) => ({
            service_id: id,
            price_override: price === '' ? null : Number(price)
          }))
        }
      });
    } catch (failure) {
      setError(failure.message || "Couldn't add the partner.");
      setSaving(false);
      return;
    }

    // The account exists from here on: everything else is reported, not undone
    const uploads = [];

    for (const document of DOCUMENTS) {
      const file = form.files[document.key];
      if (!file) continue;

      const body = new FormData();
      body.append('file', file);

      try {
        await adminFetch(document.path(partner.id), { method: 'POST', form: body });
        uploads.push({ label: document.label, ok: true });
      } catch (failure) {
        uploads.push({ label: document.label, ok: false, message: failure.message });
      }
    }

    let passwordEmail = { ok: true };

    if (DEMO || !adminAuth) {
      passwordEmail = { ok: false, message: 'not sent in the local demo, which has no Firebase' };
    } else {
      try {
        await sendPasswordResetEmail(adminAuth, email);
      } catch (failure) {
        passwordEmail = { ok: false, message: failure.message };
      }
    }

    setSaving(false);
    setResult({ partner, uploads, passwordEmail });
    onAdded(partner);
  };

  if (result) {
    const { partner, uploads, passwordEmail } = result;

    return (
      <Modal
        open={open}
        onClose={close}
        title="Partner added"
        width={560}
        footer={(
          <>
            <Button onClick={reset}>Add another</Button>
            <Button variant="primary" onClick={() => { close(); onOpen(partner.id); }}>Open partner</Button>
          </>
        )}
      >
        <ul className="space-y-2 text-sm">
          <Outcome ok text={`${partner.name}'s partner account and login are made for ${partner.email}.`} />
          <Outcome
            ok={passwordEmail.ok}
            text={passwordEmail.ok
              ? 'A "choose your password" email is on its way to them.'
              : `The password email didn't go out (${bare(passwordEmail.message)}). They can use "Forgot password" on the partner login instead.`}
          />
          {partner.services.length > 0 && <Outcome ok text={`Offers: ${partner.services.join(', ')}.`} />}
          {uploads.map((upload) => (
            <Outcome
              key={upload.label}
              ok={upload.ok}
              text={upload.ok
                ? `${upload.label} uploaded, waiting in Partner verification.`
                : `${upload.label} didn't upload (${bare(upload.message)}). They can upload it from the partner app.`}
            />
          ))}
        </ul>
        <Notice tone="info" className="mt-4">
          {'They log in to the GigEzee partner app (or '}
          <span className="font-semibold break-all">{`${window.location.origin}/partner`}</span>
          {') with this email and the password they choose. They take jobs once their ID documents are approved.'}
        </Notice>
      </Modal>
    );
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title="Add a partner"
      width={640}
      footer={(
        <>
          <Button onClick={close} disabled={saving}>Cancel</Button>
          <Button variant="primary" type="submit" form="add-partner-form" loading={saving}>
            {saving ? 'Adding…' : 'Add partner'}
          </Button>
        </>
      )}
    >
      <form id="add-partner-form" onSubmit={submit} noValidate className="space-y-4">
        <p className="text-sm text-slate-500">
          For someone you signed up in person. They get an email to choose their password, then log in to the partner app.
        </p>

        {error && <Notice tone="critical">{error}</Notice>}

        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Full name">
            <Input value={form.name} onChange={(event) => set('name', event.target.value)} autoComplete="off" maxLength={80} />
            <Problem text={show('name')} />
          </Field>
          <Field label="Mobile number">
            <Input value={form.phone} onChange={(event) => set('phone', event.target.value)} inputMode="tel" placeholder="98765 43210" maxLength={20} />
            <Problem text={show('phone')} />
          </Field>
          <Field label="Email" hint="Their own: the password email goes here." className="sm:col-span-2">
            <Input type="email" value={form.email} onChange={(event) => set('email', event.target.value)} autoComplete="off" />
            <Problem text={show('email')} />
          </Field>
          <Field label="Years of experience">
            <Input type="number" min="0" max="60" step="1" value={form.experience_years}
              onChange={(event) => set('experience_years', event.target.value)} />
            <Problem text={show('experience_years')} />
          </Field>
          <Field label="Travels up to">
            <Select value={form.service_radius_km} onChange={(event) => set('service_radius_km', event.target.value)}>
              {RADII.map((km) => <option key={km} value={km}>{`${km} km`}</option>)}
            </Select>
          </Field>
        </div>

        <fieldset>
          <legend className="text-xs font-semibold text-slate-600 mb-1">Services they offer</legend>
          {!services && <p className="text-sm text-slate-500">Loading the service catalog…</p>}
          <div className="divide-y divide-slate-100 border border-slate-200 rounded-[12px]">
            {catalog.map((service) => {
              const police = service.requires_police_verification;
              const chosen = service.id in form.services;

              return (
                <div key={service.id} className={cx('px-3 py-2', police && 'bg-slate-50')}>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <label className={cx('flex items-center gap-2 text-sm flex-1 min-w-[180px]', police ? 'text-slate-400' : 'text-[#0b1c30] cursor-pointer')}>
                      <input type="checkbox" className="accent-[#1b2a5e]" checked={chosen} disabled={police} onChange={() => toggleService(service.id)} />
                      <span className="font-semibold">{service.title}</span>
                      <span className="text-xs text-slate-500">{rupees(service.price)}</span>
                    </label>
                    {chosen && (
                      <Input
                        type="number" min="1" step="1" className="w-40" aria-label={`${service.title}: their price`}
                        placeholder="Their price (₹)" value={form.services[service.id]}
                        onChange={(event) => setForm((previous) => ({
                          ...previous, services: { ...previous.services, [service.id]: event.target.value }
                        }))}
                      />
                    )}
                  </div>
                  {police && (
                    <p className="flex items-center gap-1 text-[11px] text-slate-500 mt-0.5">
                      <ShieldAlert size={12} aria-hidden="true" />
                      Needs an approved police certificate: add it from the partner app after approval.
                    </p>
                  )}
                  <Problem text={show(`price-${service.id}`)} />
                </div>
              );
            })}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">Leave a price empty to charge the catalog price. They can change services later in the partner app.</p>
        </fieldset>

        <fieldset>
          <legend className="text-xs font-semibold text-slate-600 mb-1">Documents (optional)</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {DOCUMENTS.map((document) => (
              <Field key={document.key} label={document.label}>
                <input
                  type="file" accept={ACCEPT}
                  onChange={(event) => chooseFile(document.key, event.target.files?.[0])}
                  className="block w-full text-xs text-slate-600 file:mr-2 file:rounded-[10px] file:border file:border-slate-300 file:bg-white file:px-2.5 file:py-1.5 file:text-xs file:font-semibold hover:file:bg-slate-50"
                />
                <Problem text={show(`file-${document.key}`)} />
              </Field>
            ))}
          </div>
          <p className="text-[11px] text-slate-500 mt-1">
            PDF, JPG, PNG or WebP, up to 5 MB each. They go to Partner verification for review; all three ID documents are needed for the verified tick.
          </p>
        </fieldset>
      </form>
    </Modal>
  );
}

const Outcome = ({ ok, text }) => (
  <li className="flex gap-2">
    {ok
      ? <CircleCheck size={17} className="shrink-0 text-[#0b6b3a] mt-0.5" aria-hidden="true" />
      : <CircleX size={17} className="shrink-0 text-[#b42318] mt-0.5" aria-hidden="true" />}
    <span>{text}</span>
  </li>
);
