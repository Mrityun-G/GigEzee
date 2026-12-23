import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  GoogleAuthProvider, onAuthStateChanged, sendEmailVerification, sendPasswordResetEmail,
  signInWithEmailAndPassword, signInWithPopup, signOut
} from 'firebase/auth';
import { KeyRound, LogOut, Mail, Menu, ShieldAlert, X } from 'lucide-react';
import { DEMO, adminAuth, isFirebaseConfigured } from './firebase';
import { adminFetch, onSessionLost, portalSession } from './api';
import {
  Avatar, Badge, Button, DialogProvider, Drawer, ErrorState, Field, Input, LoadingBlock,
  Notice, SearchInput, ToastProvider, cx, useToast
} from './ui';
import { InspectContext, NavigateContext, RouteContext, StaffContext } from './context';
import { GROUPS, SECTIONS, sectionById } from './sections';
import { Inspector, inspectorTitle } from './inspectors';
import { useDebounced } from './hooks';
import { useWaitingRequests } from './useWaitingRequests';
import { bookingStatus, rupees } from './format';
import { CodeForm, SetupPanel } from './mfa';

// Signed-in staff are signed out after this long without touching the page:
// the dashboard shows everyone's personal data. The server's own idle limit
// (admin_session_idle_minutes) replaces this once the session starts.
const IDLE_MINUTES = 30;

const FIREBASE_ERRORS = {
  'auth/invalid-credential': 'That email and password don\'t match.',
  'auth/wrong-password': 'That email and password don\'t match.',
  'auth/user-not-found': 'That email and password don\'t match.',
  'auth/invalid-email': 'That email address doesn\'t look right.',
  'auth/too-many-requests': 'Too many attempts. Wait a few minutes, or reset your password.',
  'auth/network-request-failed': 'Couldn\'t reach Firebase. Check your connection.',
  'auth/unauthorized-domain':
    'Google sign-in isn\'t allowed on this address yet. Add it in the Firebase console under Authentication > Settings > Authorized domains, or sign in with email and password.',
  'auth/operation-not-allowed': 'This sign-in method is switched off in Firebase Authentication.',
  'auth/popup-blocked': 'The browser blocked the Google window. Allow pop-ups for this site and try again.'
};

const friendlyFirebaseError = (error) => FIREBASE_ERRORS[error?.code] || error?.message || 'Sign-in failed.';

// ---------------------------------------------------------------------------
// Routing: #/bookings?status=PENDING
// ---------------------------------------------------------------------------

