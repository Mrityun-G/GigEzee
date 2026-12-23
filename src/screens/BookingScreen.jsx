import React, { useEffect, useMemo, useState } from 'react';
import { useApp } from '../context/AppContext';
import { BookingPlace } from '../components/BookingPlace';
import { DEFAULT_TIME_SLOTS, getSlotStart } from '../lib/schedule';
import { durationLabel } from '../lib/jobs';
import { serviceCardImage } from '../lib/serviceImages';
import { formatRupees, gstLines, halfRate } from '../lib/tax';
import {
  CARE_TIME_SLOTS,
  MAX_CARE_HOURS,
  RELATIONS,
  baseMinutesOf,
  bookForProblem,
  careEndLabel,
  isCareService,
  priceForHours
} from '../lib/bookFor';

// One job: what it covers, who it's for, when, and the bill. Sending it
// tells every partner online nearby; the first to accept gets it.
export const BookingScreen = () => {
  const {
    selectedService,
    selectedDate,
    setSelectedDate,
    selectedTime,
    setSelectedTime,
    trustFee,
    gstPercent,
    gstin,
    handleConfirmBooking,
    navigateTo,
    userCoords,
    locationStatus,
    bookFor,
    setBookFor,
    careHours,
    setCareHours,
    jobRadiusKm
  } = useApp();

  const job = selectedService?.id ? selectedService : null;
  const jobPhoto = job && serviceCardImage(job.title);

  // Care services (Child Care, Elder & Pets) are booked by the hour
  const isCare = isCareService(job);
  const baseHours = Math.max(1, Math.ceil(baseMinutesOf(job) / 60));
  const bookedHours = isCare ? careHours || baseHours : null;

  useEffect(() => {
    if (isCare && !careHours) {
      setCareHours(baseHours);
    } else if (!isCare && careHours) {
      setCareHours(null);
    }
  }, [isCare, careHours, baseHours, setCareHours]);

  // The person the partner will meet, when booking for someone else
  const isForSomeoneElse = bookFor.relation !== 'SELF';
  const isForChild = bookFor.relation === 'CHILD';

  const updateBookFor = changes =>
    setBookFor(previous => ({ ...previous, ...changes }));

  // For the member the place comes from their phone. For anyone else only
  // the member knows it, so the address starts empty for them to fill in.
  const chooseRelation = relation => updateBookFor({ relation });

  const isPlaceMissing =
    !isForSomeoneElse && !userCoords && locationStatus !== 'finding';

  const bookForError = bookForProblem(bookFor);

  // The server only sends these to partners whose police check passed
  const needsPoliceCheck = Boolean(job?.requiresPoliceVerification) || isForChild;

  // Generate the next 30 calendar dates dynamically.
  const dates = useMemo(() => {
    const today = new Date();

    return Array.from({ length: 30 }, (_, index) => {
      const date = new Date(
        today.getFullYear(),
        today.getMonth(),
        today.getDate() + index
      );

      const label =
        index === 0
          ? 'Today'
          : index === 1
            ? 'Tomorrow'
            : date.toLocaleDateString('en-IN', {
                weekday: 'short'
              });

      const day = String(date.getDate());
      const value = `${label} ${day}`;

      const isoDate = [
        date.getFullYear(),
        String(date.getMonth() + 1).padStart(2, '0'),
        String(date.getDate()).padStart(2, '0')
      ].join('-');

      return {
        label,
        day,
        value,
        isoDate
      };
    });
  }, []);

  const selectedDateEntry = dates.find(
    date => date.value === selectedDate
  );

  // Care can also start early morning or in the evening (e.g. 6 PM to
  // midnight). Partners who don't work at the chosen time, or already have
  // a job then, aren't asked.
  const times = isCare ? CARE_TIME_SLOTS : DEFAULT_TIME_SLOTS;

  // Saving a request takes a few seconds; a second tap would send it twice
  const [sending, setSending] = useState(false);

  const sendRequest = async () => {
    setSending(true);

    // On success the screen moves to tracking, so it stays disabled
    if (!(await handleConfirmBooking())) {
      setSending(false);
    }
  };

  // Times that have already gone by today aren't shown
  const upcomingSlots = times
    .map(time => ({ time, start: getSlotStart(selectedDateEntry?.isoDate, time) }))
    .filter(({ start }) => start !== null && start > Date.now());

  const isSelectedTimeAvailable = upcomingSlots.some(
    slot => slot.time === selectedTime
  );

  // Clear a chosen time once it has gone by
  useEffect(() => {
    if (selectedTime && !isSelectedTimeAvailable) {
      setSelectedTime('');
    }
  }, [selectedTime, isSelectedTimeAvailable, setSelectedTime]);

  const numericTrustFee = Number(trustFee) || 0;
  const servicePrice = priceForHours(job, bookedHours);
  // Same bill handleConfirmBooking saves: GST on top, while it's charged
  const bill = gstLines(servicePrice + numericTrustFee, gstPercent);
  const totalAmount = bill.total;

  const selectedStart =
    upcomingSlots.find(slot => slot.time === selectedTime)?.start ?? null;

  // Opened without choosing a job (after a refresh, for example)
  if (!job) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 px-6 text-center bg-[#f8f9ff]">
        <span className="material-symbols-outlined text-[32px] text-[#a14000]">handyman</span>
        <h1 className="text-base font-extrabold text-[#0b1c30]">No job selected</h1>
        <button
          type="button"
          onClick={() => navigateTo('home', 'home')}
          className="px-5 py-2.5 rounded-full bg-[#ff6a00] hover:bg-[#a14000] text-white text-xs font-bold shadow-md active:scale-95 transition-all"
        >
          Choose a job
        </button>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col relative w-full bg-[#f8f9ff]">
      {/* Header */}
      <header className="sticky top-0 inset-x-0 z-40 bg-[#f8f9ff]/90 backdrop-blur-xl shadow-[0_1px_8px_rgba(0,0,0,0.04)] border-b border-slate-100">
        <div className="h-16 px-4 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <button
              aria-label="Go Back"
              onClick={() => navigateTo('home', 'home')}
              className="w-10 h-10 flex items-center justify-center rounded-full text-[#0b1c30] hover:bg-[#eff4ff] active:scale-95 transition-all shrink-0"
              type="button"
            >
              <span className="material-symbols-outlined text-[24px]">
                arrow_back
              </span>
            </button>

            <button
              aria-label="Go to Home"
              onClick={() => navigateTo('home', 'home')}
              className="shrink-0 active:scale-95 transition-transform"
              type="button"
            >
              <img
                alt="GigEzee Community Logo"
                className="h-7 w-auto object-contain"
                src="/logo.svg"
              />
            </button>

            <div className="flex flex-col min-w-0">
              <span className="text-sm font-bold text-[#0b1c30] truncate">Book a job</span>
            </div>
          </div>

        </div>
      </header>

      <main className="flex-1 flex flex-col relative w-full pb-36">
        <div className="px-4 pt-4 flex flex-col gap-4">
          {/* The job */}
          <div className="bg-white rounded-2xl p-3 shadow-md flex flex-col gap-3 border border-slate-100">
            {jobPhoto ? (
              <img
                src={jobPhoto}
                alt=""
                className="w-full aspect-[16/9] rounded-[12px] object-cover"
              />
            ) : (
              <div className="w-full aspect-[16/9] rounded-[12px] bg-[#e5eeff] text-[#4e5c92] flex items-center justify-center">
                <span className="material-symbols-outlined text-[48px]">
                  {job.icon || 'home_repair_service'}
                </span>
              </div>
            )}

            <div className="px-1 pb-1 flex flex-col gap-1.5">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-xl font-extrabold text-[#0b1c30] tracking-tight leading-tight">
                  {job.title}
                </h2>
                <div className="flex flex-col items-end shrink-0">
                  <span className="text-lg font-extrabold text-[#a14000] leading-tight">
                    {`₹${job.price.toLocaleString('en-IN')}`}
                  </span>
                  {job.durationMinutes && (
                    <span className="text-[11px] text-slate-500">
                      {`for ${durationLabel(job.durationMinutes)}`}
                    </span>
                  )}
                </div>
              </div>

              {job.desc && (
                <p className="text-sm text-[#5a4136] leading-relaxed">{job.desc}</p>
              )}
            </div>
          </div>

          {/* What happens after sending */}
          <div className="flex items-start gap-2.5 p-3 rounded-2xl bg-[#dce9ff] text-[#0b1c30]">
            <span className="material-symbols-outlined text-[#a14000] text-[20px] shrink-0">
              radar
            </span>
            <p className="text-xs leading-relaxed">
              {`Your request goes to every partner online within ${jobRadiusKm} km. The first to accept gets the job, and you'll see their name and number then.`}
            </p>
          </div>

          {/* Who the booking is for */}
          <div className="bg-white rounded-2xl p-4 shadow-xs flex flex-col gap-3 border border-slate-100">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-[#0b1c30] flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[#4e5c92] text-[18px]">
                  diversity_3
                </span>
                Who is this for?
              </h3>

              {isForSomeoneElse && (
                <span className="text-[11px] text-[#4e5c92] bg-[#eff4ff] px-2 py-0.5 rounded-full font-medium">
                  You manage & pay
                </span>
              )}
            </div>

            <div className="flex gap-1.5 overflow-x-auto pb-1">
              {RELATIONS.map(relation => {
                const isSelected = bookFor.relation === relation.value;

                return (
                  <button
                    key={relation.value}
                    type="button"
                    onClick={() => chooseRelation(relation.value)}
                    aria-pressed={isSelected}
                    className={`shrink-0 flex items-center gap-1 px-3 py-2 rounded-full text-xs font-bold border transition-all ${
                      isSelected
                        ? 'bg-[#ff6a00] text-white border-[#ff6a00] shadow-sm'
                        : 'bg-[#eff4ff] text-[#0b1c30] border-transparent hover:bg-slate-100'
                    }`}
                  >
                    <span className="material-symbols-outlined text-[15px]">
                      {relation.icon}
                    </span>
                    {relation.label}
                  </button>
                );
              })}
            </div>

            {!isForSomeoneElse && <BookingPlace />}

            {isForSomeoneElse && (
              <div className="flex flex-col gap-2">
                <div className={isForChild ? 'grid grid-cols-[1fr_88px] gap-2' : 'flex flex-col'}>
                  <input
                    value={bookFor.name}
                    onChange={event => updateBookFor({ name: event.target.value.slice(0, 100) })}
                    placeholder={isForChild ? "Child's name" : 'Their name'}
                    aria-label={isForChild ? "Child's name" : 'Name of the person'}
                    autoComplete="off"
                    className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
                  />

                  {isForChild && (
                    <input
                      value={bookFor.age}
                      onChange={event => updateBookFor({ age: event.target.value.replace(/\D/g, '').slice(0, 2) })}
                      placeholder="Age"
                      aria-label="Child's age"
                      inputMode="numeric"
                      className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
                    />
                  )}
                </div>

                <input
                  value={bookFor.phone}
                  onChange={event => updateBookFor({ phone: event.target.value.replace(/[^\d+ ]/g, '').slice(0, 16) })}
                  placeholder={isForChild ? 'Phone at home (optional)' : 'Their phone number'}
                  aria-label="Phone number"
                  inputMode="tel"
                  autoComplete="off"
                  className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
                />

                <input
                  value={bookFor.address}
                  onChange={event => updateBookFor({ address: event.target.value.slice(0, 300) })}
                  placeholder="Address the partner should go to"
                  aria-label="Visit address"
                  className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40"
                />

                <textarea
                  value={bookFor.notes}
                  onChange={event => updateBookFor({ notes: event.target.value.slice(0, 1000) })}
                  placeholder={
                    isForChild
                      ? 'Notes for the partner: school pickup time, meals, allergies, homework, bedtime…'
                      : 'Notes for the partner (optional)'
                  }
                  aria-label="Notes for the partner"
                  rows={3}
                  className="w-full rounded-xl border border-slate-200 bg-[#f8f9ff] px-3 py-2.5 text-xs text-[#0b1c30] focus:outline-none focus:ring-2 focus:ring-[#ff6a00]/40 resize-none"
                />

                <div className="flex items-start gap-2 p-2.5 rounded-xl bg-[#dce9ff] text-[#0b1c30]">
                  <span className="material-symbols-outlined text-[#a14000] text-[18px] shrink-0">
                    lock
                  </span>
                  <p className="text-[11px] leading-relaxed">
                    {isForChild
                      ? 'The arrival and completion codes stay on your phone. When the partner reaches, they will call you; read out the arrival code only once you have confirmed they are at your door. Track them live from the Requests tab.'
                      : 'The arrival and completion codes stay on your phone. When the partner reaches, share the arrival code only once the person at home confirms they are there. Track them live from the Requests tab.'}
                  </p>
                </div>

                {bookForError && (
                  <p className="text-[11px] text-[#a14000] font-semibold">
                    {bookForError}
                  </p>
                )}
              </div>
            )}

            {needsPoliceCheck && (
              <div className="flex items-start gap-2 p-2.5 rounded-xl bg-[#6ffbbe]/30 text-[#002113]">
                <span
                  className="material-symbols-outlined text-[18px] shrink-0"
                  style={{ fontVariationSettings: "'FILL' 1" }}
                >
                  verified_user
                </span>
                <p className="text-[11px] leading-relaxed font-medium">
                  This job is only sent to partners whose police verification has been checked by GigEzee.
                </p>
              </div>
            )}
          </div>

          {/* Care is booked by the hour */}
          {isCare && (
            <div className="bg-white rounded-2xl p-4 shadow-xs flex items-center justify-between gap-3 border border-slate-100">
              <div className="flex flex-col min-w-0">
                <h3 className="text-sm font-bold text-[#0b1c30] flex items-center gap-1.5">
                  <span className="material-symbols-outlined text-[#4e5c92] text-[18px]">
                    hourglass_top
                  </span>
                  How many hours?
                </h3>
                <span className="text-[11px] text-[#5a4136]">
                  {selectedStart != null
                    ? careEndLabel(selectedStart, bookedHours)
                    : 'Pick a start time below; evening slots run up to midnight'}
                </span>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  aria-label="Fewer hours"
                  onClick={() => setCareHours(Math.max(1, bookedHours - 1))}
                  disabled={bookedHours <= 1}
                  className="w-8 h-8 rounded-full bg-[#eff4ff] text-[#0b1c30] disabled:opacity-40 flex items-center justify-center active:scale-95"
                >
                  <span className="material-symbols-outlined text-[18px]">remove</span>
                </button>

                <span className="text-sm font-extrabold text-[#0b1c30] min-w-[44px] text-center">
                  {bookedHours} hr{bookedHours === 1 ? '' : 's'}
                </span>

                <button
                  type="button"
                  aria-label="More hours"
                  onClick={() => setCareHours(Math.min(MAX_CARE_HOURS, bookedHours + 1))}
                  disabled={bookedHours >= MAX_CARE_HOURS}
                  className="w-8 h-8 rounded-full bg-[#eff4ff] text-[#0b1c30] disabled:opacity-40 flex items-center justify-center active:scale-95"
                >
                  <span className="material-symbols-outlined text-[18px]">add</span>
                </button>
              </div>
            </div>
          )}

          {/* Date and Time Selection */}
          <div className="bg-white rounded-2xl p-4 shadow-xs flex flex-col gap-3 border border-slate-100">
            <div className="flex items-center justify-between gap-2">
  <h3 className="text-sm font-bold text-[#0b1c30] flex items-center gap-1.5">
    <span className="material-symbols-outlined text-[#4e5c92] text-[18px]">
      calendar_today
    </span>
    Choose Date & Time
  </h3>

  <label className="relative flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#eff4ff] text-[#0b1c30] text-xs font-bold cursor-pointer hover:bg-[#dce9ff]">
    <span className="material-symbols-outlined text-[17px] text-[#ff6a00]">
      calendar_month
    </span>
    <span>Calendar</span>
    <span className="material-symbols-outlined text-[17px]">
      expand_more
    </span>

    <input
      type="date"
      aria-label="Choose booking date"
      min={dates[0]?.isoDate}
      max={dates[dates.length - 1]?.isoDate}
      value={selectedDateEntry?.isoDate || ''}
      onChange={event => {
        const isoDate = event.target.value;
        if (!isoDate) return;

        const date = new Date(`${isoDate}T12:00:00`);
        const today = new Date();
        const isToday =
          date.getFullYear() === today.getFullYear() &&
          date.getMonth() === today.getMonth() &&
          date.getDate() === today.getDate();

        const tomorrow = new Date(
          today.getFullYear(),
          today.getMonth(),
          today.getDate() + 1
        );

        const isTomorrow =
          date.getFullYear() === tomorrow.getFullYear() &&
          date.getMonth() === tomorrow.getMonth() &&
          date.getDate() === tomorrow.getDate();

        const label = isToday
          ? 'Today'
          : isTomorrow
            ? 'Tomorrow'
            : date.toLocaleDateString('en-IN', {
                weekday: 'short'
              });

        setSelectedDate(`${label} ${date.getDate()}`);
        setSelectedTime('');
      }}
      className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
    />
  </label>
</div>


            {/* Dynamic Date Pills */}
            <div
  className="flex gap-2 overflow-x-auto overflow-y-hidden pb-3"
  style={{
    scrollbarWidth: 'thin',
    scrollbarColor: '#ff6a00 #eff4ff',
    WebkitOverflowScrolling: 'touch'
  }}
>
              {dates.map(date => {
                const isSelected = selectedDate === date.value;
                return (
                  <button
                    key={date.isoDate}
                    onClick={() => {
                      setSelectedDate(date.value);
                      setSelectedTime('');
                    }}
                    className={`flex flex-col items-center justify-center py-2 px-3.5 rounded-2xl shrink-0 min-w-[68px] transition-all border ${
                      isSelected
                        ? 'bg-[#ff6a00] text-white border-[#ff6a00] shadow-sm'
                        : 'bg-[#eff4ff] text-[#0b1c30] border-transparent hover:bg-slate-100'
                    }`}
                    type="button"
                  >
                    <span
                      className={`text-[10px] uppercase font-bold ${
                        isSelected ? 'text-white' : 'text-[#5a4136]'
                      }`}
                    >
                      {date.label}
                    </span>

                    <span className="text-base font-extrabold">
                      {date.day}
                    </span>

                  </button>
                );
              })}
            </div>

            {/* Available Time Slots */}
            <div className="flex flex-col gap-1.5 pt-1">
              <span className="text-xs font-bold text-slate-500">
                Choose a start time
              </span>

              {!selectedDateEntry ? (
                <div className="rounded-xl bg-[#eff4ff] p-3 text-xs text-slate-600">
                  Pick a date above first.
                </div>
              ) : upcomingSlots.length === 0 ? (
                <div className="rounded-xl bg-[#eff4ff] p-3 text-xs text-slate-600">
                  No more time slots today. Please pick another date.
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-1.5">
                  {upcomingSlots.map(({ time }) => {
                    const isSelected = selectedTime === time;

                    return (
                      <button
                        key={time}
                        onClick={() => setSelectedTime(time)}
                        className={`p-2.5 rounded-xl text-left text-xs font-semibold flex items-center justify-between transition-all border ${
                          isSelected
                            ? 'bg-[#eff4ff] text-[#a14000] border-[#ff6a00]'
                            : 'bg-white hover:bg-slate-50 text-[#0b1c30] border-slate-200'
                        }`}
                        type="button"
                      >
                        <div className="flex items-center gap-2">
                          <span className="material-symbols-outlined text-[16px] text-slate-400">
                            schedule
                          </span>

                          <span>{time}</span>
                        </div>

                        {isSelected && (
                          <span className="text-[10px] bg-[#ffdbcc] text-[#7b2f00] px-2 py-0.5 rounded-full font-bold">
                            Selected
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Pricing Breakdown */}
          <div className="bg-white rounded-2xl p-4 shadow-xs flex flex-col gap-2.5 border border-slate-100">
            <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              Transparent Bill Breakdown
            </h4>

            <div className="space-y-1.5 text-xs text-[#0b1c30]">
              <div className="flex justify-between gap-3">
                <span className="text-[#5a4136]">
                  {job.title}
                  {bookedHours ? ` · ${bookedHours} hr${bookedHours === 1 ? '' : 's'}` : ''}
                  {isForSomeoneElse && bookFor.name.trim() ? ` · for ${bookFor.name.trim()}` : ''}
                </span>

                <span className="font-bold shrink-0">
                  ₹{servicePrice.toLocaleString('en-IN')}
                </span>
              </div>

              <div className="flex justify-between gap-3">
                <span className="text-[#5a4136] flex items-center gap-1">
                  <span>Trust Shield & Neighbor Guarantee</span>

                  <span className="material-symbols-outlined text-[13px] text-[#00ae78]">
                    verified
                  </span>
                </span>

                <span className="font-bold shrink-0">
                  ₹{numericTrustFee.toLocaleString('en-IN')}
                </span>
              </div>

              {bill.tax > 0 && (
                <>
                  <div className="flex justify-between gap-3">
                    <span className="text-[#5a4136]">{`CGST (${halfRate(gstPercent)}%)`}</span>
                    <span className="font-bold shrink-0">{formatRupees(bill.cgst)}</span>
                  </div>

                  <div className="flex justify-between gap-3">
                    <span className="text-[#5a4136]">{`SGST (${halfRate(gstPercent)}%)`}</span>
                    <span className="font-bold shrink-0">{formatRupees(bill.sgst)}</span>
                  </div>

                  {gstin && (
                    <p className="text-[10px] text-slate-400">{`GSTIN: ${gstin}`}</p>
                  )}
                </>
              )}

              <div className="flex justify-between text-[#006c49] font-medium">
                <span>No hidden charges</span>
                <span>Extra parts only with your approval</span>
              </div>
            </div>

            <div className="pt-2 border-t border-slate-100 flex justify-between items-center bg-[#eff4ff] p-2.5 rounded-xl">
              <div>
                <span className="text-xs font-bold text-[#0b1c30] block">
                  Total Amount Payable
                </span>

                <span className="text-[10px] text-slate-500">
                  Pay securely with Razorpay after the work is done
                </span>
              </div>

              <span className="text-lg font-extrabold text-[#a14000]">
                {formatRupees(totalAmount)}
              </span>
            </div>
          </div>
        </div>
      </main>

      {/* Bottom Sticky Confirmation Bar */}
      <div className="sticky bottom-0 inset-x-0 bg-white/95 backdrop-blur-xl shadow-[0_-4px_20px_rgba(11,28,48,0.08)] px-4 py-3 pb-safe z-40 border-t border-slate-100">
        <div className="flex items-center gap-3">
          <div className="flex flex-col min-w-0 shrink-0">
            <span className="text-[11px] text-slate-500 font-medium">
              Total Cost
            </span>

            <span className="text-xl font-extrabold text-[#0b1c30]">
              {formatRupees(totalAmount)}
            </span>
          </div>

          <button
  onClick={sendRequest}
  disabled={
    sending ||
    !selectedDateEntry ||
    !isSelectedTimeAvailable ||
    Boolean(bookForError) ||
    isPlaceMissing
  }
  className="flex-1 py-3.5 px-4 rounded-full bg-[#ff6a00] hover:bg-[#a14000] disabled:bg-slate-300 disabled:cursor-not-allowed text-white text-sm font-bold shadow-lg shadow-[#ff6a00]/30 active:scale-98 transition-all flex items-center justify-center gap-1.5"
  type="button"
>
  <span>
    {sending
      ? 'Sending…'
      : isForSomeoneElse && bookFor.name.trim()
        ? `Book for ${bookFor.name.trim().split(' ')[0]}`
        : 'Send Request'}
  </span>

  <span className="material-symbols-outlined text-[18px]">
    send
  </span>
</button>
        </div>
      </div>
    </div>
  );
};