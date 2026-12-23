import React, { useState } from 'react';
import { Phone } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { phoneProblem } from '../lib/validators';

// Shown instead of the app to a signed-in customer or partner who has no
// mobile number (see lib/phoneRequired.js). Saving one opens the app.
export const PhoneRequired = () => {
  const {
    role,
    userProfile,
    partnerProfile,
    updateUserProfile,
    updatePartnerProfile,
    logout
  } = useApp();

  const isPartner = role === 'partner';
  const profile = isPartner ? partnerProfile : userProfile;

  const [phone, setPhone] = useState(profile?.phone || '');
  const [saving, setSaving] = useState(false);

  const problem = phoneProblem(phone);

  const save = async (event) => {
    event.preventDefault();
    if (problem || saving) return;

    setSaving(true);

    try {
      // Says so itself when it fails
      await (isPartner ? updatePartnerProfile : updateUserProfile)({
        name: profile?.name,
        phone: phone.trim(),
        avatar: profile?.avatar ?? null
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <main className="flex w-full flex-1 flex-col justify-center bg-gradient-to-b from-[#fff3ea] via-[#f8f9ff] to-[#f8f9ff] px-5 py-8">
      <form onSubmit={save} className="mx-auto w-full max-w-sm">
        <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-[#6ffbbe]/60 text-[#005236]">
          <Phone size={30} />
        </div>

        <h1 className="text-center text-lg font-extrabold text-[#0b1c30]">
          Add your mobile number
        </h1>

        <p className="mx-auto mt-1.5 max-w-xs text-center text-xs leading-relaxed text-[#4e5c92]">
          {isPartner
            ? 'A phone number is needed to use GigEzee. Customers call it when they book you.'
            : 'A phone number is needed to use GigEzee. Your helper calls it when they are on the way.'}
        </p>

        <label className="mt-5 block">
          <span className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
            Phone Number
          </span>

          <input
            type="tel"
            autoComplete="tel"
            required
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
            placeholder="+91 98765 43210"
            className={`mt-1.5 w-full rounded-full border px-4 py-2.5 text-sm focus:outline-none focus:ring-2 ${
              phone && problem
                ? 'border-red-300 bg-red-50/60 focus:ring-red-300/50'
                : 'border-slate-200 bg-white focus:ring-[#ff6a00]/40'
            }`}
          />

          {phone && problem && (
            <span className="mt-1 block text-[10px] font-semibold text-red-500">
              {problem}
            </span>
          )}
        </label>

        <button
          type="submit"
          disabled={Boolean(problem) || saving}
          className="mt-5 w-full rounded-full bg-gradient-to-r from-[#ff6a00] to-[#ff9a56] py-3.5 text-sm font-bold text-white shadow-lg shadow-[#ff6a00]/30 transition-all active:scale-98 disabled:from-slate-200 disabled:to-slate-200 disabled:text-slate-400 disabled:shadow-none"
        >
          {saving ? 'Saving…' : 'Save and continue'}
        </button>

        <button
          type="button"
          onClick={logout}
          className="mt-3 w-full py-2 text-center text-[11px] font-bold text-[#4e5c92] hover:underline"
        >
          Log Out
        </button>
      </form>
    </main>
  );
};