const parseHash = () => {
  const raw = window.location.hash.replace(/^#\/?/, '');
  const [path, search = ''] = raw.split('?');
  const section = SECTIONS.some((item) => item.id === path) ? path : 'dashboard';
  return { section, query: Object.fromEntries(new URLSearchParams(search)) };
};

// ---------------------------------------------------------------------------
// Sign-in screens
// ---------------------------------------------------------------------------

const Frame = ({ children }) => (
  <main className="min-h-screen flex items-center justify-center p-4 bg-[#0b1c30]">
    <div className="w-full max-w-[420px] bg-white rounded-3xl shadow-2xl p-7">
      <div className="flex items-center gap-3 mb-6">
        <img src="/logo.svg" alt="" width="40" height="40" className="w-10 h-10 rounded-[12px]" />
        <div>
          <p className="text-lg font-extrabold text-[#0b1c30] leading-tight">GigEzee Admin Portal</p>
          <p className="text-xs text-slate-500">Authorised GigEzee staff only. Every action is recorded.</p>
        </div>
      </div>
      {children}
    </div>
  </main>
);

const GoogleMark = () => (
  <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.3 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.2-.1-2.4-.4-3.5z" />
    <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
    <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.3 0-9.7-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
    <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.2-.1-2.4-.4-3.5z" />
  </svg>
);

const SignIn = ({ onInteractive, error: outsideError }) => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const run = async (kind, action) => {
    setBusy(kind);
    setError('');
    setNotice('');
    onInteractive();

    try {
      await action();
    } catch (failure) {
      if (failure?.code !== 'auth/popup-closed-by-user' && failure?.code !== 'auth/cancelled-popup-request') {
        setError(friendlyFirebaseError(failure));
      }
    } finally {
      setBusy('');
    }
  };

  const google = () => run('google', () => {
    const provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: 'select_account' });
    return signInWithPopup(adminAuth, provider);
  });

  const withPassword = (event) => {
    event.preventDefault();
    run('password', () => signInWithEmailAndPassword(adminAuth, email.trim(), password));
  };

  const reset = async () => {
    if (!email.trim()) {
      setError('Type your email above first, then choose Forgot password.');
      return;
    }

    try {
      await sendPasswordResetEmail(adminAuth, email.trim());
      setNotice(`If ${email.trim()} has an account, a reset link is on its way.`);
      setError('');
    } catch (failure) {
      setError(friendlyFirebaseError(failure));
    }
  };

  return (
    <Frame>
      <h1 className="text-xl font-extrabold text-[#0b1c30]">Sign in</h1>
      <p className="text-sm text-slate-500 mt-1 mb-5">
        Use the Google account or email your GigEzee owner added as staff.
      </p>

      {(error || outsideError) && <Notice tone="critical" className="mb-4">{error || outsideError}</Notice>}
      {notice && <Notice tone="good" className="mb-4">{notice}</Notice>}

      <Button className="w-full" onClick={google} loading={busy === 'google'} disabled={Boolean(busy)}>
        <GoogleMark />
        Continue with Google
      </Button>

      <div className="flex items-center gap-3 my-5 text-xs text-slate-400">
        <span className="flex-1 h-px bg-slate-200" />
        or with email
        <span className="flex-1 h-px bg-slate-200" />
      </div>

      <form onSubmit={withPassword} className="space-y-3">
        <Field label="Email">
          <Input type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </Field>
        <Field label="Password">
          <Input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        </Field>
        <Button type="submit" variant="primary" className="w-full" loading={busy === 'password'} disabled={Boolean(busy)}>
          Sign in
        </Button>
      </form>

      <button type="button" onClick={reset} className="mt-3 text-xs font-semibold text-[#1c5cab] hover:underline">
        Forgot password?
      </button>
    </Frame>
  );
};

