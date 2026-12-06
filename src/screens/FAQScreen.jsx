import React, { useState } from 'react';
import { SubHeader } from '../components/SubHeader';
import { useApp } from '../context/AppContext';

// Used until the FAQ stored by GigEzee staff loads. Fees come from the
// backend settings, so the answers stay accurate
const buildFaqs = ({ trustFee, commissionPercent }) => [
  {
    q: 'How do I book a helper?',
    a: 'From the Home screen, browse verified helpers nearby and tap "Quick Book" on any card. Pick a service, date and time, then confirm — your request is sent instantly.'
  },
  {
    q: 'What is the Safety PIN for?',
    a: 'Each booking generates a 4-digit Safety PIN. Share it with your helper only after they arrive, to confirm you are handing over access to the verified person.'
  },
  {
    q: 'How do I cancel or reschedule a booking?',
    a: 'Until your helper accepts, you can tap "Cancel request" on the Requests tab. After that, use the in-app chat or call button to coordinate changes directly with your helper.'
  },
  {
    q: 'How does payment work?',
    a: 'Pricing is shown upfront on the booking screen, including a small trust fee. Extra parts are only added if you approve them. Once the job is done, you pay securely in the app with Razorpay (UPI, card or netbanking), and the bill is saved in Profile → Billing History.'
  },
  {
    q: 'As a partner, how much do I earn from a job?',
    a: `You set your own price. GigEzee keeps a ${commissionPercent}% commission on the job price, and every extra part you add is passed to you in full. The ₹${trustFee} trust fee is paid by the customer, not you. Tap the receipt icon in your chat with a customer to see exactly what you earned from each job.`
  },
  {
    q: 'How do I rate a helper after service?',
    a: 'Once your service is marked "Completed & Verified" on the Live Tracking screen, a rating card appears where you can give 1-5 stars and an optional comment.'
  },
  {
    q: 'How do I become a Service Partner?',
    a: 'Service Partners have their own account. Log out, open Service Partner Sign Up, and upload your Aadhaar, PAN and Voter ID (use a different email from your member account). After you log in, the Partner Dashboard lets you go online and receive nearby job requests.'
  },
  {
    q: 'Is my personal information safe?',
    a: 'Yes. We only share the details needed to complete a booking. See our Terms & Policy page for the full privacy policy.'
  }
];

export const FAQScreen = () => {
  const { trustFee, platformCommissionPercent, appContent } = useApp();
  const [openIndex, setOpenIndex] = useState(0);

  // {trust_fee} and {commission_percent} in the stored answers are
  // filled in with the current settings
  const fillFees = (text) =>
    String(text)
      .replaceAll('{trust_fee}', trustFee)
      .replaceAll('{commission_percent}', platformCommissionPercent);

  const faqs = appContent.faq?.length
    ? appContent.faq.map((item) => ({ q: fillFees(item.q), a: fillFees(item.a) }))
    : buildFaqs({
        trustFee,
        commissionPercent: platformCommissionPercent
      });

  return (
    <div className="flex-1 flex flex-col relative w-full bg-[#f8f9ff]">
      <SubHeader title="FAQ" />

      <main className="flex-1 flex flex-col relative w-full pb-10 px-4 space-y-2 pt-4">
        {faqs.map((item, idx) => {
          const isOpen = openIndex === idx;
          return (
            <div key={idx} className="bg-white rounded-2xl shadow-xs border border-slate-100 overflow-hidden">
              <button
                onClick={() => setOpenIndex(isOpen ? -1 : idx)}
                className="w-full flex items-center justify-between gap-3 p-3.5 text-left"
              >
                <span className="text-sm font-bold text-[#0b1c30]">{item.q}</span>
                <span
                  className={`material-symbols-outlined text-[18px] text-[#a14000] shrink-0 transition-transform ${
                    isOpen ? 'rotate-180' : ''
                  }`}
                >
                  expand_more
                </span>
              </button>
              {isOpen && (
                <p className="px-3.5 pb-3.5 text-xs text-slate-600 leading-relaxed">{item.a}</p>
              )}
            </div>
          );
        })}
      </main>
    </div>
  );
};
