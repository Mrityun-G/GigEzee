import React, { useEffect, useState } from 'react';
import { Plus, Save, Trash2 } from 'lucide-react';
import { adminFetch } from '../api';
import { useResource } from '../hooks';
import { useStaff } from '../context';
import {
  Badge, Button, Card, Field, Input, KeyValue, Loaded, Mono, Notice, PageHeader, PermissionNote,
  Tabs, Textarea, useToast
} from '../ui';
import { rupees } from '../format';
import { PlatformSettings } from './portalPanels';

const FEES = [
  { key: 'trust_fee', label: 'Trust fee (₹ per booking)', step: '1', hint: 'Paid by the customer to GigEzee on every booking.' },
  { key: 'platform_commission_percent', label: 'Commission (% of the service price)', step: '0.5', hint: 'GigEzee\'s share; extra parts are never commissioned.' },
  { key: 'min_withdrawal', label: 'Smallest withdrawal (₹)', step: '1', hint: 'Partners can withdraw once their balance reaches this.' },
  { key: 'gst_percent', label: 'GST rate (%)', step: '0.5', hint: 'Half CGST, half SGST. Only charged once a GSTIN is set.' }
];

const CONTENT = {
  faq: {
    title: 'FAQ',
    note: '{trust_fee} and {commission_percent} are replaced with the current fees.',
    fields: [{ name: 'q', label: 'Question' }, { name: 'a', label: 'Answer', multiline: true }],
    blank: { q: '', a: '' }
  },
  terms: {
    title: 'Terms & privacy policy',
    fields: [{ name: 'title', label: 'Section title' }, { name: 'points', label: 'Points, one per line', multiline: true, lines: true }],
    blank: { title: '', points: [] }
  },
  offline_steps: {
    title: 'Phone booking steps',
    note: 'Shown on the offline-mode screen. Icon is a Material Symbols name, e.g. call, payments, build.',
    fields: [{ name: 'icon', label: 'Icon' }, { name: 'title', label: 'Title' }, { name: 'desc', label: 'Description', multiline: true }],
    blank: { icon: 'info', title: '', desc: '' }
  },
  complaint_reasons: {
    title: 'Complaint reasons',
    note: 'Existing codes can be renamed but not removed (old complaints and phone callers use them). New codes: capitals and _, e.g. NOT_CLEAN.',
    fields: [{ name: 'value', label: 'Code' }, { name: 'label', label: 'What the customer sees' }],
    blank: { value: '', label: '' }
  }
};

const Fees = ({ pricing, onSaved }) => {
  const { can } = useStaff();
  const toast = useToast();
  const [values, setValues] = useState(() => ({
    ...Object.fromEntries(FEES.map(({ key }) => [key, String(pricing[key])])),
    gstin: pricing.gstin || ''
  }));
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);

    try {
      await adminFetch('/admin/settings', {
        method: 'PUT',
        body: {
          ...Object.fromEntries(FEES.map(({ key }) => [key, Number(values[key])])),
          gstin: values.gstin.trim().toUpperCase()
        }
      });
      toast('Saved. New bookings use these straight away.', 'good');
      onSaved();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setSaving(false);
    }
  };

  const editable = can('settings');

  return (
    <Card title="Fees and GST" subtitle="What customers are charged and partners earn. Changes apply to new bookings only.">
      {!editable && <div className="mb-3"><PermissionNote>Your role can&apos;t change settings</PermissionNote></div>}
      <div className="grid md:grid-cols-2 gap-4">
        {FEES.map((fee) => (
          <Field key={fee.key} label={fee.label} hint={fee.hint}>
            <Input type="number" min="0" step={fee.step} value={values[fee.key]} disabled={!editable}
              onChange={(event) => setValues((previous) => ({ ...previous, [fee.key]: event.target.value }))} />
          </Field>
        ))}
        <Field label="GSTIN" hint={values.gstin.trim() ? 'GST is added to new bills at the rate above, and this GSTIN is printed on them.' : 'No GST is charged until a GSTIN is entered. Only enter one once GigEzee is registered.'}>
          <Input value={values.gstin} maxLength={15} placeholder="Not registered" disabled={!editable} className="uppercase"
            onChange={(event) => setValues((previous) => ({ ...previous, gstin: event.target.value }))} />
        </Field>
      </div>
      <p className="text-xs text-slate-500 mt-3">
        {`Example: a ₹399 job costs the customer ${rupees(399 + Number(values.trust_fee || 0))} before GST; the partner gets ${rupees(399 - (399 * Number(values.platform_commission_percent || 0)) / 100)}.`}
      </p>
      {editable && <Button variant="primary" icon={Save} className="mt-4" loading={saving} onClick={save}>Save fees</Button>}
    </Card>
  );
};

