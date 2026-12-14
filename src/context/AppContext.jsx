import React, {
  createContext,
  useCallback,
  useContext,
  useState,
  useEffect,
  useRef
} from 'react';

import {
  ref,
  onValue,
  set,
  update,
  remove,
  push,
  get,
  runTransaction
} from 'firebase/database';

import {
  onAuthStateChanged,
  createUserWithEmailAndPassword,
  signInWithEmailAndPassword,
  signOut,
  sendPasswordResetEmail,
  sendEmailVerification,
  updateProfile,
  updatePassword,
  reauthenticateWithCredential,
  EmailAuthProvider,
  deleteUser,
  GoogleAuthProvider,
  signInWithCredential
} from 'firebase/auth';

import {
  db,
  auth,
  isFirebaseConfigured
} from '../lib/firebase';

import { gstLines } from '../lib/tax';

import { authorizedFetch, authorizedFetchOrNull } from '../lib/authorizedFetch';
import { PORTAL } from '../lib/portal';
import { detectPlaceName } from '../lib/geo';
import { EVENTS, startAnalytics, track, trackScreen } from '../lib/analytics';
import { setErrorScreen, startErrorTracking } from '../lib/errorTracking';

import { useRoute } from '../lib/route';

import { uploadRepairPhoto, isHostedPhoto } from '../lib/repairPhoto';
import { chatVideoProblem, uploadChatVideo } from '../lib/chatVideo';

import { attachDiagnosisToOrder } from '../lib/diagnosis';

import {
  EMPTY_BOOK_FOR,
  bookForProblem,
  isCareService,
  priceForHours,
  relationLabel,
  toBookedFor
} from '../lib/bookFor';

import {
  haversineDistanceKm,
  estimateEtaMinutes,
  geocodeAddress
} from '../lib/geo';

import {
  DEFAULT_JOB_MINUTES,
  findClash,
  jobsToTimeRanges,
  toTimeRanges
} from '../lib/schedule';

import {
  supabase,
  isOAuthReturn,
  oauthReturnError
} from '../lib/supabase';

// When this tab started a Google sign-in. Google redirects the tab away
// and back, so sessionStorage survives the round trip while keeping the
// customer and partner tabs' sign-ins apart. It is also what marks the
// return: Supabase strips the tokens from the address bar as soon as its
// client is created, so the URL can't be relied on past the first render.
const GOOGLE_LOGIN_KEY = 'gigezee-google-login-started';
const GOOGLE_LOGIN_MAX_MS = 10 * 60 * 1000;

const markGoogleLoginStarted = () => {
  const startedAt = String(Date.now());

  try {
    sessionStorage.setItem(GOOGLE_LOGIN_KEY, startedAt);
  } catch {
    // Without storage the return can't be recognised as ours
  }

  try {
    // Backup for a return that lands outside this tab (the packaged app
    // sends the user through the system browser and back by deep link)
    localStorage.setItem(GOOGLE_LOGIN_KEY, startedAt);
  } catch {
    // Nothing to fall back on
  }
};

const isFresh = (value) => {
  const startedAt = Number(value);
  return startedAt > 0 && Date.now() - startedAt < GOOGLE_LOGIN_MAX_MS;
};

const googleLoginPending = () => {
  try {
    if (isFresh(sessionStorage.getItem(GOOGLE_LOGIN_KEY))) {
      return true;
    }
  } catch {
    // Fall through to the shared note
  }

  // The shared note only counts on the page load Google actually returned
  // to, so another tab reloading mid-sign-in doesn't claim it
  if (!isOAuthReturn) {
    return false;
  }

  try {
    return isFresh(localStorage.getItem(GOOGLE_LOGIN_KEY));
  } catch {
    return false;
  }
};

const clearGoogleLogin = () => {
  try {
    sessionStorage.removeItem(GOOGLE_LOGIN_KEY);
    // Notes left in the old shared place by a previous build
    localStorage.removeItem(GOOGLE_LOGIN_KEY);
  } catch {
    // Nothing to clear
  }
};

// Which app this is, customer or partner (see lib/portal.js)
export { PORTAL };

const LOGIN_LINK_SCREENS = {
  member: 'memberLogin',
  partner: 'partnerLogin'
};

const accountRoleOf = (backendUser) =>
  backendUser.role === 'PARTNER' ? 'partner' : 'member';

// The member's current booking, so a page reload brings back its
// tracking screen and rating card ({ uid, orderId } only; the order
// itself is read from Firebase)
const ACTIVE_ORDER_KEY = 'gigezee-active-order';

// Accounts that have been through the getting-started steps. Stored by
// uid so two people using one phone each see it once.
const ONBOARDED_KEY = 'gigezee-onboarded';

// Where the two keys above are kept: per tab during local development,
// to match the per-tab sign-in in lib/firebase.js
const loginStorage = () =>
  import.meta.env.DEV ? sessionStorage : localStorage;

// Starting state, also restored on logout so the next person to log in
// on this device never sees the previous user's profile, job or chat
const EMPTY_MEMBER_PROFILE = {
  id: null,
  firebase_uid: null,
  name: '',
  email: '',
  phone: '',
  avatar: '',
  role: 'MEMBER'
};

const EMPTY_PARTNER_PROFILE = {
  ...EMPTY_MEMBER_PROFILE,
  role: 'PARTNER'
};

const EMPTY_ORDER = {
  orderId: null,

  helperName: '',
  serviceTitle: '',

  safetyPin: null,
  completionOtp: null,

  currentStep: 0,
  etaMinutes: null,
  etaTime: '',

  currentRoad: '',
  totalPaid: 0,
  totalAmount: 0,
  paymentStatus: 'PENDING',
  status: 'PENDING',

  trafficCondition: '',

  rating: null,
  feedback: ''
};

// No helper or service picked yet: how a fresh app starts, and what a
// finished booking goes back to
const EMPTY_HELPER = {
  id: null,
  name: '',
  title: '',
  rating: 0,
  reviewsCount: 0,
  completionRate: '',
  distance: '',
  experience: '',
  avatar: '',
  hourlyRate: 0,
  vehicle: '',
  phone: ''
};

const EMPTY_SERVICE = {
  id: null,
  title: '',
  price: 0,
  duration: '',
  tag: '',
  desc: ''
};

// The booking date a fresh booking starts on: today, with no time picked
const todayLabel = () => `Today ${new Date().getDate()}`;

// A booking in one of these is over; nothing about it is still actionable.
// (COMPLETED is deliberately absent: the member still owes a payment and a
// rating after the work is done, so the request stays open to them.)
const CLOSED_BOOKING_STATUSES = ['DECLINED', 'EXPIRED', 'CANCELLED', 'WITHDRAWN'];

// Screens shown before login; a restored login moves past these
const SIGNED_OUT_SCREENS = [
  'landing',
  'offline',
  'welcome',
  'memberLogin',
  'memberSignup',
  'partnerLogin',
  'partnerSignup'
];


const AppContext = createContext(null);

const BACKEND_URL =
  import.meta.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';