const Unverified = ({ user, onRetry, onSignOut }) => {
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const send = async () => {
    setError('');

    try {
      await sendEmailVerification(user);
      setSent(true);
    } catch (failure) {
      setError(friendlyFirebaseError(failure));
    }
  };

  const retry = async () => {
    setBusy(true);
    setError('');

    try {
      await user.reload();
      await user.getIdToken(true);
      await onRetry();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Frame>
      <div className="flex items-center gap-2 text-[#0b1c30]">
        <Mail size={20} aria-hidden="true" />
        <h1 className="text-xl font-extrabold">Verify your email</h1>
      </div>
      <p className="text-sm text-slate-600 mt-2">
        {`Staff access needs a verified email. Open the link we send to ${user?.email}, then come back here.`}
      </p>
      {sent && <Notice tone="good" className="mt-4">Verification email sent. Check your inbox and spam folder.</Notice>}
      {error && <Notice tone="critical" className="mt-4">{error}</Notice>}
      <div className="flex flex-col gap-2 mt-5">
        <Button variant="primary" onClick={send}>Send verification email</Button>
        <Button onClick={retry} loading={busy}>I&apos;ve verified it</Button>
        <Button variant="ghost" icon={LogOut} onClick={onSignOut}>Use another account</Button>
      </div>
    </Frame>
  );
};

const TwoStep = ({ error, onSubmit, onSignOut }) => {
  const [busy, setBusy] = useState(false);

  const submit = async (code) => {
    setBusy(true);
    try {
      await onSubmit(code);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Frame>
      <div className="flex items-center gap-2 text-[#0b1c30]">
        <KeyRound size={20} aria-hidden="true" />
        <h1 className="text-xl font-extrabold">Two-step verification</h1>
      </div>
      <p className="text-sm text-slate-600 mt-2 mb-4">Enter the 6-digit code from your authenticator app.</p>
      <CodeForm onSubmit={submit} busy={busy} error={error} submitLabel="Verify and continue" />
      <Button variant="ghost" className="w-full mt-2" icon={LogOut} onClick={onSignOut}>Use another account</Button>
      <p className="text-xs text-slate-500 mt-3">Lost your phone? Ask a Super Admin to reset your two-step verification.</p>
    </Frame>
  );
};

const TwoStepSetup = ({ onDone, onSignOut }) => (
  <Frame>
    <div className="flex items-center gap-2 text-[#0b1c30] mb-3">
      <KeyRound size={20} aria-hidden="true" />
      <h1 className="text-xl font-extrabold">Set up two-step verification</h1>
    </div>
    <SetupPanel required onDone={onDone} />
    <Button variant="ghost" className="w-full mt-2" icon={LogOut} onClick={onSignOut}>Sign out</Button>
  </Frame>
);

const MFA_CODES = new Set(['mfa_required', 'mfa_invalid', 'mfa_locked']);

const NotStaff = ({ message, onSignOut }) => (
  <Frame>
    <div className="flex items-center gap-2 text-[#0b1c30]">
      <ShieldAlert size={20} aria-hidden="true" />
      <h1 className="text-xl font-extrabold">No staff access</h1>
    </div>
    <p className="text-sm text-slate-600 mt-2">{message}</p>
    <Button className="w-full mt-5" icon={LogOut} onClick={onSignOut}>Sign out</Button>
  </Frame>
);

// ---------------------------------------------------------------------------
// Global search: users, partners and bookings at once
// ---------------------------------------------------------------------------

const GlobalSearch = ({ inspect }) => {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState(null);
  const debounced = useDebounced(query.trim(), 300);
  const box = useRef(null);

  useEffect(() => {
    if (debounced.length < 2) {
      setResults(null);
      return undefined;
    }

    const controller = new AbortController();
    const params = { q: debounced, page_size: 5 };
    const signal = controller.signal;

    Promise.allSettled([
      adminFetch('/admin/users', { params, signal }),
      adminFetch('/admin/partners', { params, signal }),
      adminFetch('/admin/bookings', { params, signal })
    ]).then(([users, partners, bookings]) => {
      if (controller.signal.aborted) return;
      setResults({
        users: users.value?.items || [],
        partners: partners.value?.items || [],
        bookings: bookings.value?.items || []
      });
    });

    return () => controller.abort();
  }, [debounced]);

  useEffect(() => {
    const close = (event) => {
      if (!box.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, []);

  const choose = (type, id) => {
    setOpen(false);
    setQuery('');
    inspect(type, id);
  };

  const groups = results ? [
    { title: 'Users', items: results.users.map((u) => ({ key: u.id, type: 'user', id: u.id, title: u.name, sub: u.email })) },
    { title: 'Partners', items: results.partners.map((p) => ({ key: p.id, type: 'partner', id: p.id, title: p.name, sub: p.skills?.join(', ') || p.email })) },
    {
      title: 'Bookings',
      items: results.bookings.map((b) => ({
        key: b.id, type: 'booking', id: b.id, title: `${b.service} · ${b.customer?.name || ''}`,
        sub: `${bookingStatus(b.status).label} · ${rupees(b.total_amount)}`
      }))
    }
  ].filter((group) => group.items.length) : [];

  return (
    <div ref={box} className="relative w-full max-w-md" onKeyDown={(event) => event.key === 'Escape' && setOpen(false)}>
      <SearchInput
        value={query}
        onChange={(value) => {
          setQuery(value);
          setOpen(true);
        }}
        placeholder="Search people, partners, bookings, payment IDs"
        label="Search everything"
      />
      {open && debounced.length >= 2 && (
        <div className="absolute left-0 right-0 mt-1 z-30 bg-white border border-slate-200 rounded-2xl shadow-xl p-2 max-h-[70vh] overflow-y-auto admin-scroll">
          {!results && <p className="text-xs text-slate-500 p-2">Searching…</p>}
          {results && !groups.length && <p className="text-xs text-slate-500 p-2">{`Nothing matches "${debounced}".`}</p>}
          {groups.map((group) => (
            <div key={group.title} className="mb-1">
              <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400 px-2 pt-1">{group.title}</p>
              {group.items.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => choose(item.type, item.id)}
                  className="w-full text-left px-2 py-1.5 rounded-[10px] hover:bg-slate-100 focus-visible:outline-none focus-visible:bg-slate-100"
                >
                  <p className="text-sm font-semibold text-[#0b1c30] truncate">{item.title}</p>
                  {item.sub && <p className="text-xs text-slate-500 truncate">{item.sub}</p>}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

// ---------------------------------------------------------------------------
// The dashboard
// ---------------------------------------------------------------------------

const Sidebar = ({ current, onNavigate, onClose, can, waiting }) => (
  <nav aria-label="Sections" className="flex flex-col h-full">
    <div className="flex items-center gap-2.5 px-4 h-16 shrink-0">
      <img src="/logo.svg" alt="" width="32" height="32" className="w-8 h-8 rounded-[10px]" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-extrabold text-white leading-tight">GigEzee</p>
        <p className="text-[11px] text-[#f5c542] leading-tight font-semibold">Admin Portal</p>
      </div>
      {onClose && (
        <button type="button" aria-label="Close menu" onClick={onClose} className="text-white/70 hover:text-white p-1 rounded-[10px]">
          <X size={18} aria-hidden="true" />
        </button>
      )}
    </div>
    <div className="flex-1 overflow-y-auto admin-scroll px-2 pb-4">
      {GROUPS.map((group) => {
        // A section a role can't use at all isn't offered; the server checks anyway
        const items = SECTIONS.filter((item) => item.group === group.id && (!item.permission || can(item.permission)));

        if (!items.length) return null;

        return (
          <div key={group.id} className="mb-2">
            {group.title && (
              <p className="px-2.5 pt-3 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-white/40">{group.title}</p>
            )}
            <ul className="space-y-0.5">
              {items.map((item) => {
                const Icon = item.icon;
                const active = item.id === current;

                return (
                  <li key={item.id}>
                    <a
                      href={`#/${item.id}`}
                      onClick={() => onNavigate?.()}
                      aria-current={active ? 'page' : undefined}
                      className={cx(
                        'group flex items-center gap-2.5 rounded-[12px] px-2.5 py-2 text-[13px] font-semibold transition',
                        active ? 'bg-white/10 text-white' : 'text-white/70 hover:bg-white/5 hover:text-white'
                      )}
                    >
                      <span className={cx('text-[10px] font-bold w-5 tabular', active ? 'text-[#f5c542]' : 'text-white/40')}>{item.number}</span>
                      <Icon size={16} aria-hidden="true" className={active ? 'text-[#f5c542]' : 'text-white/60 group-hover:text-white'} />
                      <span className="truncate">{item.title}</span>
                      {item.id === 'requests' && waiting > 0 && (
                        <span className="ml-auto shrink-0 min-w-5 text-center rounded-full bg-[#d03b3b] px-1.5 py-0.5 text-[11px] font-bold leading-none text-white" aria-label={`${waiting} waiting`}>
                          {waiting}
                        </span>
                      )}
                    </a>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </div>
  </nav>
);

const Dashboard = ({ profile, onSignOut }) => {
  const [route, setRoute] = useState(parseHash);
  const [menuOpen, setMenuOpen] = useState(false);
  const [stack, setStack] = useState([]);

  useEffect(() => {
    const onHash = () => {
      setRoute(parseHash());
      window.scrollTo({ top: 0 });
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const navigate = useCallback((section, query = {}) => {
    const search = new URLSearchParams(Object.entries(query).filter(([, value]) => value !== undefined && value !== null && value !== '')).toString();
    window.location.hash = `#/${section}${search ? `?${search}` : ''}`;
  }, []);

  const inspect = useCallback((type, id) => {
    if (!type || !id) return;
    setStack((previous) => [...previous, { type, id: String(id), key: `${type}:${id}:${Date.now()}` }]);
  }, []);

  // A shared link can open a record straight away: #/bookings?open=booking:<id>
  useEffect(() => {
    const [type, id] = (route.query.open || '').split(':');
    if (type && id) inspect(type, id);
  }, [route.query.open, inspect]);

  const waiting = useWaitingRequests(navigate);

  const staff = useMemo(() => ({
    profile,
    can: (permission) => profile.permissions.includes(permission),
    signOut: onSignOut
  }), [profile, onSignOut]);

  const current = sectionById(route.section);
  const Section = current.component;
  const top = stack[stack.length - 1];

  return (
    <StaffContext.Provider value={staff}>
      <NavigateContext.Provider value={navigate}>
        <InspectContext.Provider value={inspect}>
          <RouteContext.Provider value={route}>
            <div className="min-h-screen lg:pl-[264px]">
              <aside className="hidden lg:block fixed inset-y-0 left-0 w-[264px] bg-[#0b1c30] no-print">
                <Sidebar current={current.id} can={staff.can} waiting={waiting} />
              </aside>

              {menuOpen && (
                <div className="fixed inset-0 z-40 lg:hidden no-print">
                  <div className="absolute inset-0 bg-slate-900/40" onClick={() => setMenuOpen(false)} aria-hidden="true" />
                  <aside className="absolute inset-y-0 left-0 w-[280px] bg-[#0b1c30] admin-fade">
                    <Sidebar current={current.id} can={staff.can} waiting={waiting} onNavigate={() => setMenuOpen(false)} onClose={() => setMenuOpen(false)} />
                  </aside>
                </div>
              )}

              <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200 no-print">
                <div className="flex items-center gap-3 px-4 lg:px-8 h-16">
                  <button
                    type="button"
                    aria-label="Open menu"
                    onClick={() => setMenuOpen(true)}
                    className="lg:hidden p-2 -ml-2 rounded-[12px] text-slate-600 hover:bg-slate-100"
                  >
                    <Menu size={20} aria-hidden="true" />
                  </button>
                  <GlobalSearch inspect={inspect} />
                  <div className="flex-1" />
                  <div className="hidden sm:flex items-center gap-2.5">
                    <Avatar src={profile.avatar} name={profile.name} size={32} />
                    <div className="min-w-0 text-right">
                      <p className="text-sm font-semibold text-[#0b1c30] truncate max-w-[180px]">{profile.name}</p>
                      <Badge tone="brand" icon={null}>{profile.role_label}</Badge>
                    </div>
                  </div>
                  <Button variant="ghost" size="sm" icon={LogOut} onClick={onSignOut}>Sign out</Button>
                </div>
              </header>

              <main className="px-4 lg:px-8 py-6 max-w-[1500px]">
                <Suspense fallback={<LoadingBlock label={`Opening ${current.title}…`} />}>
                  <Section key={current.id} section={current} />
                </Suspense>
              </main>
            </div>

            <Drawer
              open={Boolean(top)}
              onClose={() => setStack([])}
              onBack={stack.length > 1 ? () => setStack((previous) => previous.slice(0, -1)) : null}
              title={top ? inspectorTitle(top.type) : ''}
            >
              {top && <Inspector key={top.key} type={top.type} id={top.id} />}
            </Drawer>
          </RouteContext.Provider>
        </InspectContext.Provider>
      </NavigateContext.Provider>
    </StaffContext.Provider>
  );
};

// ---------------------------------------------------------------------------
// Who is signed in
// ---------------------------------------------------------------------------

const AuthGate = () => {
  const toast = useToast();
  const [state, setState] = useState({ phase: 'checking' });
  const interactive = useRef(false);

  const signOutNow = useCallback(async (message, { endSession = true } = {}) => {
    // End the session on the server first, so the token is dead even if the
    // browser is closed before Firebase forgets the sign-in
    if (endSession && portalSession.get()) {
      await adminFetch('/admin/session/end', { method: 'POST', quiet: true }).catch(() => {});
    }

    portalSession.clear();

    if (DEMO) {
      window.location.reload();
      return;
    }

    await signOut(adminAuth).catch(() => {});
    setState({ phase: 'signed-out', error: message || '' });
  }, []);

  // The server ended the session (idle, revoked, signed out elsewhere)
  useEffect(() => {
    onSessionLost((message) => signOutNow(message, { endSession: false }));
    return () => onSessionLost(null);
  }, [signOutNow]);

  // Records the sign-in (and checks staff access) on the server. With
  // two-step verification on, the server asks for the code first.
  const startSession = useCallback(async (user, fresh, mfaCode) => {
    try {
      let profile = null;

      if (!fresh && !mfaCode && portalSession.get()) {
        profile = await adminFetch('/admin/session', { quiet: true }).catch(() => null);
      }

      if (!profile) {
        profile = await adminFetch('/admin/session', {
          method: 'POST',
          quiet: true,
          ...(mfaCode ? { body: { mfa_code: mfaCode } } : {})
        });
        portalSession.set(profile.session_token);
      }

      // The role needs two-step verification and this account has none yet
      setState(profile.mfa_enrollment_required
        ? { phase: 'mfa-setup', profile, user }
        : { phase: 'ready', profile, user });
    } catch (error) {
      if (MFA_CODES.has(error.code)) {
        setState({ phase: 'mfa', user, error: error.code === 'mfa_required' ? '' : error.message });
      } else if (error.code === 'email_unverified') {
        setState({ phase: 'unverified', user });
      } else if (error.status === 403 || error.status === 409) {
        setState({ phase: 'not-staff', user, message: error.message });
      } else {
        setState({ phase: 'error', user, error });
      }
    }
  }, []);

  useEffect(() => {
    // Local demo: the demo backend signs everyone in as its demo owner
    if (DEMO) {
      startSession(null, true);
      return undefined;
    }

    if (!adminAuth) return undefined;

    return onAuthStateChanged(adminAuth, (user) => {
      if (!user) {
        setState((previous) => (previous.phase === 'signed-out' ? previous : { phase: 'signed-out', error: previous.error }));
        return;
      }

      const fresh = interactive.current;
      interactive.current = false;
      setState({ phase: 'checking' });
      startSession(user, fresh);
    });
  }, [startSession]);

  // Sign out after the idle limit without any activity
  const idleMinutes = Number(state.profile?.session_idle_minutes) || IDLE_MINUTES;

  useEffect(() => {
    if (state.phase !== 'ready') return undefined;

    let timer;
    const reset = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        signOutNow(`You were signed out after ${idleMinutes} minutes without activity.`);
      }, idleMinutes * 60 * 1000);
    };

    const events = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
    events.forEach((name) => window.addEventListener(name, reset, { passive: true }));
    reset();

    return () => {
      clearTimeout(timer);
      events.forEach((name) => window.removeEventListener(name, reset));
    };
  }, [state.phase, signOutNow, idleMinutes]);

  if (!DEMO && (!isFirebaseConfigured || !adminAuth)) {
    return (
      <Frame>
        <Notice tone="critical" title="Firebase isn't configured">
          The dashboard signs staff in with Firebase. Set the VITE_FIREBASE_* values in .env and rebuild.
        </Notice>
      </Frame>
    );
  }

  if (state.phase === 'checking') {
    return <Frame><LoadingBlock label="Checking your sign-in…" /></Frame>;
  }

  if (state.phase === 'signed-out') {
    return <SignIn error={state.error} onInteractive={() => { interactive.current = true; }} />;
  }

  if (state.phase === 'unverified') {
    return (
      <Unverified
        user={state.user}
        onRetry={() => startSession(state.user, true)}
        onSignOut={() => signOutNow()}
      />
    );
  }

  if (state.phase === 'not-staff') {
    return <NotStaff message={state.message} onSignOut={() => signOutNow()} />;
  }

  if (state.phase === 'mfa') {
    return (
      <TwoStep
        error={state.error}
        onSubmit={(code) => startSession(state.user, true, code)}
        onSignOut={() => signOutNow()}
      />
    );
  }

  if (state.phase === 'mfa-setup') {
    return <TwoStepSetup onDone={() => startSession(state.user, false)} onSignOut={() => signOutNow()} />;
  }

  if (state.phase === 'error') {
    return (
      <Frame>
        <ErrorState error={state.error} onRetry={() => startSession(state.user, false)} />
        <Button variant="ghost" className="w-full" icon={LogOut} onClick={() => signOutNow()}>Sign out</Button>
      </Frame>
    );
  }

  return (
    <Dashboard
      profile={state.profile}
      onSignOut={() => {
        toast('Signed out.');
        signOutNow();
      }}
    />
  );
};

export default function AdminApp() {
  return (
    <ToastProvider>
      <DialogProvider>
        <AuthGate />
      </DialogProvider>
    </ToastProvider>
  );
}