const ContentEditor = ({ contentKey, items, onSaved }) => {
  const { can } = useStaff();
  const toast = useToast();
  const spec = CONTENT[contentKey];
  const [draft, setDraft] = useState(items);
  const [saving, setSaving] = useState(false);
  const editable = can('settings');

  useEffect(() => setDraft(items), [items]);

  const update = (index, field, value) => setDraft((previous) => previous.map((item, i) => (
    i === index ? { ...item, [field.name]: field.lines ? value.split('\n') : value } : item
  )));

  const save = async () => {
    setSaving(true);

    try {
      const cleaned = draft.map((item) => Object.fromEntries(Object.entries(item).map(([key, value]) => [
        key, Array.isArray(value) ? value.map((line) => line.trim()).filter(Boolean) : value
      ])));

      await adminFetch(`/admin/content/${contentKey}`, { method: 'PUT', body: cleaned });
      toast(`${spec.title} saved.`, 'good');
      onSaved();
    } catch (error) {
      toast(error.message, 'critical');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card title={spec.title} subtitle={spec.note}>
      <div className="space-y-3">
        {draft.map((item, index) => (
          <div key={index} className="rounded-2xl bg-slate-50 border border-slate-200 p-3 space-y-2">
            {spec.fields.map((field) => {
              const value = field.lines ? (item[field.name] || []).join('\n') : item[field.name] || '';

              return (
                <Field key={field.name} label={field.label}>
                  {field.multiline
                    ? <Textarea value={value} disabled={!editable} rows={field.lines ? 4 : 3} onChange={(event) => update(index, field, event.target.value)} />
                    : <Input value={value} disabled={!editable} onChange={(event) => update(index, field, event.target.value)} />}
                </Field>
              );
            })}
            {editable && (
              <Button size="sm" variant="ghost" icon={Trash2} onClick={() => setDraft((previous) => previous.filter((_, i) => i !== index))}>Remove</Button>
            )}
          </div>
        ))}
      </div>
      {editable ? (
        <div className="flex gap-2 mt-3">
          <Button icon={Plus} onClick={() => setDraft((previous) => [...previous, { ...spec.blank }])}>Add</Button>
          <Button variant="primary" icon={Save} loading={saving} onClick={save}>{`Save ${spec.title.toLowerCase()}`}</Button>
        </div>
      ) : <div className="mt-3"><PermissionNote>Your role can&apos;t edit app content</PermissionNote></div>}
    </Card>
  );
};

const Environment = ({ env }) => (
  <div className="grid xl:grid-cols-2 gap-4">
    <Card title="Complaints, strikes and suspensions" subtitle="Set on the server (GIGEZEE_* variables).">
      <KeyValue items={[
        ['Partner must reply to a complaint within', `${env.escalations.complaint_response_hours} hours`],
        ['An accepted job is overdue after', `${env.escalations.job_start_grace_hours} hours`],
        ['A started job is overdue after', `${env.escalations.job_finish_grace_hours} hours`],
        ['Strikes counted over', `${env.escalations.strike_window_days} days`],
        ['Strikes that suspend a partner', String(env.escalations.strikes_to_suspend)],
        ['Suspension lasts', `${env.escalations.suspension_days} days`],
        ['Reliability looks back', `${env.escalations.reliability_days} days`],
        ['Points per warning / strike', `${env.escalations.warning_points} / ${env.escalations.strike_points}`],
        ['Checks run every', `${env.escalations.sweep_minutes} minutes`],
        ['Escalations count jobs from', env.escalations.escalations_from],
        ['A partner counts as away after', `${env.partners.presence_minutes} minutes without checking in`]
      ]} />
    </Card>

    <Card title="Payments and phone booking">
      <KeyValue items={[
        ['Razorpay', env.payments.razorpay_mode === 'live' ? <Badge tone="good">Live</Badge> : env.payments.razorpay_mode === 'test' ? <Badge tone="warning">Test mode</Badge> : <Badge tone="neutral">Not set</Badge>],
        ['Razorpay key ID', env.payments.razorpay_key_id ? <Mono>{env.payments.razorpay_key_id}</Mono> : '—'],
        ['Automatic withdrawals (RazorpayX)', env.payments.razorpayx ? 'On' : 'Off (paid by staff)'],
        ['Route business category', `${env.payments.route_category} / ${env.payments.route_subcategory}`],
        ['Phone booking number', env.phone_booking.number || 'Not set'],
        ['Public address for phone calls', env.phone_booking.public_url || 'Not set']
      ]} />
    </Card>

    <Card title="Access">
      <KeyValue columns={1} items={[
        ['Owners (GIGEZEE_ADMIN_EMAILS)', env.owner_emails.length ? env.owner_emails.join(', ') : 'None set'],
        ['Websites allowed to call the API', env.allowed_origins.length ? env.allowed_origins.join(', ') : 'Only localhost'],
        ['Rate limits', `Sign-up ${env.rate_limits.auth}, writes ${env.rate_limits.write}, reads ${env.rate_limits.read}`]
      ]} />
    </Card>

    <Card title="Secrets" subtitle="Only whether each is set; their values never leave the server.">
      <ul className="space-y-2">
        {env.secrets.map((secret) => (
          <li key={secret.name} className="flex items-center justify-between gap-3">
            <Mono>{secret.name}</Mono>
            {secret.set ? <Badge tone="good">Set</Badge> : <Badge tone="neutral">Not set</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  </div>
);

export default function SystemSettings({ section }) {
  const [tab, setTab] = useState('platform');
  const env = useResource('/admin/environment');
  const content = useResource('/content');

  return (
    <>
      <PageHeader
        number={section.number}
        title={section.title}
        description="Commission, fees and GST; job verification codes, evidence, refunds, payouts, sessions and notifications; the text the apps show; and how the server is configured. Every change is recorded with who made it."
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: 'platform', label: 'Platform rules' },
          { value: 'fees', label: 'Commission, fees & GST' },
          { value: 'content', label: 'App content' },
          { value: 'server', label: 'Server configuration' }
        ]}
      />

      {tab === 'platform' && <PlatformSettings />}

      {tab === 'fees' && (
        <Loaded resource={env}>{(data) => <Fees pricing={data.pricing} onSaved={env.reload} />}</Loaded>
      )}

      {tab === 'content' && (
        <Loaded resource={content}>
          {(data) => (
            <div className="grid xl:grid-cols-2 gap-4">
              {Object.keys(CONTENT).map((key) => (
                <ContentEditor key={key} contentKey={key} items={data[key] || []} onSaved={content.reload} />
              ))}
            </div>
          )}
        </Loaded>
      )}

      {tab === 'server' && (
        <Loaded resource={env}>
          {(data) => (
            <>
              <Notice tone="info" className="mb-4">
                These come from the server&apos;s environment (Render). Change them there and redeploy; secrets are never shown here.
              </Notice>
              <Environment env={data} />
            </>
          )}
        </Loaded>
      )}
    </>
  );
}