// Firebase Realtime Database keys can't contain ".", "#", "$", "[", "]"
// Order IDs like "#KD-8924" need stripping.
const toDbKey = (orderId) =>
  String(orderId).replace(/[.#$[\]]/g, '');


// Arrival and completion codes rotate while they are on screen, so a code
// that was seen or overheard earlier stops working. The phone showing the
// code replaces it every OTP_ROTATE_MS; the one just replaced still works
// for OTP_GRACE_MS so a code read out right at the switch isn't rejected.
const OTP_ROTATE_MS = 60 * 1000;
const OTP_GRACE_MS = 30 * 1000;

// Field names on the order for each code
const ARRIVAL_OTP = {
  code: 'safetyPin',
  previous: 'previousSafetyPin',
  expiresAt: 'safetyPinExpiresAt'
};

const COMPLETION_OTP = {
  code: 'completionOtp',
  previous: 'previousCompletionOtp',
  expiresAt: 'completionOtpExpiresAt'
};

const generateOtp = () => {
  const value = new Uint32Array(1);
  crypto.getRandomValues(value);
  return String(1000 + (value[0] % 9000));
};

// A new code, keeping the old one for the grace period
const freshOtpFields = (fields, previousCode = null) => ({
  [fields.code]: generateOtp(),
  [fields.previous]: previousCode,
  [fields.expiresAt]: Date.now() + OTP_ROTATE_MS
});

const otpMatches = (order, fields, code) => {
  if (!order || !code) return false;

  if (String(order[fields.code] ?? '') === code) {
    return true;
  }

  // The previous code was replaced when the current one was issued
  const issuedAt =
    Number(order[fields.expiresAt] || 0) - OTP_ROTATE_MS;

  return (
    Boolean(order[fields.previous]) &&
    String(order[fields.previous]) === code &&
    Date.now() - issuedAt <= OTP_GRACE_MS
  );
};


// Turns the booking screen's labels (e.g. "Tomorrow 1" and
// "10:30 AM - 11:30 AM") into a timestamp for the start of the visit.
// The date label ends with a day of the month within the next 31 days.
const getScheduledTimestamp = (dateLabel, timeLabel) => {
  const dayOfMonth = Number(String(dateLabel || '').match(/(\d{1,2})\s*$/)?.[1]);
  const time = String(timeLabel || '').match(/(\d{1,2}):(\d{2})\s*(AM|PM)?/i);

  if (!dayOfMonth || !time) {
    return null;
  }

  const today = new Date();

  for (let offset = 0; offset <= 31; offset += 1) {
    const date = new Date(
      today.getFullYear(),
      today.getMonth(),
      today.getDate() + offset
    );

    if (date.getDate() === dayOfMonth) {
      let hours = Number(time[1]) % 12;
      const meridiem = (time[3] || '').toUpperCase();

      if (meridiem === 'PM') {
        hours += 12;
      } else if (!meridiem) {
        hours = Number(time[1]);
      }

      date.setHours(hours, Number(time[2]), 0, 0);
      return date.getTime();
    }
  }

  return null;
};


// Error codes that mean the Firebase project itself isn't fully set up.
const AUTH_SETUP_ERROR_CODES = [
  'auth/configuration-not-found',
  'auth/operation-not-allowed',
  'auth/invalid-api-key',
  'auth/api-key-not-valid',
  'auth/project-not-found'
];

const isAuthSetupError = (err) =>
  AUTH_SETUP_ERROR_CODES.includes(err?.code);


// Translates Firebase Auth error codes into friendly user-facing copy.
const authErrorMessage = (err) => {
  const code = err?.code || '';

  if (code.includes('email-already-in-use')) {
    return 'That email is already registered — try logging in instead.';
  }

  if (
    code.includes('invalid-credential') ||
    code.includes('wrong-password') ||
    code.includes('user-not-found')
  ) {
    return 'Incorrect email or password.';
  }

  if (code.includes('weak-password')) {
    return 'Password should be at least 6 characters.';
  }

  if (code.includes('invalid-email')) {
    return 'Please enter a valid email address.';
  }

  if (code.includes('too-many-requests')) {
    return 'Too many attempts. Please try again in a moment.';
  }

  // fetch() couldn't reach the backend (offline, or the server is
  // restarting / waking up)
  if (err instanceof TypeError && /fetch/i.test(err.message)) {
    return "Couldn't reach the GigEzee server. Check your internet and try again in a minute.";
  }

  return err?.message || 'Something went wrong. Please try again.';
};

// fetch() that tries again when the backend is briefly unreachable:
// a network error, or 502/503/504 while the server restarts after a
// deploy or wakes from sleep. Other responses are returned as they are.
const fetchWithRetry = async (url, options, retries = 2, delayMs = 4000) => {
  for (let attempt = 0; ; attempt += 1) {
    try {
      const response = await fetch(url, options);

      if (![502, 503, 504].includes(response.status) || attempt >= retries) {
        return response;
      }
    } catch (error) {
      if (attempt >= retries) {
        throw error;
      }
    }

    await new Promise((resolve) => setTimeout(resolve, delayMs));
  }
};


export const AppProvider = ({ children }) => {

  // =========================================================
  // Navigation & Role State
  // =========================================================

  const [role, setRole] = useState('welcome');

  const [currentScreen, setCurrentScreen] = useState('landing');

  // Latest screen, readable inside long-lived listeners
  const currentScreenRef = useRef(currentScreen);

  useEffect(() => {
    currentScreenRef.current = currentScreen;
  }, [currentScreen]);

  const [activeTab, setActiveTab] = useState('home');

  // Remembered across reloads; the app is translated from this in App.jsx
  const [language, setLanguage] = useState(() => {
    try {
      const saved = localStorage.getItem('gigezee-language');
      return ['en', 'ta', 'kn'].includes(saved) ? saved : 'en';
    } catch {
      return 'en';
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('gigezee-language', language);
    } catch {
      // Storage can be unavailable (e.g. private mode); the choice then lasts this session
    }

    document.documentElement.lang = language;
  }, [language]);

  // Detected from GPS (or picked) in the Header; empty until then
  const [location, setLocation] =
    useState('');

  // { lat, lng } of the member, used for distances to helpers
  const [userCoords, setUserCoords] =
    useState(null);

  const [isLocationModalOpen, setIsLocationModalOpen] =
    useState(false);


  // =========================================================
  // Auth State
  // =========================================================

  const [authUser, setAuthUser] = useState(null);

  // True between signing up and finishing (or skipping) onboarding
  const [needsOnboarding, setNeedsOnboarding] = useState(false);

  const [authLoading, setAuthLoading] =
    useState(false);

  // While a login/sign-up is running it decides where to go, not the
  // auth listener (which would race it)
  const loginInProgressRef = useRef(false);

  // True until Firebase has said whether anyone is still logged in (and, if
  // so, their dashboard has been restored). Without it every reload flashes
  // the landing page before jumping to the home screen.
  const [authBooting, setAuthBooting] = useState(
    Boolean(isFirebaseConfigured && auth)
  );

  // True while a Google sign-in started in this tab is still being finished,
  // so the landing page isn't shown underneath it either
  const [googleCompleting, setGoogleCompleting] = useState(() =>
    googleLoginPending()
  );

  // A Google return is completed once, even across the remount that
  // StrictMode uses to re-run effects in development
  const googleCompletionRef = useRef(false);


  // =========================================================
  // Partner KYC
  // =========================================================

  const [partnerKyc, setPartnerKyc] = useState(null);


  // =========================================================
  // Analytics and crash reporting
  // =========================================================

  useEffect(() => {
    startAnalytics();
    startErrorTracking();
  }, []);


  // Every screen change is reported once, so the booking funnel can be
  // followed even though the whole app lives at one URL.
  useEffect(() => {
    setErrorScreen(currentScreen);
    trackScreen(currentScreen, role);
  }, [currentScreen, role]);


  // =========================================================
  // Firebase Auth Listener
  // =========================================================

useEffect(() => {
  if (!isFirebaseConfigured || !auth) return;

  const unsubscribe = onAuthStateChanged(
    auth,
    async (user) => {

      setAuthUser(user);

      // Google accounts arrive already verified; an email/password one
      // only becomes verified once they follow the link we sent.
      setEmailVerified(!user || user.emailVerified);

      // No logged-in Firebase user
      if (!user) {
        setAuthBooting(false);
        return;
      }

      try {

        // Signed with this user's own token: the backend only hands back
        // the profile belonging to the account that asked for it.
        const idToken = await user.getIdToken();

        const response = await fetch(
          `${BACKEND_URL}/users/firebase/${user.uid}`,
          { headers: { Authorization: `Bearer ${idToken}` } }
        );

        if (!response.ok) {

          console.warn(
            'Backend profile not found for Firebase user'
          );

          return;
        }

        const backendUser = await response.json();

        // Logged out (e.g. wrong login page) while this was loading
        if (auth.currentUser?.uid !== user.uid) {
          return;
        }

        // -------------------------------------------------
        // MEMBER
        // -------------------------------------------------

        if (backendUser.role === 'MEMBER') {

          setUserProfile((previous) => ({
            ...previous,
            ...backendUser
          }));

        }

        // -------------------------------------------------
        // PARTNER / WORKER
        // -------------------------------------------------

        if (backendUser.role === 'PARTNER') {

          setPartnerProfile((previous) => ({
            ...previous,
            ...backendUser
          }));

        }

        // -------------------------------------------------
        // Still logged in after a page reload: go back to the
        // account's own dashboard instead of the landing page
        // -------------------------------------------------

        const restoredRole = accountRoleOf(backendUser);

        if (restoredRole === 'partner') {
          setPartnerProfile((previous) => ({ ...previous, ...backendUser }));

          // Pick the partner's active booking back up; the order listener
          // then loads it from Firebase. Without this, a partner who
          // accepts a job and then reloads the page loses the job because
          // activeOrder was never saved to storage.
          const restoreOrder = (orderId) =>
            setActiveOrder((previous) =>
              previous.orderId
                ? previous
                : { ...EMPTY_ORDER, orderId }
            );

          let savedOrderId = null;

          try {
            const saved = JSON.parse(
              loginStorage().getItem(ACTIVE_ORDER_KEY) || 'null'
            );

            if (saved?.orderId && saved.uid === user.uid) {
              savedOrderId = saved.orderId;
              restoreOrder(savedOrderId);
            }
          } catch {
            // Nothing saved
          }

          // Nothing remembered on this device (logged out since, storage
          // cleared, another phone): ask the server, so a finished job
          // can still be paid and one under way still followed. Not
          // awaited, so the splash screen doesn't wait on it.
          if (!savedOrderId) {
            authorizedFetchOrNull('/me/open-booking')
              .then((open) => {
                if (
                  open?.firebase_order_id &&
                  auth.currentUser?.uid === user.uid
                ) {
                  restoreOrder(open.firebase_order_id);
                }
              })
              .catch((error) => {
                console.warn('Could not check for an open booking:', error.message);
              });
          }
        } else {
          setUserProfile((previous) => ({ ...previous, ...backendUser }));

          // Pick the member's booking back up; the order listener then
          // loads it from Firebase
          const restoreOrder = (orderId) =>
            setActiveOrder((previous) =>
              previous.orderId
                ? previous
                : { ...EMPTY_ORDER, orderId }
            );

          let savedOrderId = null;

          try {
            const saved = JSON.parse(
              loginStorage().getItem(ACTIVE_ORDER_KEY) || 'null'
            );

            if (saved?.orderId && saved.uid === user.uid) {
              savedOrderId = saved.orderId;
              restoreOrder(savedOrderId);
            }
          } catch {
            // Nothing saved
          }

          // Nothing remembered on this device (logged out since, storage
          // cleared, another phone): ask the server, so a finished job
          // can still be paid and one under way still followed. Not
          // awaited, so the splash screen doesn't wait on it.
          if (!savedOrderId) {
            authorizedFetchOrNull('/me/open-booking')
              .then((open) => {
                if (
                  open?.firebase_order_id &&
                  auth.currentUser?.uid === user.uid
                ) {
                  restoreOrder(open.firebase_order_id);
                }
              })
              .catch((error) => {
                console.warn('Could not check for an open booking:', error.message);
              });
          }
        }

        // A partner's login isn't restored in the customer app (or the
        // reverse); that app stays on its own start screen
        if (
          !loginInProgressRef.current &&
          restoredRole === PORTAL &&
          SIGNED_OUT_SCREENS.includes(currentScreenRef.current)
        ) {
          setRole(restoredRole);
          setActiveTab('home');
          setCurrentScreen(restoredRole === 'partner' ? 'partner' : 'home');
        }

      } catch (error) {

        console.error(
          'Failed to load user profile:',
          error
        );
      } finally {
        // Every path above lands here, so the splash can never stick
        setAuthBooting(false);
      }
    }
  );

  // Firebase always reports once, but never leave the app on a splash
  // screen if it somehow doesn't
  const bootTimeout = setTimeout(() => setAuthBooting(false), 8000);

  return () => {
    clearTimeout(bootTimeout);
    unsubscribe();
  };

}, []);

// =========================================================
// Member Profile
// =========================================================

// Whether the signed-in account has confirmed its email address, and
// whether we have just sent them a fresh link
const [emailVerified, setEmailVerified] = useState(true);
const [verificationSent, setVerificationSent] = useState(false);

const [userProfile, setUserProfile] = useState(EMPTY_MEMBER_PROFILE);


// =========================================================
// Service Partner Profile
// =========================================================

const [partnerProfile, setPartnerProfile] = useState(EMPTY_PARTNER_PROFILE);

const [notificationsEnabled, setNotificationsEnabled] =
  useState(true);


  // =========================================================
  // Helper & Booking State
  // =========================================================

  const [selectedHelper, setSelectedHelper] = useState(EMPTY_HELPER);

  const [selectedService, setSelectedService] = useState(EMPTY_SERVICE);


  // Defaults to today with no time, so the customer must pick a free slot
  const [selectedDate, setSelectedDate] = useState(todayLabel);

  const [selectedTime, setSelectedTime] =
    useState('');

  // Who the booking is for (the member, or a guest, friend, relative or
  // their child) and, for care services, how many hours
  const [bookFor, setBookFor] = useState(EMPTY_BOOK_FOR);
  const [careHours, setCareHours] = useState(null);

  // What GigEzee AI worked out from the member's photo, carried
  // from the diagnosis screen through to the partner's job
  const [diagnosis, setDiagnosis] = useState(null);

  // Fees come from the backend (GET /config) so the app always shows
  // what is actually charged; these are only used until it answers
  const [trustFee, setTrustFee] = useState(20);
  const [platformCommissionPercent, setPlatformCommissionPercent] =
    useState(10);

  // GST added on top of new bookings - 0 until GigEzee has a GSTIN - and
  // the GSTIN printed on their bills (see lib/tax.js)
  const [gstPercent, setGstPercent] = useState(0);
  const [gstin, setGstin] = useState('');

  // The number customers without a smartphone call to book (offline mode)
  const [phoneBookingNumber, setPhoneBookingNumber] = useState('');

  // Whether new bookings use arrival and completion codes issued and checked
  // by the server (needs the server to reach the live orders), and whether
  // those codes also go out by SMS
  const [serverOtp, setServerOtp] = useState(false);
  const [smsCodes, setSmsCodes] = useState(false);

  // FAQ, Terms, offline-mode steps and complaint reasons, managed by
  // GigEzee staff in the database; screens fall back to their built-in
  // text until this loads
  const [appContent, setAppContent] = useState({});

  const loadAppSettings = useCallback(() => {
    fetch(`${BACKEND_URL}/config`)
      .then((response) => (response.ok ? response.json() : null))
      .then((config) => {
        if (!config) return;
        setTrustFee(Number(config.trust_fee));
        setPlatformCommissionPercent(
          Number(config.platform_commission_percent)
        );
        setGstPercent(Number(config.gst_charged_percent) || 0);
        setGstin(config.gstin || '');
        setPhoneBookingNumber(config.phone_booking_number || '');
        setServerOtp(Boolean(config.server_otp));
        setSmsCodes(Boolean(config.sms_codes));
      })
      .catch((error) => {
        console.error('Failed to load app settings:', error);
      });

    fetch(`${BACKEND_URL}/content`)
      .then((response) => (response.ok ? response.json() : null))
      .then((content) => {
        if (content) setAppContent(content);
      })
      .catch((error) => {
        console.error('Failed to load app content:', error);
      });
  }, []);

  useEffect(() => {
    loadAppSettings();
  }, [loadAppSettings]);


// =========================================================
// Active Order / Live Tracking
// =========================================================

const [activeOrder, setActiveOrder] = useState(EMPTY_ORDER);

// Remember the active booking (member or partner) until it's paid and
// rated (or closed), so a page reload doesn't lose an in-progress job.
useEffect(() => {
  if (!authUser?.uid || !activeOrder.orderId) {
    return;
  }

  const finished =
    (activeOrder.paymentStatus === 'PAID' && activeOrder.rating) ||
    CLOSED_BOOKING_STATUSES.includes(activeOrder.bookingStatus);

  try {
    if (finished) {
      loginStorage().removeItem(ACTIVE_ORDER_KEY);
    } else {
      loginStorage().setItem(
        ACTIVE_ORDER_KEY,
        JSON.stringify({ uid: authUser.uid, orderId: activeOrder.orderId })
      );
    }
  } catch {
    // Storage unavailable (private mode); the order just won't survive a reload
  }
}, [
  authUser?.uid,
  activeOrder.orderId,
  activeOrder.paymentStatus,
  activeOrder.rating,
  activeOrder.bookingStatus
]);

// Let go of the member's booking, so Requests goes back to its fresh
// "No active booking" page: the order, its chat and the partner's live
// location all leave the screen. Its record stays in Supabase (Billing
// History); only this device stops following it.
// (The setters below are declared further down; this only runs after
// render, by which time they all exist.)
const finishActiveOrder = () => {
  try {
    loginStorage().removeItem(ACTIVE_ORDER_KEY);
  } catch {
    // Storage unavailable (private mode)
  }

  setActiveOrder(EMPTY_ORDER);
  setPartnerLocation(null);
  setMessages([]);
  setIsChatOpen(false);
  setChatPartner('GigEzee Customer');
};

// A booking that was cancelled, declined or never answered is cleared by
// itself, straight away: the member has already been told why (a toast,
// and a notification for a decline or no answer), and the order listener
// has already sent the final status to the backend.
// A paid job is not: it stays on Requests until the member taps "Finish
// booking" (closeFinishedBooking), which saves it to their history first.
useEffect(() => {
  if (
    role !== 'member' ||
    !activeOrder.orderId ||
    !CLOSED_BOOKING_STATUSES.includes(activeOrder.bookingStatus)
  ) {
    return undefined;
  }

  const timer = setTimeout(finishActiveOrder, 0);

  return () => clearTimeout(timer);
}, [
  role,
  activeOrder.orderId,
  activeOrder.bookingStatus
]);

// Drives the dot on the Requests tab. activeOrder is always an object (it
// starts as EMPTY_ORDER), so testing it for truthiness pins the dot on
// forever; it has to follow the booking instead. Lit while a request is
// genuinely open, dark the moment it closes -- which is the same rule the
// effect above uses to decide whether the booking is still worth remembering.
const hasLiveRequest = Boolean(
  activeOrder.orderId &&
    !(activeOrder.paymentStatus === 'PAID' && activeOrder.rating) &&
    !CLOSED_BOOKING_STATUSES.includes(activeOrder.bookingStatus)
);

  // =========================================================
  // Firebase Active Order Listener
  // =========================================================

  // Read inside Firebase callbacks, which would otherwise see a stale role
  const roleRef = useRef(role);
  roleRef.current = role;

  // Last order state seen from Firebase, used to detect status changes
  const lastOrderSnapshotRef = useRef(null);

  // Status changes are made on the partner's device, so the member's
  // notifications must be raised here, when the change arrives via Firebase.
  const notifyMemberOfOrderChange = (previous, next) => {
    const helperName = next.helperName || 'Your partner';
    const serviceTitle = next.serviceTitle || 'your service';

    if (
      next.bookingStatus !== previous.bookingStatus &&
      next.bookingStatus === 'ACCEPTED'
    ) {
      addNotification('member', {
        title: 'Booking Accepted!',
        desc: `${helperName} accepted your request for ${serviceTitle}.`,
        screen: 'tracking',
        tab: 'requests'
      });
      showToast(`${helperName} accepted your booking!`);
    }

    if (
      next.bookingStatus !== previous.bookingStatus &&
      next.bookingStatus === 'DECLINED'
    ) {
      addNotification('member', {
        title: 'Booking Declined',
        desc: `${helperName} declined your request.`
      });
      showToast(`${helperName} declined your booking.`);
    }

    if (
      next.bookingStatus !== previous.bookingStatus &&
      next.bookingStatus === 'EXPIRED'
    ) {
      addNotification('member', {
        title: 'No Response from Partner',
        desc: `${helperName} didn't respond in time. Please book another helper.`
      });
      showToast(`${helperName} didn't respond in time.`);
    }

    Object.entries(next.extraCharges || {})
      .filter(
        ([chargeId, charge]) =>
          charge.status === 'PENDING' &&
          !previous.chargeIds?.includes(chargeId)
      )
      .forEach(([, charge]) => {
        addNotification('member', {
          title: 'Extra Cost Needs Approval',
          desc: `${helperName} needs ${charge.item} (₹${charge.amount}). Approve or decline it on the Requests screen.`,
          screen: 'tracking',
          tab: 'requests'
        });
        showToast(`Extra cost requested: ${charge.item} ₹${charge.amount}`);
      });

    if (next.repairPhotoAt && next.repairPhotoAt !== previous.repairPhotoAt) {
      addNotification('member', {
        title: 'Repair Photo Ready',
        desc: `${helperName} shared a photo of the finished repair. Check it with the bill on the Requests screen.`,
        screen: 'tracking',
        tab: 'requests'
      });
      showToast(`${helperName} shared a photo of the repair.`);
    }

    if (
      next.currentStep === 4 &&
      (previous.currentStep ?? 0) < 4
    ) {
      addNotification('member', {
        title: 'Work Started',
        desc: `${helperName} verified your arrival code and has started the service.`,
        screen: 'tracking',
        tab: 'requests'
      });
    }
  };

  // Last order payload sent to the backend, so unchanged snapshots are skipped
  const lastSyncedOrderRef = useRef(null);

  // Incremented after each successful sync so dependent data can reload
  const [backendSyncVersion, setBackendSyncVersion] = useState(0);

  // Keep a permanent copy of the order in Supabase (via the backend).
  // Firebase stays the live source; a failed sync never blocks the app.
  // The promise it returns always resolves, so it can be awaited safely.
  const syncOrderToBackend = (orderId, order) => {
    const payload = {
      firebase_order_id: String(orderId),
      customer_id: order.customerId || null,
      partner_id: order.partnerId || null,
      service_id: order.serviceId || null,
      booking_status: order.bookingStatus || order.status || null,
      current_step: Number.isFinite(order.currentStep)
        ? order.currentStep
        : null,
      address: order.area || null,
      latitude: order.customerLat ?? null,
      longitude: order.customerLng ?? null,
      total_amount: Number(order.totalAmount || 0),
      // GST included in that total; the backend checks it adds up
      gst_percent: Number(order.gstPercent || 0),
      cgst: Number(order.cgst || 0),
      sgst: Number(order.sgst || 0),
      // The arrival code rotates every minute; storing it would only
      // trigger a sync per rotation and keep a stale secret around
      safety_pin: null,
      payment_status: order.paymentStatus || null,
      amount_paid: Number(order.totalPaid || 0),
      razorpay_payment_id: order.paymentId || null,
      scheduled_at: order.scheduledAt || null,
      duration_minutes: order.durationMinutes || null,
      booked_for: order.bookedFor?.name
        ? {
            relation: order.bookedFor.relation,
            name: order.bookedFor.name,
            phone: order.bookedFor.phone || null,
            age: order.bookedFor.age ?? null,
            address: order.bookedFor.address || order.area || null,
            notes: order.bookedFor.notes || null
          }
        : null,
      created_at: order.createdAt || null,
      accepted_at: order.acceptedAt || null,
      completed_at: order.completedAt || null,
      paid_at: order.paidAt || null,
      extra_charges: Object.entries(order.extraCharges || {}).map(
        ([chargeId, charge]) => ({
          firebase_charge_id: chargeId,
          item: charge.item,
          amount: Number(charge.amount || 0),
          status: charge.status || 'PENDING',
          photo_url: isHostedPhoto(charge.photoUrl) ? charge.photoUrl : null,
          created_at: charge.createdAt || null,
          responded_at: charge.respondedAt || null
        })
      ),
      repair_photo_url: isHostedPhoto(order.repairPhotoUrl)
        ? order.repairPhotoUrl
        : null,
      rating: order.rating ? Number(order.rating) : null,
      feedback: order.feedback || null,
      // Server-issued codes for this booking (backend/app/otp.py)
      verification_mode: order.otpMode === 'server' ? 'SERVER' : null
    };

    const serialized = JSON.stringify(payload);

    if (lastSyncedOrderRef.current === serialized) {
      return Promise.resolve();
    }

    lastSyncedOrderRef.current = serialized;

    return authorizedFetch('/bookings/sync', {
      method: 'POST',
      body: serialized
    })
      .then(() => {
        // Let the partner overview reload the new numbers
        setBackendSyncVersion((version) => version + 1);
      })
      .catch((error) => {
        console.warn('Booking sync to backend failed:', error);
        lastSyncedOrderRef.current = null;
      });
  };

  useEffect(() => {
    // Firebase only allows signed-in users; stop listening after logout
    if (
      !isFirebaseConfigured ||
      !db ||
      !authUser?.uid ||
      !activeOrder.orderId
    ) {
      return;
    }

    const orderRef = ref(
      db,
      `orders/${toDbKey(activeOrder.orderId)}`
    );

    // The first snapshot is the baseline; only later changes notify
    lastOrderSnapshotRef.current = null;

    const unsubscribe = onValue(
      orderRef,
      (snapshot) => {
        const val = snapshot.val();

        if (val) {
          if (
            lastOrderSnapshotRef.current &&
            roleRef.current !== 'partner'
          ) {
            notifyMemberOfOrderChange(
              lastOrderSnapshotRef.current,
              val
            );
          }

          lastOrderSnapshotRef.current = {
            bookingStatus: val.bookingStatus,
            currentStep: val.currentStep,
            chargeIds: Object.keys(val.extraCharges || {}),
            repairPhotoAt: val.repairPhotoAt || null
          };

          syncOrderToBackend(activeOrder.orderId, val);

          setActiveOrder((prev) => ({
            ...prev,
            ...val
          }));
        }
      },
      (error) => {
        console.warn('Order listener stopped:', error.message);
      }
    );

    return () => unsubscribe();
  }, [activeOrder.orderId, authUser?.uid]);


  // =========================================================
  // Update Active Order
  // =========================================================

  const updateActiveOrder = (patch) => {
    // Keep local UI state and the shared Firebase order synchronized.
    setActiveOrder((prev) => ({
      ...prev,
      ...patch
    }));

    if (
      isFirebaseConfigured &&
      db &&
      (patch.orderId || activeOrder.orderId)
    ) {
      const orderId =
        patch.orderId || activeOrder.orderId;

      update(
        ref(
          db,
          `orders/${toDbKey(orderId)}`
        ),
        patch
      ).catch((error) => {
        console.error(
          '❌ Failed to update Firebase order:',
          error
        );
      });
    }
  };

  const activeOrderRef = useRef(activeOrder);
  activeOrderRef.current = activeOrder;

  // Rotate the code shown on this phone: the customer holds the arrival
  // code until work starts, the partner holds the completion code while
  // the job is in progress.
  const otpHolderFields =
    activeOrder.otpMode === 'server'
      ? null
      : role !== 'partner' &&
    activeOrder.bookingStatus === 'ACCEPTED' &&
    Number(activeOrder.currentStep || 0) < 4
      ? ARRIVAL_OTP
      : role === 'partner' &&
        activeOrder.currentStep === 4
        ? COMPLETION_OTP
        : null;

  useEffect(() => {
    if (!otpHolderFields || !activeOrder.orderId) {
      return;
    }

    const rotateIfDue = () => {
      const order = activeOrderRef.current;

      if (
        Date.now() <
        Number(order[otpHolderFields.expiresAt] || 0)
      ) {
        return;
      }

      updateActiveOrder({
        orderId: order.orderId,
        ...freshOtpFields(
          otpHolderFields,
          order[otpHolderFields.code] || null
        )
      });
    };

    rotateIfDue();

    const timer = setInterval(rotateIfDue, 1000);

    return () => clearInterval(timer);
  }, [otpHolderFields, activeOrder.orderId]);

  // =========================================================
  // Live GPS Tracking
  // =========================================================

  const [partnerLocation, setPartnerLocation] =
    useState(null);

  const [isSharingLocation, setIsSharingLocation] =
    useState(false);

  const geoWatchIdRef = useRef(null);

  // The order the partner's GPS is being written under
  const sharingOrderIdRef = useRef(null);


  // Member side: subscribe to partner live location
  useEffect(() => {
    if (
      !isFirebaseConfigured ||
      !db ||
      !authUser?.uid ||
      !activeOrder.orderId
    ) {
      return;
    }

    const locRef = ref(
      db,
      `liveLocations/${toDbKey(activeOrder.orderId)}`
    );

    const unsubscribe = onValue(
      locRef,
      (snapshot) => {
        setPartnerLocation(snapshot.val());
      },
      (error) => {
        console.warn('Live location listener stopped:', error.message);
      }
    );

    return () => unsubscribe();
  }, [activeOrder.orderId, authUser?.uid]);


  // Stop GPS watch on unmount
  useEffect(() => {
    return () => {
      if (geoWatchIdRef.current != null) {
        navigator.geolocation?.clearWatch(
          geoWatchIdRef.current
        );
      }
    };
  }, []);


  const startSharingLocation = () => {
    const orderId = activeOrder.orderId;

    if (!isFirebaseConfigured || !db) {
      showToast(
        'Live GPS needs Firebase setup — add keys to .env.local first.'
      );
      return;
    }

    if (!navigator.geolocation) {
      showToast(
        'Geolocation is not supported on this device/browser.'
      );
      return;
    }

    if (!orderId) {
      showToast('Live GPS is shared with the customer of an active job.');
      return;
    }

    const watchId =
      navigator.geolocation.watchPosition(
        (pos) => {
          const {
            latitude,
            longitude,
            heading,
            speed
          } = pos.coords;

          set(
            ref(
              db,
              `liveLocations/${toDbKey(orderId)}`
            ),
            {
              lat: latitude,
              lng: longitude,
              // A phone standing still reports heading as NaN, which
              // Firebase refuses to store (the whole update would fail)
              heading: Number.isFinite(heading) ? heading : null,
              speed: Number.isFinite(speed) ? speed : null,
              updatedAt: Date.now()
            }
          );
        },

        (err) => {
          const messages = {
            1: 'Location is blocked. Allow location for this site in your browser (and turn on Windows location services), then tap Start again.',
            2: 'Your location is unavailable right now. Check that device location is turned on.',
            3: 'Getting your location timed out. Please tap Start again.'
          };

          showToast(
            messages[err.code] ||
            `Location error: ${err.message}`
          );

          // Stop the watch too, or it keeps running while the UI shows stopped
          navigator.geolocation.clearWatch(watchId);
          geoWatchIdRef.current = null;
          sharingOrderIdRef.current = null;
          setIsSharingLocation(false);
        },

        {
          enableHighAccuracy: true,
          maximumAge: 5000,
          timeout: 15000
        }
      );

    geoWatchIdRef.current = watchId;
    sharingOrderIdRef.current = orderId;

    setIsSharingLocation(true);

    showToast(
      'Sharing your live location with the customer.'
    );
  };


  const stopSharingLocation = ({ quiet = false } = {}) => {
    if (geoWatchIdRef.current != null) {
      navigator.geolocation.clearWatch(
        geoWatchIdRef.current
      );

      geoWatchIdRef.current = null;
    }

    setIsSharingLocation(false);

    // Clear the order the GPS was written under, which may not be the
    // order on screen any more
    const orderId =
      sharingOrderIdRef.current || activeOrder.orderId;

    sharingOrderIdRef.current = null;

    if (
      isFirebaseConfigured &&
      db &&
      orderId
    ) {
      remove(
        ref(
          db,
          `liveLocations/${toDbKey(orderId)}`
        )
      );
    }

    if (!quiet) {
      showToast('Stopped sharing live location.');
    }
  };


  // Where the job is: the location saved with the booking, else (for
  // the member) where they are now. Live ETA/distance is measured to it.
  const destinationCoords =
    activeOrder.customerLat != null && activeOrder.customerLng != null
      ? { lat: activeOrder.customerLat, lng: activeOrder.customerLng }
      : role === 'member' && !activeOrder.bookedFor
      ? userCoords
      : null;

  // Road route from the partner to the job, re-fetched as they move;
  // null until found, then distance/ETA fall back to a straight line
  const liveRoute = useRoute(
    partnerLocation,
    destinationCoords
  );

  const liveDistanceKm = partnerLocation && destinationCoords
    ? liveRoute?.distanceKm ??
      haversineDistanceKm(
        partnerLocation,
        destinationCoords
      )
    : null;


  // From the road distance at city-traffic speed: OSRM's own duration
  // assumes empty roads, far too optimistic for Indian traffic
  const liveEtaMinutes =
    liveDistanceKm != null
      ? estimateEtaMinutes(liveDistanceKm)
      : null;


  // =========================================================
  // Service Partner State
  // =========================================================

  // Saved in Supabase; loaded with the partner overview
  const [isPartnerOnline, setIsPartnerOnline] =
    useState(false);


  // Partner: share live GPS by itself while heading to the job (accepted,
  // not yet arrived), and stop once they arrive or the job ends. A
  // partner who taps Stop on the way isn't restarted for that job.
  const autoSharedOrderRef = useRef(null);

  useEffect(() => {
    if (role !== 'partner' || !isFirebaseConfigured || !db) {
      return;
    }

    const enRoute =
      Boolean(activeOrder.orderId) &&
      activeOrder.bookingStatus === 'ACCEPTED' &&
      activeOrder.currentStep === 3;

    const sharingFor = sharingOrderIdRef.current;

    if (
      sharingFor &&
      (sharingFor !== activeOrder.orderId ||
        activeOrder.currentStep >= 4 ||
        ['DECLINED', 'EXPIRED', 'CANCELLED', 'WITHDRAWN', 'COMPLETED']
          .includes(activeOrder.bookingStatus))
    ) {
      stopSharingLocation({ quiet: true });
    }

    if (enRoute && autoSharedOrderRef.current !== activeOrder.orderId) {
      autoSharedOrderRef.current = activeOrder.orderId;

      if (geoWatchIdRef.current == null) {
        startSharingLocation();
      }
    }
  }, [
    role,
    activeOrder.orderId,
    activeOrder.bookingStatus,
    activeOrder.currentStep
  ]);


  // While online, keep the partner's saved position fresh so customers'
  // nearby map shows where they really are. Sent when they've moved
  // ~100 m (at most every 10 s), or every 2 minutes regardless.
  useEffect(() => {
    if (
      role !== 'partner' ||
      !isPartnerOnline ||
      !partnerProfile?.id ||
      !navigator.geolocation
    ) {
      return;
    }

    let lastSent = null;
    let lastSentAt = 0;

    const send = (coords) => {
      const sinceLast = Date.now() - lastSentAt;
      const movedKm = lastSent
        ? haversineDistanceKm(lastSent, coords)
        : Infinity;

      if (
        !(movedKm >= 0.1 && sinceLast >= 10000) &&
        sinceLast < 120000
      ) {
        return;
      }

      lastSent = coords;
      lastSentAt = Date.now();

      authorizedFetch(`/partners/${partnerProfile.id}/location`, {
        method: 'PATCH',
        body: JSON.stringify({
          latitude: coords.lat,
          longitude: coords.lng
        })
      }).catch((error) => {
        console.warn('Could not update partner location:', error.message);
      });
    };

    const watchId = navigator.geolocation.watchPosition(
      (pos) =>
        send({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      // Blocked or no fix: the position saved on going online stays
      () => {},
      { enableHighAccuracy: true, maximumAge: 30000, timeout: 30000 }
    );

    return () => navigator.geolocation.clearWatch(watchId);
  }, [role, isPartnerOnline, partnerProfile?.id]);


  // While online, check in every minute whether or not the partner has
  // moved (the GPS watcher above only sends on movement, and not at all
  // with location blocked). Customers are only shown partners whose app
  // checked in lately, so closing the app takes them off customers'
  // lists and opening it again puts them back.
  useEffect(() => {
    if (role !== 'partner' || !isPartnerOnline || !partnerProfile?.id) {
      return;
    }

    const HEARTBEAT_MS = 60 * 1000;

    const checkIn = () => {
      authorizedFetch(`/partners/${partnerProfile.id}/heartbeat`, {
        method: 'POST'
      }).catch((error) => {
        console.warn('Could not check in:', error.message);
      });
    };

    // Back from another app or a locked screen: listed again at once
    // rather than at the next minute
    const checkInIfVisible = () => {
      if (document.visibilityState === 'visible') {
        checkIn();
      }
    };

    checkIn();
    const timer = setInterval(checkIn, HEARTBEAT_MS);
    document.addEventListener('visibilitychange', checkInIfVisible);

    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', checkInIfVisible);
    };
  }, [role, isPartnerOnline, partnerProfile?.id]);


  const [partnerStats, setPartnerStats] =
    useState({
      // Loaded from Supabase via GET /partners/{id}/overview
      todayEarnings: 0,
      completedJobs: 0,
      weeklyBalance: 0,
      rating: 0,
      reviews: 0,
      serviceRadiusKm: 5,
      // The days and times the partner works (lib/workingHours);
      // null = no fixed hours
      workingHours: null,
      daysOff: []
    });

  // Accepted / in-progress bookings, soonest first (from Supabase)
  const [partnerUpcomingJobs, setPartnerUpcomingJobs] =
    useState([]);

  // Request IDs already known to be rated, so only new ratings notify
  const knownRatedRequestIdsRef = useRef(null);


  const [hasIncomingJob, setHasIncomingJob] =
  useState(false);

  const [incomingCountdown, setIncomingCountdown] =
    useState(105);


  const [incomingJobDetails, setIncomingJobDetails] =
    useState({
      requestId: null,
      partnerId: null,
      category: '',
      title: '',
      distance: '',
      etaMins: 0,
      area: '',
      payout: 0,
      customerName: '',
      customerAvatar: '',
      customerRating: 0
    });


  // Countdown timer
  useEffect(() => {
    let timer;

    if (
      hasIncomingJob &&
      incomingCountdown > 0
    ) {
      timer = setInterval(() => {
        setIncomingCountdown(
          (prev) => (prev > 0 ? prev - 1 : 0)
        );
      }, 1000);
    }

    return () => clearInterval(timer);
  }, [
    hasIncomingJob,
    incomingCountdown
  ]);

// ==========================================
// PARTNER: REVIEWS & RATING FROM BOOKING REQUESTS
// ==========================================
const syncPartnerReviews = (data) => {
  const ratedRequests = Object.entries(data || {})
    .map(([requestId, request]) => ({
      requestId,
      ...request
    }))
    .filter((request) => Number(request.rating) > 0)
    .sort(
      (a, b) =>
        (b.ratedAt || 0) -
        (a.ratedAt || 0)
    );

  setReviews(
    ratedRequests.map((request) => ({
      id: request.requestId,
      orderId: request.requestId,
      serviceTitle:
        request.serviceTitle || 'Service Request',
      stars: Number(request.rating),
      feedback: request.feedback || '',
      time: request.ratedAt
        ? new Date(request.ratedAt).toLocaleDateString()
        : ''
    }))
  );

  // The rating and review count shown on the dashboard come from
  // Supabase (see refreshPartnerOverview)

  // The first snapshot is the baseline; notify only for new ratings
  if (knownRatedRequestIdsRef.current) {
    ratedRequests
      .filter(
        (request) =>
          !knownRatedRequestIdsRef.current.has(request.requestId)
      )
      .forEach((request) => {
        addNotification('partner', {
          title: 'New Rating Received',
          desc:
            `You were rated ${request.rating}★ for ${request.serviceTitle || 'a service'}${
              request.feedback
                ? `: "${request.feedback}"`
                : '.'
            }`
        });
      });
  }

  knownRatedRequestIdsRef.current = new Set(
    ratedRequests.map((request) => request.requestId)
  );
};

// ==========================================
// PARTNER: TODAY'S OVERVIEW FROM SUPABASE
// ==========================================
const refreshPartnerOverview = async () => {
  if (!partnerProfile?.id) {
    return;
  }

  try {
    const overview = await authorizedFetch(
      `/partners/${partnerProfile.id}/overview` +
      `?tz_offset_minutes=${new Date().getTimezoneOffset()}`
    );

    setPartnerStats((prev) => ({
      ...prev,
      todayEarnings: overview.today_earnings,
      completedJobs: overview.today_completed_jobs,
      weeklyBalance: overview.week_earnings,
      rating: overview.rating,
      reviews: overview.reviews_count,
      serviceRadiusKm: overview.service_radius_km || 5,
      workingHours: overview.working_hours || null,
      daysOff: overview.days_off || []
    }));

    setIsPartnerOnline(Boolean(overview.is_online));

    setPartnerUpcomingJobs(overview.upcoming_jobs || []);
  } catch (error) {
    console.error('Failed to load partner overview:', error);
  }
};

const SERVICE_RADIUS_OPTIONS_KM = [3, 5, 10, 15];

// Moves to the next radius option and saves it to Supabase
const cycleServiceRadius = async () => {
  if (!partnerProfile?.id) {
    return;
  }

  const current = partnerStats.serviceRadiusKm || 5;
  const index = SERVICE_RADIUS_OPTIONS_KM.indexOf(current);
  const next =
    SERVICE_RADIUS_OPTIONS_KM[(index + 1) % SERVICE_RADIUS_OPTIONS_KM.length];

  try {
    await authorizedFetch(
      `/partners/${partnerProfile.id}/service-radius`,
      {
        method: 'PATCH',
        body: JSON.stringify({ service_radius_km: next })
      }
    );

    setPartnerStats((prev) => ({ ...prev, serviceRadiusKm: next }));
    showToast(`Service radius set to ${next} km`);
  } catch (error) {
    console.error('Failed to update service radius:', error);
    showToast('Could not update service radius. Please try again.');
  }
};

// Saves the partner's working days, hours and days off. Throws with
// the backend's message so the editor can show it.
const saveWorkingHours = async (workingHours, daysOff) => {
  if (!partnerProfile?.id) {
    throw new Error('Please sign in again.');
  }

  const saved = await authorizedFetch(
    `/partners/${partnerProfile.id}/working-hours`,
    {
      method: 'PUT',
      body: JSON.stringify({
        working_hours: workingHours,
        days_off: daysOff
      })
    }
  );

  setPartnerStats((prev) => ({
    ...prev,
    workingHours: saved.working_hours || null,
    daysOff: saved.days_off || []
  }));

  return saved;
};

// Reload when the dashboard opens, after each booking sync, and every
// minute (to pick up changes synced from the customer's device)
useEffect(() => {
  if (role !== 'partner' || !partnerProfile?.id) {
    return;
  }

  refreshPartnerOverview();

  const timer = setInterval(refreshPartnerOverview, 60000);

  return () => clearInterval(timer);
}, [role, partnerProfile?.id, backendSyncVersion]);

// ==========================================
// PARTNER: EXPIRE UNANSWERED BOOKING REQUESTS
// ==========================================
const DEFAULT_REQUEST_EXPIRY_SECONDS = 105;

// Seconds left to answer a request, measured from when it was sent
const getRequestSecondsLeft = (request) => {
  const expiresIn =
    request.expiresIn || DEFAULT_REQUEST_EXPIRY_SECONDS;

  if (!request.createdAt) {
    return expiresIn;
  }

  return Math.max(
    0,
    Math.round(
      (request.createdAt + expiresIn * 1000 - Date.now()) / 1000
    )
  );
};

// Close a request that was never accepted so it stops reappearing:
// EXPIRED when the partner didn't respond, WITHDRAWN when the member
// cancelled it. Neither counts against the partner.
const expireBookingRequest = (partnerId, requestId, status = 'EXPIRED') => {
  if (!isFirebaseConfigured || !db || !partnerId || !requestId) {
    return Promise.resolve();
  }

  const closed = {
    status,
    bookingStatus: status,
    [status === 'EXPIRED' ? 'expiredAt' : 'withdrawnAt']: Date.now()
  };

  return Promise.all([
    update(
      ref(db, `bookingRequests/${partnerId}/${requestId}`),
      closed
    ),
    update(
      ref(db, `orders/${toDbKey(requestId)}`),
      closed
    )
  ]).catch((error) => {
    console.error(
      '❌ Failed to close booking request:',
      error
    );
  });
};

// Read the order's live status, so a request is never closed after
// the partner has already accepted it
const isOrderStillPending = async (orderId) => {
  const snapshot = await get(ref(db, `orders/${toDbKey(orderId)}`));
  return (snapshot.val()?.bookingStatus || 'PENDING') === 'PENDING';
};

// MEMBER: expire the request when the partner never answers.
// Otherwise it stays pending forever if the partner's app is closed.
useEffect(() => {
  if (
    role !== 'member' ||
    !isFirebaseConfigured ||
    !db ||
    activeOrder.bookingStatus !== 'PENDING' ||
    !activeOrder.orderId ||
    !activeOrder.partnerId
  ) {
    return;
  }

  // A little grace so the partner's own countdown normally wins
  const graceMs = 10000;
  const waitMs =
    getRequestSecondsLeft({
      createdAt: activeOrder.createdAt || Date.now()
    }) *
      1000 +
    graceMs;

  const { orderId, partnerId } = activeOrder;

  const timer = setTimeout(async () => {
    try {
      if (await isOrderStillPending(orderId)) {
        await expireBookingRequest(partnerId, orderId);
      }
    } catch (error) {
      console.error('❌ Failed to check booking request:', error);
    }
  }, waitMs);

  return () => clearTimeout(timer);
}, [
  role,
  activeOrder.orderId,
  activeOrder.partnerId,
  activeOrder.bookingStatus,
  activeOrder.createdAt
]);

// MEMBER: cancel a request the partner hasn't accepted yet
const cancelBookingRequest = async () => {
  const { orderId, partnerId } = activeOrder;

  if (!orderId || activeOrder.bookingStatus !== 'PENDING') {
    return;
  }

  try {
    if (isFirebaseConfigured && db) {
      if (!(await isOrderStillPending(orderId))) {
        showToast('Your partner has already responded to this request.');
        return;
      }

      await expireBookingRequest(partnerId, orderId, 'WITHDRAWN');
    }

    setActiveOrder((prev) => ({
      ...prev,
      status: 'WITHDRAWN',
      bookingStatus: 'WITHDRAWN'
    }));

    showToast('Booking request cancelled.');
  } catch (error) {
    console.error('❌ Failed to cancel booking request:', error);
    showToast('Could not cancel the request. Please try again.');
  }
};

// When the countdown runs out on screen, expire the request
useEffect(() => {
  if (
    hasIncomingJob &&
    incomingCountdown === 0 &&
    incomingJobDetails.requestId
  ) {
    setHasIncomingJob(false);

    expireBookingRequest(
      incomingJobDetails.partnerId,
      incomingJobDetails.requestId
    );

    showToast('Job request expired.');
  }
}, [hasIncomingJob, incomingCountdown]);

// ==========================================
// PARTNER: LISTEN FOR INCOMING BOOKING REQUESTS
// ==========================================
useEffect(() => {
  // Only while a partner is signed in; logging out stops the listener
  if (
    !isFirebaseConfigured ||
    !db ||
    !authUser?.uid ||
    role !== 'partner' ||
    !partnerProfile?.id
  ) {
    console.log('⏳ Booking listener waiting:', {
      firebaseConfigured: isFirebaseConfigured,
      hasDatabase: !!db,
      userId: partnerProfile?.id
    });
    return;
  }

  let unsubscribe = null;
  let cancelled = false;

  const startBookingListener = async () => {
    try {
      // Resolve the actual Partner ID from the logged-in User ID.
      // Every partner account has one, even before adding a service, so a
      // new partner starts listening right away and gets requests as soon
      // as they add their first service (no page reload needed).
const partnerId = (
  await authorizedFetch(`/partners/${partnerProfile.id}`)
).id;

if (cancelled) return;

console.log("👤 Logged-in User ID:", partnerProfile.id);
console.log("🆔 Resolved Partner ID:", partnerId);

const requestPath = `bookingRequests/${partnerId}`;

console.log(
  "👂 Listening for booking requests:",
  requestPath
);

const requestsRef = ref(db, requestPath);

      knownRatedRequestIdsRef.current = null;

      unsubscribe = onValue(
        requestsRef,
        (snapshot) => {
          const data = snapshot.val();

          console.log('📥 PARTNER BOOKING DATA:', data);

          syncPartnerReviews(data);

          if (!data) {
            setHasIncomingJob(false);
            return;
          }

          const pendingRequests = Object.entries(data)
            .map(([requestId, request]) => ({
              requestId,
              ...request
            }))
            .filter(
              (request) =>
                request.status === 'PENDING'
            );

          // Requests left unanswered past their time limit are expired,
          // otherwise they would reappear on every reload
          pendingRequests
            .filter(
              (request) =>
                getRequestSecondsLeft(request) === 0
            )
            .forEach((request) =>
              expireBookingRequest(
                partnerId,
                request.requestId
              )
            );

          const requests = pendingRequests
            .filter(
              (request) =>
                getRequestSecondsLeft(request) > 0
            )
            .sort(
              (a, b) =>
                (b.createdAt || 0) -
                (a.createdAt || 0)
            );

          console.log('📋 PENDING REQUESTS:', requests);

          if (requests.length === 0) {
            setHasIncomingJob(false);
            return;
          }

          const latestRequest = requests[0];

          setIncomingJobDetails({
            requestId:
              latestRequest.requestId || null,
            partnerId:
              latestRequest.partnerId || partnerId,
            category:
              latestRequest.category || 'Home Services',
            title:
              latestRequest.serviceTitle || 'Service Request',
            distance:
              latestRequest.distance || 'Nearby',
            etaMins:
              latestRequest.etaMins || 7,
            area:
              latestRequest.area || 'Nearby',
            payout:
              Number(latestRequest.payout || 0),
            // The job price the partner's share comes from; requests
            // made before it was sent work it out from the payout
            servicePrice:
              latestRequest.servicePrice != null
                ? Number(latestRequest.servicePrice)
                : null,
            customerName:
              latestRequest.customerName || 'GigEzee Customer',
            customerAvatar:
              latestRequest.customerAvatar || '',
            customerRating:
              latestRequest.customerRating || 5,
            scheduledAt:
              latestRequest.scheduledAt || null,
            customerId:
              latestRequest.customerId || null,
            // Booked by calling GigEzee: no app, pays in cash
            isPhoneBooking:
              latestRequest.source === 'PHONE',
            customerPhone:
              latestRequest.customerPhone || '',
            // Booked for a guest, friend, relative or child
            bookedFor:
              latestRequest.bookedFor || null,
            durationMinutes:
              Number(latestRequest.durationMinutes) || null
          });

          setHasIncomingJob(true);

          setIncomingCountdown(
            getRequestSecondsLeft(latestRequest)
          );

          console.log(
            '🚨 NEW PARTNER REQUEST:',
            latestRequest
          );
        },
        (error) => {
          console.warn(
            'Booking request listener stopped:',
            error.message
          );
        }
      );
    } catch (error) {
      console.error(
        '❌ Failed to start booking listener:',
        error
      );
    }
  };

  startBookingListener();

  return () => {
    cancelled = true;
    if (unsubscribe) {
      unsubscribe();
    }
  };
}, [
  isFirebaseConfigured,
  db,
  authUser?.uid,
  role,
  partnerProfile?.id
]);
  // =========================================================
  // Chat
  // =========================================================

  const [isChatOpen, setIsChatOpen] =
    useState(false);

  const [chatPartner, setChatPartner] =
    useState('GigEzee Customer');


  const [messages, setMessages] =
    useState([]);


  // Firebase chat listener. The messages shown are always the current
  // booking's: switching or ending a booking clears the last one's.
  useEffect(() => {
    setMessages([]);

    if (
      !isFirebaseConfigured ||
      !db ||
      !authUser?.uid ||
      !activeOrder.orderId
    ) {
      return;
    }

    const msgsRef = ref(
      db,
      `chats/${toDbKey(activeOrder.orderId)}/messages`
    );

    const unsubscribe = onValue(
      msgsRef,
      (snapshot) => {
        const val = snapshot.val() || {};

        const list = Object.entries(val)
          .map(([id, msg]) => ({
            id,
            ...msg
          }))
          .sort(
            (a, b) => (a.ts || 0) - (b.ts || 0)
          );

        setMessages(list);
      },
      (error) => {
        console.warn('Chat listener stopped:', error.message);
      }
    );

    return () => unsubscribe();
  }, [activeOrder.orderId, authUser?.uid]);


  // =========================================================
  // Emergency Modal
  // =========================================================

  const [isEmergencyModalOpen, setIsEmergencyModalOpen] =
    useState(false);


  // =========================================================
  // Toast
  // =========================================================

  const [toastMessage, setToastMessage] =
    useState(null);


  const showToast = (msg, duration = 3000) => {
    setToastMessage(msg);

    setTimeout(() => {
      setToastMessage(null);
    }, duration);
  };


  // =========================================================
  // Notifications
  // =========================================================

  // Saved per user in the database (GET/POST /me/notifications), so the
  // list survives a reload and follows the user to another device
  const [notifications, setNotifications] =
    useState([]);

  const timeAgo = (iso) => {
    const minutes = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (!iso || minutes < 1) return 'Just now';
    if (minutes < 60) return `${minutes} min ago`;
    if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
    return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  };

  // Settings saved before they've been loaded would overwrite the
  // user's stored choice with this browser's defaults
  const userSettingsLoadedRef = useRef(false);

  // Notifications and settings stored on the signed-in user
  useEffect(() => {
    userSettingsLoadedRef.current = false;

    if (!authUser?.uid) {
      setNotifications([]);
      return;
    }

    let cancelled = false;
    // Ids already shown, so only notifications that arrive later get a toast
    let seen = null;

    // The server adds some itself (a partner's ID check, a payment), so the
    // list is fetched again every minute and whenever the app comes back
    // to the front, not only at sign-in
    const loadNotifications = (quiet = false) => authorizedFetch('/me/notifications')
      .then((rows) => {
        if (cancelled) return;

        const fresh = rows.map((row) => ({
          id: row.id,
          target: row.target,
          title: row.title,
          desc: row.desc,
          time: timeAgo(row.created_at),
          unread: row.unread,
          screen: row.screen,
          tab: row.tab
        }));

        // Ones this device is still saving keep their place
        setNotifications((previous) => [
          ...previous.filter((n) => String(n.id).startsWith('local-')),
          ...fresh
        ]);

        const arrived = seen
          ? fresh.filter((n) => n.unread && !seen.has(n.id) && n.target === 'partner' && roleRef.current === 'partner')
          : [];

        seen = new Set(fresh.map((n) => n.id));

        // A partner learns at once that their documents were checked
        if (arrived.length) {
          showToast(arrived.length === 1 ? arrived[0].title : `${arrived.length} new notifications`, 5000);
        }
      })
      .catch((error) => {
        if (!quiet) console.warn('Failed to load notifications:', error);
      });

    loadNotifications();

    const refreshIfVisible = () => {
      if (document.visibilityState === 'visible') loadNotifications(true);
    };
    const notificationTimer = setInterval(refreshIfVisible, 60000);
    document.addEventListener('visibilitychange', refreshIfVisible);

    authorizedFetch('/me/settings')
      .then((settings) => {
        if (cancelled) return;
        setLanguage(settings.language || 'en');
        setNotificationsEnabled(settings.notifications_enabled !== false);
        userSettingsLoadedRef.current = true;
      })
      .catch((error) => console.warn('Failed to load settings:', error));

    return () => {
      cancelled = true;
      clearInterval(notificationTimer);
      document.removeEventListener('visibilitychange', refreshIfVisible);
    };
    // userProfile.id appears once the backend has the user's account
  }, [authUser?.uid, userProfile?.id]);

  // Save setting changes to the user's account
  useEffect(() => {
    if (!authUser?.uid || !userSettingsLoadedRef.current) return;

    authorizedFetch('/me/settings', {
      method: 'PUT',
      body: JSON.stringify({
        language,
        notifications_enabled: notificationsEnabled
      })
    }).catch((error) => console.warn('Failed to save settings:', error));
  }, [language, notificationsEnabled]);


  const addNotification = (
    target,
    {
      title,
      desc,
      screen = null,
      tab = null
    }
  ) => {
    const localId = `local-${Date.now()}-${Math.random()}`;

    setNotifications((prev) => [
      {
        id: localId,
        target,
        title,
        desc,
        time: 'Just now',
        unread: true,
        screen,
        tab
      },
      ...prev
    ]);

    if (!authUser?.uid) return;

    authorizedFetch('/me/notifications', {
      method: 'POST',
      body: JSON.stringify({ target, title, desc: desc || null, screen, tab })
    })
      .then((saved) => {
        // Use the stored id so marking it read later matches
        setNotifications((prev) =>
          prev.map((n) => (n.id === localId ? { ...n, id: saved.id } : n))
        );
      })
      .catch((error) => console.warn('Failed to save notification:', error));
  };


  const markNotificationsRead = (target) => {
    setNotifications((prev) =>
      prev.map((n) =>
        n.target === target
          ? { ...n, unread: false }
          : n
      )
    );

    if (!authUser?.uid) return;

    authorizedFetch('/me/notifications/read', {
      method: 'POST',
      body: JSON.stringify({ target })
    }).catch((error) => console.warn('Failed to mark notifications read:', error));
  };


  // =========================================================
  // Reviews
  // =========================================================

  const [reviews, setReviews] = useState([]);


  // =========================================================
  // Navigation
  // =========================================================

  // Member-only screens that a partner should see as a
  // tab of the partner dashboard instead
  const PARTNER_SCREEN_TABS = {
    home: 'home',
    profile: 'profile',
    tracking: 'jobs'
  };

  const navigateTo = (
    screen,
    tab = null
  ) => {
    if (
      role === 'partner' &&
      PARTNER_SCREEN_TABS[screen]
    ) {
      tab = PARTNER_SCREEN_TABS[screen];
      screen = 'partner';
    }

    setCurrentScreen(screen);

    if (tab) {
      setActiveTab(tab);
    }

    window.scrollTo({
      top: 0,
      behavior: 'smooth'
    });
  };


  // =========================================================
  // Role
  // =========================================================

  const onboardedAccounts = () => {
    try {
      return JSON.parse(localStorage.getItem(ONBOARDED_KEY) || '[]');
    } catch {
      return [];
    }
  };


  const hasOnboarded = (uid) => !uid || onboardedAccounts().includes(uid);


  const completeOnboarding = () => {
    const uid = auth?.currentUser?.uid;

    setNeedsOnboarding(false);

    if (!uid) return;

    try {
      const done = onboardedAccounts();

      if (!done.includes(uid)) {
        // Keep the list short; only the recent few matter on one device
        localStorage.setItem(
          ONBOARDED_KEY,
          JSON.stringify([...done, uid].slice(-10))
        );
      }
    } catch {
      // Without storage they see the steps again, which is harmless
    }

    track(EVENTS.onboardingCompleted, { role });
  };


  // Where the device is, as an area name, for the onboarding step and
  // anywhere else that wants it without the picker UI.
  const detectLocation = async () => {
    const place = await detectPlaceName();

    if (!place) return null;

    if (place.coords) {
      setUserCoords(place.coords);
    }

    if (place.label) {
      setLocation(place.label);
    }

    return place.label || null;
  };


  const enterRole = (targetRole) => {
    setRole(targetRole);

    if (targetRole === 'partner') {
      setCurrentScreen('partner');
    } else {
      setCurrentScreen('home');
      setActiveTab('home');
    }
  };


  // Each account belongs to one app (customer or partner). Logging in
  // to the other app logs straight back out and says which app to use.
  const rejectWrongLoginPage = async (backendUser, targetRole) => {
    const accountRole = accountRoleOf(backendUser);

    if (accountRole === targetRole) {
      return false;
    }

    await supabase.auth.signOut().catch(() => {});

    if (auth) {
      await signOut(auth).catch(() => {});
    }

    showToast(
      accountRole === 'partner'
        ? 'This is a Service Partner account. Please log in on the GigEzee Partner app.'
        : 'This is a Community Member account. Please log in on the GigEzee customer app.'
    );

    // Stay on this app's login page (a Google return starts on the landing page)
    navigateTo(LOGIN_LINK_SCREENS[targetRole]);

    return true;
  };


  // =========================================================
  // Backend User Sync
  // =========================================================

  const syncUserWithBackend = async (
  firebaseUser,
  targetRole,
  extraData = {}
) => {
  if (!firebaseUser) {
    return null;
  }

  const idToken = await firebaseUser.getIdToken();

  const response = await fetchWithRetry(
    `${BACKEND_URL}/users/sync`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${idToken}`,
      },
      body: JSON.stringify({
        firebase_uid: firebaseUser.uid,
        name:
          firebaseUser.displayName ||
          extraData.name ||
          'GigEzee User',
        email: firebaseUser.email,
        phone: extraData.phone || null,
        avatar:
          firebaseUser.photoURL ||
          extraData.avatar ||
          null,
        role:
          targetRole === 'partner'
            ? 'PARTNER'
            : 'MEMBER',
      }),
    }
  );

  if (!response.ok) {
    const errorText = await response.text();

    throw new Error(
      `Backend sync failed: ${errorText}`
    );
  }

  const backendUser = await response.json();

  return backendUser;
};


 // =========================================================
// Sign Up
// =========================================================

const signUp = async (
  targetRole,
  {
    name,
    email,
    phone,
    password,
    aadhaarFile,
    panFile,
    voterIdFile,
    policeFile
  }
) => {
  setAuthLoading(true);
  loginInProgressRef.current = true;

  try {
    let cred = null;
    let backendUser = null;

    // -------------------------------------------------------
    // Firebase Sign Up
    // -------------------------------------------------------

    if (
      isFirebaseConfigured &&
      auth
    ) {
      try {
        cred =
          await createUserWithEmailAndPassword(
            auth,
            email,
            password
          );

        // Set Firebase display name
        if (name) {
          await updateProfile(
            cred.user,
            {
              displayName: name
            }
          );
        }

        // Confirms the address is really theirs, so password resets and
        // booking receipts can actually reach them. Not a hard gate:
        // failing to send must not lose them the account they just made.
        try {
          await sendEmailVerification(cred.user);
          setVerificationSent(true);
        } catch (verifyError) {
          console.warn('Could not send the verification email:', verifyError);
        }

        // Sync Firebase user with GigEzee backend
        backendUser =
          await syncUserWithBackend(
            cred.user,
            targetRole,
            {
              name,
              phone
            }
          );

      } catch (err) {

        if (!isAuthSetupError(err)) {
          throw err;
        }
      }
    }

    if (backendUser && await rejectWrongLoginPage(backendUser, targetRole)) {
      return false;
    }

    // -------------------------------------------------------
    // Update local profile
    // -------------------------------------------------------

    // The auth listener's profile lookup runs before the backend user
    // exists, so a new partner's profile has to be filled in here
    if (targetRole === 'partner' && backendUser) {
      setPartnerProfile((prev) => ({ ...prev, ...backendUser }));
    }

    setUserProfile((prev) => ({
      ...prev,

      ...(backendUser || {}),

      name:
        backendUser?.name ||
        name ||
        prev.name,

      email:
        backendUser?.email ||
        email ||
        prev.email,

      phone:
        backendUser?.phone ||
        phone ||
        prev.phone
    }));

    // -------------------------------------------------------
    // Partner ID documents -> GigEzee staff review
    // -------------------------------------------------------

    let idUploadFailed = false;

    if (
      targetRole === 'partner' &&
      (
        aadhaarFile ||
        panFile ||
        voterIdFile
      )
    ) {
      idUploadFailed = !(await uploadPartnerKyc(
        backendUser?.id,
        {
          aadhaarFile,
          panFile,
          voterIdFile
        }
      ));
    }

    // -------------------------------------------------------
    // Police clearance certificate (optional) -> Supabase review
    // -------------------------------------------------------

    let policeUploadFailed = false;

    if (
      targetRole === 'partner' &&
      policeFile &&
      backendUser?.id
    ) {
      try {
        const formData = new FormData();
        formData.append('file', policeFile);

        await authorizedFetch(
          `/partners/${backendUser.id}/police-verification`,
          { method: 'POST', body: formData }
        );
      } catch (error) {
        // The account is still created; the partner can re-upload from Profile
        console.error('Police certificate upload failed:', error);
        policeUploadFailed = true;
      }
    }

    // -------------------------------------------------------
    // Existing GigEzee navigation
    // -------------------------------------------------------

    track(EVENTS.signUpCompleted, { role: targetRole });

    enterRole(targetRole);

    // A brand new account goes through the getting-started steps: a
    // member with no area saved and a partner with no services listed
    // both land on a screen that cannot do anything useful yet.
    setNeedsOnboarding(true);
    setCurrentScreen('onboarding');

    showToast(
      idUploadFailed
        ? 'Account created, but your ID documents didn’t upload — you can upload them from your Profile.'
        : policeUploadFailed
        ? 'Account created, but the police certificate upload failed — you can upload it from your Profile.'
        : `Welcome to GigEzee, ${name || 'there'}!`
    );

    return true;

  } catch (err) {

    console.error(
      'Sign up error:',
      err
    );

    showToast(
      authErrorMessage(err)
    );

    return false;

  } finally {

    loginInProgressRef.current = false;
    setAuthLoading(false);
  }
};


  // =========================================================
  // Partner ID documents (Aadhaar, PAN, Voter ID)
  // Sent to the backend, where GigEzee staff check them in the admin
  // console. Once they approve, customers see the partner's Verified
  // tick. Returns whether every file went up.
  // =========================================================

  const uploadPartnerKyc = async (
    partnerIdentifier,
    {
      aadhaarFile,
      panFile,
      voterIdFile
    }
  ) => {
    if (!partnerIdentifier) {
      return false;
    }

    const docs = {
      aadhaar: aadhaarFile,
      pan: panFile,
      voter_id: voterIdFile
    };

    try {
      let status = null;

      for (const [kind, file] of Object.entries(docs)) {
        if (!file) continue;

        const formData = new FormData();
        formData.append('file', file);

        status = await authorizedFetch(
          `/partners/${partnerIdentifier}/id-documents/${kind}`,
          { method: 'POST', body: formData }
        );
      }

      setPartnerKyc(status);
      return true;
    } catch (err) {
      console.error('ID document upload failed:', err);
      return false;
    }
  };


  // =========================================================
  // Sign In
  // =========================================================

const signIn = async (
  targetRole,
  {
    email,
    password
  }
) => {

  setAuthLoading(true);
  loginInProgressRef.current = true;

  try {

    let firebaseUser = null;

    // -------------------------------------------------------
    // Firebase Sign In
    // -------------------------------------------------------

    if (
      isFirebaseConfigured &&
      auth
    ) {

      try {

        const credential =
          await signInWithEmailAndPassword(
            auth,
            email,
            password
          );

        firebaseUser = credential.user;

      } catch (err) {

        // If Firebase itself is not configured correctly,
        // keep the existing local/demo fallback behavior.
        if (!isAuthSetupError(err)) {
          throw err;
        }
      }
    }


    // -------------------------------------------------------
    // Sync Firebase User with GigEzee Backend
    // -------------------------------------------------------

    if (
      firebaseUser &&
      isFirebaseConfigured
    ) {

      const backendUser =
        await syncUserWithBackend(
          firebaseUser,
          targetRole
        );

      if (backendUser) {

  if (await rejectWrongLoginPage(backendUser, targetRole)) {
    return false;
  }

  if (targetRole === 'partner') {
    setPartnerProfile((prev) => ({ ...prev, ...backendUser }));
  } else {
    setUserProfile((prev) => ({
      ...prev,
      ...backendUser
    }));
  }
}
    }


    // -------------------------------------------------------
    // Existing local profile behavior
    // -------------------------------------------------------

    if (email) {

      setUserProfile((prev) => ({
        ...prev,
        email
      }));
    }


    // -------------------------------------------------------
    // Existing GigEzee navigation
    // -------------------------------------------------------

    enterRole(targetRole);

    showToast(
      'Logged in successfully!'
    );

    return true;

  } catch (err) {

    console.error(
      'Sign in error:',
      err
    );

    showToast(
      authErrorMessage(err)
    );

    return false;

  } finally {

    loginInProgressRef.current = false;
    setAuthLoading(false);
  }
};


  // =========================================================
  // Google Sign-In (Supabase OAuth)
  // =========================================================

  // Step 1: note that a Google sign-in started, then go to Google
  const signInWithGoogle = async () => {
    markGoogleLoginStarted();

    setAuthLoading(true);

    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        // Back to the same app (/ or /partner) the login started in
        redirectTo: window.location.origin + window.location.pathname,
        queryParams: { prompt: 'select_account' }
      }
    });

    if (error) {
      console.error('Google sign-in error:', error);
      setAuthLoading(false);
      showToast('Could not start Google sign-in. Please try again.');
    }
  };

  // Step 2: Google sends the user back here with a Supabase session.
  // The same Google login is used to sign in to Firebase, which the
  // bookings, chat and live GPS data require.
  const completeGoogleSignIn = async (session) => {
    // Google returns to the app the login started in (/ or /partner)
    const targetRole = PORTAL;
    clearGoogleLogin();

    setAuthLoading(true);
    loginInProgressRef.current = true;

    try {
      if (!session.provider_token) {
        throw new Error('Google did not return an access token.');
      }

      if (!isFirebaseConfigured || !auth) {
        throw new Error('Firebase is not configured.');
      }

      const credential = await signInWithCredential(
        auth,
        GoogleAuthProvider.credential(null, session.provider_token)
      );

      const googleUser = session.user?.user_metadata || {};

      const backendUser = await syncUserWithBackend(
        credential.user,
        targetRole,
        {
          name: googleUser.full_name || googleUser.name,
          avatar: googleUser.avatar_url || googleUser.picture
        }
      );

      if (await rejectWrongLoginPage(backendUser, targetRole)) {
        return;
      }

      if (targetRole === 'partner') {
        setPartnerProfile((prev) => ({ ...prev, ...backendUser }));
      } else {
        setUserProfile((prev) => ({ ...prev, ...backendUser }));
      }

      enterRole(targetRole);

      showToast(
        `Welcome to GigEzee, ${backendUser?.name || googleUser.full_name || 'there'}!`
      );
    } catch (err) {
      console.error('Google sign-in could not be completed:', err);

      await supabase.auth.signOut().catch(() => {});

      // Don't leave a half-finished Firebase login behind
      if (auth) {
        await signOut(auth).catch(() => {});
      }

      // Say what actually went wrong instead of a generic failure
      const isServerUnreachable =
        err instanceof TypeError ||
        /failed to fetch|networkerror/i.test(err?.message || '');

      let message = 'Google sign-in failed. Please try again.';

      if (err?.code === 'auth/operation-not-allowed') {
        message = 'Google sign-in is not enabled in Firebase. Enable Google under Firebase Authentication > Sign-in method.';
      } else if (err?.code === 'auth/account-exists-with-different-credential') {
        message = 'This email already has a GigEzee password. Please log in with your email and password.';
      } else if (err?.code === 'auth/invalid-credential') {
        message = 'Google sign-in is not set up correctly. Please log in with your email and password.';
      } else if (isServerUnreachable) {
        message = "Can't reach the GigEzee server. Make sure the backend is running, then try again.";
      } else if (/Backend sync failed/.test(err?.message || '')) {
        message = "Signed in with Google, but your GigEzee account couldn't be loaded. Please try again.";
      }

      showToast(message);

      navigateTo(LOGIN_LINK_SCREENS[targetRole]);
    } finally {
      loginInProgressRef.current = false;
      setAuthLoading(false);
      setGoogleCompleting(false);

      // Remove the OAuth tokens/code from the address bar
      window.history.replaceState(null, '', window.location.pathname);
    }
  };

  useEffect(() => {
    // The user cancelled on Google's page
    if (isOAuthReturn && oauthReturnError) {
      clearGoogleLogin();
      setGoogleCompleting(false);

      window.history.replaceState(null, '', window.location.pathname);

      if (oauthReturnError !== 'access_denied') {
        showToast('Google sign-in failed. Please try again.');
      }

      return undefined;
    }

    // This tab never started a Google sign-in, so any Supabase session in
    // storage belongs to something else and isn't finished here.
    if (!googleLoginPending()) {
      clearGoogleLogin();
      setGoogleCompleting(false);
      return undefined;
    }

    // The return isn't recognised from the address bar: Supabase clears the
    // tokens out of it the moment its client is created, so a reload (or
    // Vite's hot reload) between Google and this effect used to leave the
    // Supabase session in storage with Firebase never signed in -- a partner
    // stranded on the landing page. The per-tab note set in step 1 is the
    // marker instead, so the sign-in still finishes on a later page load.
    const handle = (session) => {
      if (!session || googleCompletionRef.current || !googleLoginPending()) {
        return;
      }

      googleCompletionRef.current = true;
      setGoogleCompleting(true);
      completeGoogleSignIn(session);
    };

    supabase.auth.getSession().then(({ data }) => {
      if (data.session) {
        handle(data.session);
      } else if (!googleCompletionRef.current) {
        // Came back without a session (abandoned sign-in): show the app
        setGoogleCompleting(false);
      }
    });

    const { data } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === 'SIGNED_IN' || event === 'INITIAL_SESSION') {
        handle(session);
      }
    });

    return () => data.subscription.unsubscribe();
  }, []);


  // =========================================================
  // Logout
  // =========================================================

  const logout = async () => {

    // Also end a Google (Supabase) session, if there is one
    await supabase.auth.signOut().catch(() => {});

    if (
      isFirebaseConfigured &&
      auth
    ) {

      try {

        await signOut(auth);

      } catch (err) {

        showToast(
          authErrorMessage(err)
        );
      }
    }


    try {
      loginStorage().removeItem(ACTIVE_ORDER_KEY);
    } catch {
      // Nothing to clear
    }

    // Forget this user's data, so whoever logs in next on this device
    // doesn't see their profile, job, chat or earnings
    setUserProfile(EMPTY_MEMBER_PROFILE);
    setPartnerProfile(EMPTY_PARTNER_PROFILE);
    setActiveOrder(EMPTY_ORDER);
    setMessages([]);
    setIsChatOpen(false);
    setChatPartner('GigEzee Customer');
    setHasIncomingJob(false);
    setPartnerUpcomingJobs([]);
    setReviews([]);

    setRole('welcome');

    navigateTo('welcome');

    showToast(
      'Logged out.'
    );
  };


  // =========================================================
  // Delete Account
  // The Terms promise this and both app stores require it. The server
  // erases the personal details and removes the KYC scans; the Firebase
  // login is deleted here so the email can be used again.
  // =========================================================

  const deleteAccount = async () => {
    const user = auth?.currentUser;

    if (!isFirebaseConfigured || !user) {
      showToast('Please sign in again to delete your account.');
      return false;
    }

    setAuthLoading(true);

    try {

      // The server refuses while a job is in progress or a bill is
      // unpaid, and says which, so that message is worth showing as-is.
      await authorizedFetch('/users/me', { method: 'DELETE' });

      try {
        await deleteUser(user);
      } catch (err) {
        // Firebase wants a recent sign-in before it will delete a login.
        // The data is already gone at this point, so sign them out and
        // tell them plainly rather than failing the whole thing.
        if (err?.code?.includes('requires-recent-login')) {
          showToast(
            'Your data has been removed. Please log in once more to finish closing the account.'
          );
          await logout();
          return true;
        }

        throw err;
      }

      await supabase.auth.signOut().catch(() => {});

      try {
        loginStorage().removeItem(LAST_ROLE_KEY);
        loginStorage().removeItem(ACTIVE_ORDER_KEY);
      } catch {
        // Nothing to clear
      }

      setUserProfile(EMPTY_MEMBER_PROFILE);
      setPartnerProfile(EMPTY_PARTNER_PROFILE);
      setActiveOrder(EMPTY_ORDER);
      setMessages([]);
      setIsChatOpen(false);
      setReviews([]);
      setRole('welcome');

      navigateTo('welcome');

      track(EVENTS.accountDeleted, { role });

      showToast('Your account has been deleted.');

      return true;

    } catch (err) {
      console.error('Account deletion failed:', err);
      showToast(err.message || 'Could not delete your account. Please try again.');
      return false;

    } finally {
      setAuthLoading(false);
    }
  };


  // =========================================================
  // Email Verification
  // =========================================================

  const resendVerificationEmail = async () => {
    const user = auth?.currentUser;

    if (!isFirebaseConfigured || !user) {
      showToast('Please sign in again first.');
      return false;
    }

    if (user.emailVerified) {
      setEmailVerified(true);
      showToast('Your email is already confirmed.');
      return true;
    }

    try {
      await sendEmailVerification(user);
      setVerificationSent(true);
      showToast(`Confirmation link sent to ${user.email}.`);
      return true;
    } catch (err) {
      showToast(authErrorMessage(err));
      return false;
    }
  };


  // Called when they come back from their inbox. Firebase caches the
  // flag on the token, so it has to be refreshed to see the change.
  const refreshEmailVerified = async () => {
    const user = auth?.currentUser;

    if (!user) return false;

    try {
      await user.reload();
      await user.getIdToken(true);

      setEmailVerified(user.emailVerified);

      if (user.emailVerified) {
        showToast('Email confirmed — thanks!');
      } else {
        showToast("That link hasn't been opened yet. Please check your inbox.");
      }

      return user.emailVerified;
    } catch (err) {
      showToast(authErrorMessage(err));
      return false;
    }
  };


  // =========================================================
// Password Reset
// =========================================================

const requestPasswordReset = async (email) => {

  if (!email) {
    showToast(
      'Enter your email address first.'
    );
    return;
  }

  if (
    isFirebaseConfigured &&
    auth
  ) {

    try {

      await sendPasswordResetEmail(
        auth,
        email.trim()
      );

      showToast(
        'Password reset email sent — check your inbox.'
      );

    } catch (err) {

      console.error(
        'Password reset error:',
        err.code,
        err.message
      );

      // Never show a raw Firebase code to the person. "user-not-found"
      // would also tell a stranger which emails have accounts here, so
      // a missing address gets the same answer as a real one.
      if (err?.code?.includes('user-not-found')) {
        showToast(
          'If that email has an account, a reset link is on its way.'
        );
      } else {
        showToast(authErrorMessage(err));
      }
    }

  } else {

    // Firebase isn't configured in this build, so no email can go out.
    // Say so plainly instead of implying one was sent.
    showToast(
      "Password reset isn't available right now. Please contact GigEzee support."
    );
  }
};


  // =========================================================
  // Profile Updates
  // =========================================================

 const updateUserProfile = async (updates) => {
  try {
    if (!authUser) {
      showToast('Please login first');
      return false;
    }

    let userId = userProfile?.id;

// If the profile ID is missing, recover it
// using the Firebase UID.
if (!userId && authUser?.uid) {
  try {
    const backendUser = await authorizedFetchOrNull(
      `/users/firebase/${authUser.uid}`
    );

    if (backendUser) {
      userId = backendUser?.id;

      if (backendUser?.id) {
        setUserProfile((previous) => ({
          ...previous,
          ...backendUser,
        }));
      }
    }
  } catch (syncError) {
    console.error(
      'Profile re-sync failed:',
      syncError
    );
  }
}

if (!userId) {
  showToast(
    'User profile is not synced yet'
  );
  return false;
}

    const updatedUser = await authorizedFetch(
      `/users/${userId}`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          name: updates.name,
          phone: updates.phone,
          avatar: updates.avatar ?? null,
        }),
      }
    );

    setUserProfile((previous) => ({
      ...previous,
      ...updatedUser,
    }));

    showToast(
      'Profile updated successfully!'
    );

    return true;

  } catch (error) {
    console.error(
      'Profile update error:',
      error
    );

    showToast(
      error.message || 'Unable to update profile'
    );

    return false;
  }
};

const updatePartnerProfile = async (
  updates
) => {
  try {
    if (!authUser) {
      showToast('Please login first');
      return false;
    }

    const userId = partnerProfile?.id;

    if (!userId) {
      showToast(
        'Partner profile is not synced yet'
      );
      return false;
    }

    const updatedUser = await authorizedFetch(
      `/users/${userId}`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          name: updates.name,
          phone: updates.phone,
          avatar: updates.avatar ?? null,
        }),
      }
    );

    setPartnerProfile((previous) => ({
      ...previous,
      ...updatedUser,
    }));

    showToast(
      'Profile updated successfully!'
    );

    return true;

  } catch (error) {
    console.error(
      'Partner profile update error:',
      error
    );

    showToast(
      error.message || 'Unable to update partner profile'
    );

    return false;
  }
};


  // =========================================================
  // Change Password
  // =========================================================

  // Actually changes the password with Firebase. This used to only check
  // the length and then say "Password updated successfully!" without
  // changing anything, so people believed their password had been
  // changed when their old one still worked.
  const changePassword = async (
    currentPassword,
    newPassword
  ) => {

    if (
      !currentPassword ||
      !newPassword
    ) {

      showToast(
        'Please fill in all password fields.'
      );

      return false;
    }


    if (newPassword.length < 8) {

      showToast(
        'New password must be at least 8 characters.'
      );

      return false;
    }


    if (newPassword === currentPassword) {

      showToast(
        'Please choose a password different from your current one.'
      );

      return false;
    }


    const user = auth?.currentUser;

    if (!isFirebaseConfigured || !user) {

      showToast(
        'Please sign in again to change your password.'
      );

      return false;
    }


    // Google accounts have no GigEzee password to change
    const hasPassword = user.providerData.some(
      (provider) => provider.providerId === 'password'
    );

    if (!hasPassword) {

      showToast(
        'You sign in with Google, so there is no password to change.'
      );

      return false;
    }


    setAuthLoading(true);

    try {

      // Firebase requires a recent sign-in before a password change;
      // this also proves the person knows the current one.
      await reauthenticateWithCredential(
        user,
        EmailAuthProvider.credential(user.email, currentPassword)
      );

      await updatePassword(user, newPassword);

      showToast(
        'Password changed. Use your new password next time you log in.'
      );

      return true;

    } catch (err) {

      if (
        err?.code?.includes('wrong-password') ||
        err?.code?.includes('invalid-credential')
      ) {

        showToast(
          'That current password is not right.'
        );

      } else {

        showToast(
          authErrorMessage(err)
        );
      }

      return false;

    } finally {
      setAuthLoading(false);
    }
  };


  // =========================================================
  // Booking Helpers
  // =========================================================

  const handleBookHelper = (
    helperData = null
  ) => {

    if (helperData) {
      setSelectedHelper(
        helperData
      );
    }

    navigateTo('booking');
  };


  const handleProceedToPayment =
    () => navigateTo('payment');



// =========================================================
// Confirm Booking
// =========================================================

const handleConfirmBooking = async () => {
  // A suspended account can't book (the server refuses its changes too)
  if (userProfile?.account_status === 'SUSPENDED') {
    showToast(
      `Your account is suspended${userProfile.suspension_reason ? `: ${userProfile.suspension_reason}` : ''}. Contact GigEzee support.`
    );
    return;
  }

  // Care services are booked by the hour and priced for those hours
  const bookedHours = isCareService(selectedService) ? careHours : null;
  const servicePrice = priceForHours(selectedService, bookedHours);
  const durationMinutes = bookedHours ? bookedHours * 60 : null;

  // Everything before tax, then GST on top (none until GigEzee has a
  // GSTIN). The booking keeps this rate even if the setting changes.
  const bill = gstLines(servicePrice + Number(trustFee || 0), gstPercent);
  const finalTotal = bill.total;

  const gstFields = {
    gstPercent,
    cgst: bill.cgst,
    sgst: bill.sgst,
    gstin: gstPercent ? gstin : ''
  };

  const bookForError = bookForProblem(bookFor);

  if (bookForError) {
    showToast(bookForError);
    return;
  }

  // Set when booking for a guest, friend, relative or child
  const bookedFor = toBookedFor(bookFor);

  // Nobody is left alone with a child unless their police check passed
  if (
    (selectedHelper?.requiresPoliceVerification ||
      bookedFor?.relation === 'CHILD') &&
    !selectedHelper?.policeVerified
  ) {
    showToast(
      'For child care, please choose a police-verified helper.'
    );
    return;
  }

  // Where the helper goes: the address given for the other person, else
  // the place picked in the header
  const visitArea = bookedFor
    ? bookFor.address.trim()
    : location || 'Nearby';

  const targetPartnerId =
    selectedHelper?.partnerId ||
    selectedHelper?.partner_id;

  if (!targetPartnerId) {
    showToast(
      'Please select a valid service partner first.'
    );
    return;
  }

  if (!selectedService || !selectedHelper) {
    showToast(
      'Please select a service and partner first.'
    );
    return;
  }

  // The helper list can be minutes old; don't book a partner who has
  // since gone offline. A failed check doesn't block the booking.
  try {
    const partner = await authorizedFetchOrNull(
      `/partners/${targetPartnerId}`
    );

    if (partner && !partner.is_online) {
      showToast(
        `${selectedHelper.name || 'This partner'} just went offline. Please choose another helper.`
      );
      return;
    }
  } catch (error) {
    console.error('Failed to check partner status:', error);
  }

  // Generate a request ID and write the request to Firebase.
  // The initial status must remain PENDING until the partner accepts.
  let createdRequestId = null;
  let safetyPin = null;

  // The number for the tracking card's call button. It isn't in the
  // home-screen listing any more - handing every partner's phone to
  // everyone who opens the app is what that used to mean - so it's
  // asked for here, for this one partner, now that they're being
  // booked. A failure only costs the call button.
  let helperPhone = '';

  try {
    helperPhone =
      (await authorizedFetch(`/partners/${targetPartnerId}/contact`))
        ?.phone || '';
  } catch (error) {
    console.warn('Could not load partner contact:', error.message);
  }

  // The partner's real details, shown on the customer's tracking card
  const helperDetails = {
    helperAvatar:
      selectedHelper?.avatar && selectedHelper.avatar !== '/logo.svg'
        ? selectedHelper.avatar
        : '',
    helperRating: Number(selectedHelper?.rating || 0),
    helperPhone,
    helperVehicle: selectedHelper?.vehicle || '',
    helperVehicleNumber: selectedHelper?.vehicleNumber || '',
    // Staff approved all their ID documents (the Verified Partner tag);
    // the police check is a separate badge
    helperVerified: Boolean(selectedHelper?.isVerified),
    helperPoliceVerified: Boolean(selectedHelper?.policeVerified)
  };

  if (isFirebaseConfigured && db) {
    try {
      const requestRef = push(
        ref(
          db,
          `bookingRequests/${targetPartnerId}`
        )
      );

      const bookingRequest = {
  status: 'PENDING',
  bookingStatus: 'PENDING',
  paymentStatus: 'PENDING',

        orderId:
          requestRef.key,

        partnerId:
          targetPartnerId,

        customerId:
          userProfile?.id ||
          authUser?.uid ||
          null,

        customerFirebaseUid:
          authUser?.uid ||
          null,

        customerName:
          userProfile?.name ||
          authUser?.displayName ||
          'GigEzee Customer',

        customerEmail:
          userProfile?.email ||
          authUser?.email ||
          '',

        customerPhone:
          userProfile?.phone ||
          '',

        customerAvatar:
          userProfile?.avatar ||
          authUser?.photoURL ||
          '',

        customerRating: 5,

        bookedFor,
        durationMinutes,

        serviceId:
          selectedService?.id || null,

        serviceTitle:
          selectedService.title,

        category:
          selectedService.tag ||
          'Home Services',

        payout:
          finalTotal,

        // What the partner's share is worked out from
        servicePrice,

        distance:
          selectedHelper?.distance ||
          'Nearby',

        etaMins: 7,

        area:
          visitArea,

        // Lets the partner see the visit time and spot clashes
        scheduledAt: getScheduledTimestamp(
          selectedDate,
          selectedTime
        ),

        scheduledLabel: [selectedDate, selectedTime]
          .filter(Boolean)
          .join(', '),

        createdAt:
          Date.now(),

        expiresIn: 105
      };

      await set(requestRef, bookingRequest);

      createdRequestId = requestRef.key;

      // One canonical order is shared by the customer and partner.
      // Older flow: the code rotates on the customer's phone once the
      // partner accepts. Server flow: no code is ever written to the order;
      // the backend issues and checks them (backend/app/otp.py).
      const useServerCodes = serverOtp;
      safetyPin = useServerCodes ? null : generateOtp();

      await set(
        ref(
          db,
          `orders/${toDbKey(createdRequestId)}`
        ),
        {
          orderId: createdRequestId,
          requestId: createdRequestId,
          partnerId: targetPartnerId,
          customerId:
            userProfile?.id ||
            authUser?.uid ||
            null,
          // The database rules let only this sign-in and the partner read
          // or change the order (firebase/database.rules.json)
          customerUid: authUser?.uid || null,
          customerName:
            userProfile?.name ||
            authUser?.displayName ||
            'GigEzee Customer',
          customerAvatar:
            userProfile?.avatar ||
            authUser?.photoURL ||
            '',
          // The partner calls the member to get the arrival code when
          // the person at home doesn't have the app (e.g. a child)
          customerPhone: userProfile?.phone || '',
          bookedFor,
          durationMinutes,
          helperName: selectedHelper.name,
          ...helperDetails,
          serviceTitle: selectedService.title,
          serviceId: selectedService?.id || null,
          category:
            selectedService?.tag ||
            'Home Services',
          totalAmount: finalTotal,
          // The bill as booked, before GST; approved extra parts are
          // added to it and GST goes on top of the lot
          baseAmount: bill.taxable,
          servicePrice,
          trustFee: Number(trustFee || 0),
          ...gstFields,
          totalPaid: 0,
          paymentStatus: 'PENDING',
          bookingStatus: 'PENDING',
          status: 'PENDING',
          serviceStatus: 'pending',
          currentStep: 1,
          ...(useServerCodes ? { otpMode: 'server' } : { safetyPin }),
          completionOtp: null,
          etaMinutes: 12,
          area: visitArea,
          scheduledAt: getScheduledTimestamp(
            selectedDate,
            selectedTime
          ),
          scheduledLabel: [selectedDate, selectedTime]
            .filter(Boolean)
            .join(', '),
          createdAt: Date.now()
        }
      );

      // Hand the photo and the causes to check over to the partner who
      // takes this job. A failure here never undoes the booking - the
      // member still gets their helper, just without the AI's notes.
      if (diagnosis?.id) {
        try {
          await attachDiagnosisToOrder(diagnosis.id, createdRequestId);
        } catch (error) {
          console.error('Could not attach the diagnosis:', error);
        }

        setDiagnosis(null);
      }

      // Save where the customer is so the partner can navigate there:
      // the place picked in the header, else the device GPS (in the
      // background; the booking never waits on it). When booking for
      // someone else, the job is at the address typed for them: look it
      // up on the map, and if that fails save nothing so the partner
      // navigates by the address text instead of to the member.
      if (bookedFor) {
        const orderIdForLocation = createdRequestId;

        geocodeAddress(visitArea, userCoords).then((coords) => {
          if (!coords) return;

          return update(
            ref(db, `orders/${toDbKey(orderIdForLocation)}`),
            { customerLat: coords.lat, customerLng: coords.lng }
          );
        }).catch((error) => {
          console.error('❌ Failed to save visit location:', error);
        });
      } else if (userCoords) {
        update(
          ref(db, `orders/${toDbKey(createdRequestId)}`),
          { customerLat: userCoords.lat, customerLng: userCoords.lng }
        ).catch((error) => {
          console.error('❌ Failed to save customer location:', error);
        });
      } else if (navigator.geolocation) {
        const orderIdForLocation = createdRequestId;

        navigator.geolocation.getCurrentPosition(
          (pos) => {
            update(
              ref(
                db,
                `orders/${toDbKey(orderIdForLocation)}`
              ),
              {
                customerLat: pos.coords.latitude,
                customerLng: pos.coords.longitude
              }
            ).catch((error) => {
              console.error(
                '❌ Failed to save customer location:',
                error
              );
            });
          },
          (error) => {
            // The partner falls back to navigating by area name
            console.warn(
              'Customer location unavailable:',
              error?.message
            );
          },
          {
            enableHighAccuracy: true,
            timeout: 15000,
            maximumAge: 60000
          }
        );
      }

      console.log(
        '✅ BOOKING REQUEST SAVED AS PENDING:',
        {
          requestId: createdRequestId,
          partnerId: targetPartnerId,
          status: bookingRequest.status
        }
      );
    } catch (error) {
      console.error(
        '❌ FAILED TO SEND BOOKING REQUEST:',
        error
      );

      console.error(
        'Firebase error code:',
        error?.code
      );

      console.error(
        'Firebase error message:',
        error?.message
      );

      showToast(
        `Booking failed: ${
          error?.message || 'Unknown Firebase error'
        }`
      );

      return;
    }
  } else {
    console.error(
      '❌ Firebase is not configured; booking was not saved remotely.'
    );

    showToast(
      'Unable to send booking request. Please check your connection and try again.'
    );

    return;
  }

  // A new booking starts from a blank order, so nothing from the
  // previous one (extra parts, rating, codes) carries over on screen
  setActiveOrder(EMPTY_ORDER);

  // IMPORTANT:
  // The request remains pending until the partner accepts it.
  updateActiveOrder({
    orderId:
      createdRequestId ||
      activeOrder?.orderId,

    requestId:
      createdRequestId,

    partnerId:
      targetPartnerId,

    helperName:
      selectedHelper.name,

    ...helperDetails,

    serviceTitle:
      selectedService.title,

    status: 'PENDING',
    bookingStatus: 'PENDING',
    serviceStatus: 'pending',
    currentStep: 1,

    safetyPin,
    completionOtp: null,

    paymentStatus: 'PENDING',
    totalPaid: 0,
    totalAmount: finalTotal,
    baseAmount: bill.taxable,
    servicePrice,
    trustFee: Number(trustFee || 0),
    ...gstFields,

    bookedFor,
    durationMinutes,

    etaMinutes: 12,

    rating: null,
    feedback: ''
  });

  // The next booking starts as one for the member themselves
  setBookFor(EMPTY_BOOK_FOR);
  setCareHours(null);

  // Member notification: request sent, awaiting partner response.
  addNotification(
    'member',
    {
      title: 'Request Sent',

      desc: bookedFor
        ? `Your request for ${bookedFor.name} (${relationLabel(bookedFor.relation)}) has been sent to ${selectedHelper.name}. Waiting for the partner to accept.`
        : `Your booking request has been sent to ${selectedHelper.name}. Waiting for the partner to accept.`,

      screen: 'tracking',

      tab: 'requests'
    }
  );

  // Keep the partner notification, but do not mark their
  // incoming-job state as accepted or active here.
  addNotification(
    'partner',
    {
      title: 'New Request Nearby!',

      desc:
        `${selectedService.title} • Accept or reject within 01:45`
    }
  );

  showToast(
    `Booking request sent to ${selectedHelper.name}! Waiting for acceptance...`
  );

  // Navigate to tracking after the request has been saved.
  setTimeout(() => {
    navigateTo(
      'tracking',
      'requests'
    );
  }, 1200);

  return true;
};

// =========================================================
// Order Status — Controlled Progression
// =========================================================

const advanceOrderStatus = () => {
  // Do not advance until the partner accepts the request
  if (activeOrder.bookingStatus !== 'ACCEPTED') {
    showToast(
      'Waiting for the partner to accept your booking request.'
    );
    return;
  }

  // Prevent restarting an already completed order
  if (activeOrder.currentStep >= 5) {
    showToast('Service has already been completed.');
    return;
  }

  // OTP verification controls service start and completion.
  // This function only handles the existing pre-service steps.
  if (activeOrder.currentStep >= 3) {
    showToast(
      'Use the arrival and completion OTP verification to update service progress.'
    );
    return;
  }

  const nextStep = activeOrder.currentStep + 1;

  const stepNames = [
    'Booking Confirmed',
    'Helper Assigned',
    'Helper En Route'
  ];

  const nextStatus = {
    currentStep: nextStep,
    etaMinutes: nextStep === 3 ? 12 : 20
  };

  updateActiveOrder(nextStatus);

  showToast(
    `Order Status Updated: ${stepNames[nextStep - 1]}`
  );
};


// =========================================================
// Verify Arrival OTP
// =========================================================

// The partner may have accepted several bookings, and the job on screen
// is only the last one accepted. Look through every accepted, unstarted
// order for this partner (freshly read, since the code rotates) and
// return the one whose current or just-replaced code matches.
const findAcceptedOrderByPin = async (code) => {
  const partnerId =
    activeOrder.partnerId || partnerProfile?.id;

  if (!isFirebaseConfigured || !db || !partnerId) {
    return null;
  }

  const requestsSnap = await get(
    ref(db, `bookingRequests/${partnerId}`)
  );

  const acceptedIds = Object.entries(requestsSnap.val() || {})
    .filter(([, request]) => request?.status === 'ACCEPTED')
    .map(([requestId]) => requestId);

  // Check the job on screen first
  const candidateIds = [
    ...new Set(
      [activeOrder.orderId, ...acceptedIds].filter(Boolean)
    )
  ];

  for (const requestId of candidateIds) {
    const orderSnap = await get(
      ref(db, `orders/${toDbKey(requestId)}`)
    );
    const order = orderSnap.val();

    if (
      order &&
      order.bookingStatus === 'ACCEPTED' &&
      Number(order.currentStep || 0) < 4 &&
      otpMatches(order, ARRIVAL_OTP, code)
    ) {
      return { ...order, orderId: order.orderId || requestId };
    }
  }

  return null;
};

const verifyArrivalOtp = async (rawCode) => {
  const code = String(rawCode).trim();

  let matchedOrder = null;

  try {
    matchedOrder = await findAcceptedOrderByPin(code);
  } catch (error) {
    console.warn('Arrival code lookup failed:', error);
  }

  if (!matchedOrder) {
    showToast(
      activeOrder.bookingStatus === 'ACCEPTED'
        ? 'Incorrect or expired arrival code — ask the customer for the code on their screen now.'
        : 'Waiting for the partner to accept your booking request.'
    );
    return false;
  }

  const targetOrderId = matchedOrder.orderId;

  if (targetOrderId !== activeOrder.orderId) {
    // Switch the partner to the job the customer is actually on. Start
    // clean so the last job's extra costs and photos don't carry over.
    setActiveOrder({
      ...EMPTY_ORDER,
      ...matchedOrder
    });

    setChatPartner({
      name: matchedOrder.customerName || 'GigEzee Customer',
      avatar: matchedOrder.customerAvatar || '',
      customerId: matchedOrder.customerId
    });
  }

  // Mark service as started, not completed or paid.
  // The completion code starts here and rotates on the partner's phone.
  updateActiveOrder({
    orderId: targetOrderId,
    currentStep: 4,
    ...freshOtpFields(COMPLETION_OTP),
    serviceStatus: 'in_progress',
    etaMinutes: 0,
    rating: null,
    feedback: ''
  });

  // The customer is notified by their own Firebase order listener

  showToast(
    'Arrival code verified — work has started!'
  );

  return true;
};

// =========================================================
// Verify Completion OTP
// =========================================================

// =========================================================
// Extra Parts Cost (added by partner during the work)
// =========================================================

// Partner: request an extra cost for a component/part found during the job,
// optionally with a photo of the part. It is only added to the bill once
// the member approves it.
const requestExtraCharge = async (item, amount, photoFile = null) => {
  const name = String(item || '').trim();
  const value = Math.round(Number(amount));

  if (!name || !Number.isFinite(value) || value <= 0) {
    showToast('Enter the part name and a valid amount.');
    return false;
  }

  if (activeOrder.currentStep !== 4) {
    showToast('Extra costs can only be added while the work is in progress.');
    return false;
  }

  if (!isFirebaseConfigured || !db || !activeOrder.orderId) {
    showToast('Unable to send the extra cost. Please check your connection.');
    return false;
  }

  const orderKey = toDbKey(activeOrder.orderId);

  try {
    const photoUrl = photoFile
      ? await uploadRepairPhoto(photoFile, orderKey, 'part')
      : null;

    await push(ref(db, `orders/${orderKey}/extraCharges`), {
      item: name,
      amount: value,
      status: 'PENDING',
      photoUrl,
      createdAt: Date.now()
    });
  } catch (error) {
    console.error('❌ Failed to add extra cost:', error);
    showToast(error?.message || 'Unable to send the extra cost. Please try again.');
    return false;
  }

  showToast(`Sent ₹${value} for ${name} to the customer for approval.`);
  return true;
};

const sumApprovedExtras = (charges) =>
  Object.values(charges || {})
    .filter((charge) => charge?.status === 'APPROVED')
    .reduce((sum, charge) => sum + Number(charge.amount || 0), 0);

// Member: approve or decline an extra cost. Approving adds it to the bill.
// Runs as a transaction on the order so the total is always the booked
// amount plus every approved part, even if two answers cross.
const respondToExtraCharge = async (chargeId, approve) => {
  const charge = activeOrder.extraCharges?.[chargeId];

  if (!charge || charge.status !== 'PENDING') {
    return;
  }

  if (!isFirebaseConfigured || !db || !activeOrder.orderId) {
    showToast('Unable to update the extra cost. Please try again.');
    return;
  }

  try {
    const result = await runTransaction(
      ref(db, `orders/${toDbKey(activeOrder.orderId)}`),
      (order) => {
        // Not cached yet: Firebase retries with the server's copy
        if (!order) return order;

        const current = order.extraCharges?.[chargeId];

        // Already answered elsewhere, or the bill is already paid
        if (
          !current ||
          current.status !== 'PENDING' ||
          order.paymentStatus === 'PAID'
        ) {
          return undefined;
        }

        // Orders made before baseAmount existed: work it out from the
        // total before this answer changes anything
        const baseAmount =
          order.baseAmount != null
            ? Number(order.baseAmount)
            : Number(order.totalAmount || 0) -
              sumApprovedExtras(order.extraCharges);

        current.status = approve ? 'APPROVED' : 'DECLINED';
        current.respondedAt = Date.now();

        // GST at the booking's own rate goes on top of the new subtotal
        const bill = gstLines(
          baseAmount + sumApprovedExtras(order.extraCharges),
          order.gstPercent
        );

        order.baseAmount = baseAmount;
        order.cgst = bill.cgst;
        order.sgst = bill.sgst;
        order.totalAmount = bill.total;

        return order;
      }
    );

    if (!result.committed) {
      return;
    }
  } catch (error) {
    console.error('❌ Failed to respond to extra cost:', error);
    showToast('Unable to update the extra cost. Please try again.');
    return;
  }

  showToast(
    approve
      ? `Approved ₹${charge.amount} for ${charge.item}.`
      : `Declined ${charge.item}.`
  );
};

// Partner: upload a photo of the finished repair. The customer sees it
// with the final bill before the job can be completed and paid for.
const submitRepairPhoto = async (photoFile) => {
  if (activeOrder.currentStep !== 4) {
    showToast('The repair photo can only be added while the work is in progress.');
    return false;
  }

  if (!isFirebaseConfigured || !db || !activeOrder.orderId) {
    showToast('Unable to upload the photo. Please check your connection.');
    return false;
  }

  try {
    const repairPhotoUrl = await uploadRepairPhoto(
      photoFile,
      toDbKey(activeOrder.orderId),
      'repair'
    );

    await update(ref(db, `orders/${toDbKey(activeOrder.orderId)}`), {
      repairPhotoUrl,
      repairPhotoAt: Date.now()
    });
  } catch (error) {
    console.error('❌ Failed to upload repair photo:', error);
    showToast(error?.message || 'Unable to upload the photo. Please try again.');
    return false;
  }

  // A phone-booking customer has no app, so the partner shows them the
  // photo in person; it is kept on the order as proof of the work.
  showToast(
    activeOrder.source === 'PHONE'
      ? 'Repair photo saved.'
      : 'Repair photo sent to the customer.'
  );
  return true;
};

const verifyCompletionOtp = async (rawCode) => {
  const code = String(rawCode).trim();

  // The code rotates on the partner's phone, so check the live value
  let order = activeOrder;

  if (isFirebaseConfigured && db && activeOrder.orderId) {
    try {
      const snap = await get(
        ref(db, `orders/${toDbKey(activeOrder.orderId)}`)
      );
      order = snap.val() || activeOrder;
    } catch (error) {
      console.warn('Completion code lookup failed:', error);
    }
  }

  if (
    order.currentStep !== 4 ||
    !order.completionOtp
  ) {
    showToast(
      'The service must be in progress before completion can be verified.'
    );
    return false;
  }

  // The customer must have seen the finished repair and settled every
  // extra cost before the bill is final
  if (
    Object.values(order.extraCharges || {}).some(
      (charge) => charge?.status === 'PENDING'
    )
  ) {
    showToast('Approve or decline the extra parts cost before completing the job.');
    return false;
  }

  if (!order.repairPhotoUrl) {
    showToast(
      `Waiting for ${order.helperName || 'your partner'} to upload a photo of the repair.`
    );
    return false;
  }

  if (!otpMatches(order, COMPLETION_OTP, code)) {
    showToast(
      'Incorrect or expired completion code — ask your service partner for the code on their screen now.'
    );
    return false;
  }

  // Service is completed, but PAYMENT is still pending.
  updateActiveOrder({
    currentStep: 5,
    bookingStatus: 'COMPLETED',
    serviceStatus: 'completed',
    paymentStatus: 'PENDING',
    totalPaid: 0,
    completedAt: new Date().toISOString()
  });

  addNotification('member', {
    title: 'Service Completed — Payment Required',
    desc:
      `${activeOrder.helperName} has completed ${activeOrder.serviceTitle}. Please proceed to payment.`,
    screen: 'tracking',
    tab: 'requests'
  });

  showToast(
    'Completion code verified! Please complete the payment.'
  );

  return true;
};

// Partner: a phone customer paid in cash. The backend checks the live
// order (job started, repair photo in, extra costs answered) and marks
// it paid; this phone's order listener then shows the job as done.
const confirmCashPayment = async () => {
  if (!activeOrder.orderId) return false;

  try {
    await authorizedFetch('/payments/cash', {
      method: 'POST',
      body: JSON.stringify({
        firebase_order_id: String(activeOrder.orderId)
      })
    });
  } catch (error) {
    showToast(error.message || 'Unable to record the cash payment. Please try again.');
    return false;
  }

  addNotification('partner', {
    title: 'Cash Payment Recorded',
    desc: `₹${activeOrder.totalAmount} cash for ${activeOrder.serviceTitle}. GigEzee's share is settled from your earnings.`,
    screen: 'partner',
    tab: 'jobs'
  });

  showToast('Cash payment recorded. Job complete!');
  return true;
};

const markPaymentCompleted = (paymentResponse = {}) => {
  updateActiveOrder({
    paymentStatus: 'PAID',
    totalPaid: Number(activeOrder.totalAmount || 0),
    paymentId:
      paymentResponse?.razorpay_payment_id || null,
    bookingStatus: 'COMPLETED',
    serviceStatus: 'completed',
    currentStep: 5,
    paidAt: new Date().toISOString()
  });

  addNotification('partner', {
    title: 'Payment Received',
    desc:
      `${activeOrder.customerName || 'Customer'} has completed payment for ${activeOrder.serviceTitle}.`,
    screen: 'partner',
    tab: 'jobs'
  });

  addNotification('member', {
    title: 'Payment Successful',
    desc:
      `Payment received successfully for ${activeOrder.serviceTitle}.`,
    screen: 'tracking',
    tab: 'requests'
  });

  showToast('Payment successful!');

  return true;
};

  // =========================================================
  // Rating
  // =========================================================

  const submitRating = (
    stars,
    feedback = ''
  ) => {

    updateActiveOrder({
      rating: stars,
      feedback
    });


    // Save the rating on the partner's booking request. The partner's
    // device listens there and builds its reviews and rating from it.
    const requestId =
      activeOrder.requestId ||
      activeOrder.orderId;

    if (
      isFirebaseConfigured &&
      db &&
      activeOrder.partnerId &&
      requestId
    ) {
      update(
        ref(
          db,
          `bookingRequests/${activeOrder.partnerId}/${requestId}`
        ),
        {
          rating: stars,
          feedback,
          ratedAt: Date.now()
        }
      ).catch((error) => {
        console.error(
          '❌ Failed to save rating:',
          error
        );
      });
    }


    showToast(
      'Thanks for your feedback! Rating submitted.'
    );
  };


  // =========================================================
  // Finish Booking
  // The member's "Finish booking" button, once the job is paid for.
  // Saves the booking's final state (rating included) to their
  // history, then starts over: nothing from this booking is left on
  // screen and the next one begins from scratch.
  // =========================================================

  const closeFinishedBooking = async () => {
    const order = activeOrderRef.current;

    if (!order.orderId) {
      return false;
    }

    // An unpaid bill can't be put away: the server would only hand it
    // back on the next login (GET /me/open-booking)
    if (order.paymentStatus !== 'PAID') {
      showToast('Please complete the payment to finish this booking.');
      return false;
    }

    // The bill itself was saved when the payment went through; this
    // catches a rating given a moment ago. Capped, so a slow connection
    // never keeps the member waiting here.
    await Promise.race([
      syncOrderToBackend(order.orderId, order),
      new Promise((resolve) => setTimeout(resolve, 5000))
    ]);

    finishActiveOrder();

    // Back to the beginning: no helper, service, slot or "booking for"
    // details carried over from this booking
    setSelectedHelper(EMPTY_HELPER);
    setSelectedService(EMPTY_SERVICE);
    setSelectedDate(todayLabel());
    setSelectedTime('');
    setBookFor(EMPTY_BOOK_FOR);
    setCareHours(null);
    setDiagnosis(null);

    navigateTo('home', 'home');

    showToast('Booking finished. Its bill is saved in Profile → Billing History.');

    return true;
  };


  // =========================================================
  // Partner Duty
  // =========================================================

  // The device's position, or null if location is blocked or slow
  const getCurrentCoords = () => {
    const locate = (options) =>
      new Promise((resolve) => {
        navigator.geolocation.getCurrentPosition(
          (pos) =>
            resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
          () => resolve(null),
          options
        );
      });

    if (!navigator.geolocation) {
      return Promise.resolve(null);
    }

    // GPS first; laptops and phones indoors often never get a GPS fix,
    // so fall back to the Wi-Fi/network position rather than saving none
    return locate({ enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 })
      .then((coords) =>
        coords ||
        locate({ enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 })
      );
  };

  // Saved to Supabase: offline partners are hidden from customers
  const togglePartnerDuty = async () => {
    if (!partnerProfile?.id) {
      return;
    }

    const newState = !isPartnerOnline;

    // Going online saves where the partner is, so customers see real
    // distances and only nearby partners within their radius
    const position = newState ? await getCurrentCoords() : null;

    try {
      await authorizedFetch(`/partners/${partnerProfile.id}/online`, {
        method: 'PATCH',
        body: JSON.stringify({
          is_online: newState,
          latitude: position?.lat ?? null,
          longitude: position?.lng ?? null
        })
      });

      setIsPartnerOnline(newState);

      showToast(
        newState
          ? `You are now ONLINE. Receiving local orders within ${partnerStats.serviceRadiusKm || 5}km.`
          : "You are now OFFLINE. Customers won't see you until you go online."
      );
    } catch (error) {
      console.error('Failed to update online status:', error);
      showToast(error.message || 'Could not change your status. Please try again.');
    }
  };


  // =========================================================
// Accept / Decline Job
// =========================================================

const acceptIncomingJob = async () => {
  const requestId =
    incomingJobDetails?.requestId;

  const partnerId =
    incomingJobDetails?.partnerId ||
    partnerProfile?.id;

  if (!requestId) {
    showToast(
      'This job request is missing its booking ID. Please refresh and try again.'
    );
    return;
  }

  const acceptedPartnerName =
    partnerProfile?.name?.trim() ||
    authUser?.displayName?.trim() ||
    'GigEzee Partner';

  // Never accept a job that overlaps one the partner already has
  const requestedStart = Number(incomingJobDetails?.scheduledAt);

  if (Number.isFinite(requestedStart) && requestedStart > 0) {
    let bookedRanges = jobsToTimeRanges(partnerUpcomingJobs);

    try {
      bookedRanges = toTimeRanges(
        await authorizedFetch(`/partners/${partnerId}/busy-slots`)
      );
    } catch (error) {
      console.error('Failed to check partner schedule:', error);
    }

    const clash = findClash(
      requestedStart,
      incomingJobDetails?.durationMinutes || DEFAULT_JOB_MINUTES,
      bookedRanges
    );

    if (clash) {
      const clashTime = new Date(clash.start).toLocaleString('en-IN', {
        weekday: 'short',
        day: 'numeric',
        month: 'short',
        hour: 'numeric',
        minute: '2-digit'
      });

      showToast(
        `You already have a job at ${clashTime}. Decline this request to avoid a double booking.`
      );
      return;
    }
  }

  try {
    // The member may have cancelled, or the request expired, meanwhile
    if (isFirebaseConfigured && db && !(await isOrderStillPending(requestId))) {
      setHasIncomingJob(false);
      showToast('This request was cancelled or has expired.');
      return;
    }

    if (isFirebaseConfigured && db) {
      await update(
        ref(
          db,
          `bookingRequests/${partnerId}/${requestId}`
        ),
        {
          status: 'ACCEPTED',
          bookingStatus: 'ACCEPTED',
          acceptedAt: Date.now(),
          acceptedPartnerId: partnerId,
          acceptedPartnerName
        }
      );

      await update(
        ref(
          db,
          `orders/${toDbKey(requestId)}`
        ),
        {
          orderId: requestId,
          requestId,
          partnerId,
          helperName: acceptedPartnerName,
          bookingStatus: 'ACCEPTED',
          status: 'ACCEPTED',
          currentStep: 3,
serviceStatus: 'en_route',
etaMinutes: 12,
          acceptedAt: Date.now()
        }
      );
    }

    setHasIncomingJob(false);

    // A different job starts clean, without the last job's extra costs
    setActiveOrder((prev) => ({
      ...(prev.orderId === requestId ? prev : EMPTY_ORDER),
      orderId: requestId,
      requestId,
      partnerId,
      helperName: acceptedPartnerName,
      customerName: incomingJobDetails.customerName,
      customerAvatar: incomingJobDetails.customerAvatar,
      bookingStatus: 'ACCEPTED',
      status: 'ACCEPTED',
      currentStep: 3,
serviceStatus: 'en_route',
etaMinutes: 12,
    }));

    setChatPartner({
      name: incomingJobDetails.customerName || 'GigEzee Customer',
      avatar: incomingJobDetails.customerAvatar || '',
      customerId: incomingJobDetails.customerId
    });

    // The member is notified by their own Firebase order listener

    showToast(
      `Job accepted! ${acceptedPartnerName} is on the way.`
    );
  } catch (error) {
    console.error(
      '❌ Failed to accept booking:',
      error
    );

    showToast(
      error?.message ||
      'Unable to accept this booking request. Please try again.'
    );
  }
};

const declineIncomingJob = async () => {
  const requestId =
    incomingJobDetails?.requestId;

  const partnerId =
    incomingJobDetails?.partnerId ||
    partnerProfile?.id;

  if (requestId && isFirebaseConfigured && db) {
    try {
      await update(
        ref(
          db,
          `bookingRequests/${partnerId}/${requestId}`
        ),
        {
          status: 'DECLINED',
          bookingStatus: 'DECLINED',
          declinedAt: Date.now(),
          declinedPartnerId: partnerId
        }
      );

      await update(
        ref(
          db,
          `orders/${toDbKey(requestId)}`
        ),
        {
          bookingStatus: 'DECLINED',
          status: 'DECLINED',
          declinedAt: Date.now()
        }
      );
    } catch (error) {
      console.error(
        '❌ Failed to decline booking:',
        error
      );
      showToast(
        error?.message ||
        'Unable to decline this request.'
      );
      return;
    }
  }

  setHasIncomingJob(false);

  // The member is notified by their own Firebase order listener

  showToast('Job request declined.');
};

// =========================================================
  // Chat
  // =========================================================

  const sendChatMessage = (
    text
  ) => {

    if (!text.trim()) {
      return;
    }


    const now =
      new Date();


    const timeStr =
      now.toLocaleTimeString(
        [],
        {
          hour: '2-digit',
          minute: '2-digit'
        }
      );


    const senderRole =
      role === 'partner'
        ? 'partner'
        : 'member';


    const newMsg = {

      sender:
        senderRole,

      text:
        text.trim(),

      time:
        timeStr,

      ts:
        Date.now()
    };


    // A chat belongs to a booking: both phones read and write
    // chats/<order>/messages. Without a booking there is nobody on the
    // other end, so nothing is sent (and nothing is faked).
    if (
      !isFirebaseConfigured ||
      !db ||
      !activeOrder.orderId
    ) {
      showToast(
        role === 'partner'
          ? 'Chat opens once you accept a job.'
          : 'Chat opens once you book a partner.'
      );
      return false;
    }

    push(
      ref(
        db,
        `chats/${toDbKey(activeOrder.orderId)}/messages`
      ),
      newMsg
    ).catch((error) => {
      console.warn('Chat message not sent:', error?.message);
      showToast("Couldn't send your message. Check your connection and try again.");
    });

    return true;
  };

  // A video clip in the chat: uploaded to Firebase Storage, then sent as
  // a message carrying its link. onProgress gets 0..1 while it uploads.
  // Throws with a message the chat can show.
  const sendChatVideo = async (file, onProgress) => {
    const problem = chatVideoProblem(file);

    if (problem) {
      throw new Error(problem);
    }

    const message = {
      sender: role === 'partner' ? 'partner' : 'member',
      type: 'video',
      text: '',
      time: new Date().toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit'
      })
    };

    // Like text, a clip goes only to the other person on the booking
    if (!isFirebaseConfigured || !db || !activeOrder.orderId) {
      throw new Error(
        role === 'partner'
          ? 'Chat opens once you accept a job.'
          : 'Chat opens once you book a partner.'
      );
    }

    const orderKey = toDbKey(activeOrder.orderId);
    const { url, contentType } = await uploadChatVideo(file, orderKey, onProgress);

    await push(ref(db, `chats/${orderKey}/messages`), {
      ...message,
      videoUrl: url,
      videoType: contentType,
      size: file.size,
      ts: Date.now()
    });
  };


// =========================================================
// Provider
// =========================================================

return (
  <AppContext.Provider
    value={{

      role,
      setRole,

      currentScreen,
      setCurrentScreen,

      activeTab,
      setActiveTab,

      language,
      setLanguage,

      location,
      setLocation,
      userCoords,
      setUserCoords,

      isLocationModalOpen,
      setIsLocationModalOpen,

      authUser,
      authLoading,

      // The app is still working out who is logged in; show a splash
      isBooting: authBooting || googleCompleting,

      partnerKyc,

      signUp,
      signIn,
      signInWithGoogle,
      logout,
      requestPasswordReset,
      resendVerificationEmail,
      refreshEmailVerified,
      deleteAccount,
      needsOnboarding,
      completeOnboarding,
      detectLocation,
      emailVerified,
      verificationSent,

      userProfile,
      updateUserProfile,

      partnerProfile,
      updatePartnerProfile,

      notificationsEnabled,
      setNotificationsEnabled,

      changePassword,

      selectedHelper,
      setSelectedHelper,

      selectedService,
      setSelectedService,

      selectedDate,
      setSelectedDate,

      selectedTime,
      setSelectedTime,

      bookFor,
      setBookFor,
      careHours,
      setCareHours,

      diagnosis,
      setDiagnosis,


      trustFee,
      platformCommissionPercent,
      gstPercent,
      gstin,
      appContent,
      // Re-read fees and app text after staff change them
      loadAppSettings,

      activeOrder,
      setActiveOrder,
      hasLiveRequest,

      partnerLocation,
      isSharingLocation,

      startSharingLocation,
      stopSharingLocation,

      liveDistanceKm,
      liveEtaMinutes,
      liveRoute,

      destinationCoords,

      isFirebaseConfigured,

      isPartnerOnline,

      partnerStats,
      partnerUpcomingJobs,
      refreshPartnerOverview,
      cycleServiceRadius,
      saveWorkingHours,

      hasIncomingJob,
      incomingCountdown,
      incomingJobDetails,

      notifications,
      addNotification,
      markNotificationsRead,

      reviews,

      isChatOpen,
      setIsChatOpen,

      chatPartner,
      setChatPartner,

      messages,

      isEmergencyModalOpen,
      setIsEmergencyModalOpen,

      toastMessage,
      showToast,

      navigateTo,


      handleBookHelper,

      handleProceedToPayment,
      handleConfirmBooking,

      advanceOrderStatus,

      verifyArrivalOtp,
      verifyCompletionOtp,
      serverOtp,
      smsCodes,
      requestExtraCharge,
      respondToExtraCharge,
      submitRepairPhoto,
      confirmCashPayment,
      phoneBookingNumber,
      markPaymentCompleted,

      submitRating,
      finishActiveOrder,
      closeFinishedBooking,
      cancelBookingRequest,

      togglePartnerDuty,

      acceptIncomingJob,
      declineIncomingJob,

      sendChatMessage,
      sendChatVideo
    }}
  >
    {children}
  </AppContext.Provider>
);
};


// =========================================================
// useApp
// =========================================================

export const useApp = () => {

  const context =
    useContext(AppContext);

  if (!context) {
    throw new Error(
      'useApp must be used within an AppProvider'
    );
  }

  return context;
};