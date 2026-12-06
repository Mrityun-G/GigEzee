import React from 'react';
import { reportError } from '../lib/errorTracking';
import { isChunkLoadError, reloadForNewVersion } from '../lib/chunkReload';

// Catches a crash during rendering.
//
// Without this, one thrown error unmounts the whole app and the person
// is left looking at a blank white screen with no way forward. This
// keeps them inside GigEzee, reports the fault, and offers the two things
// that usually help: try again, or go back to the start.
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { crashed: false, chunk: false };
  }

  static getDerivedStateFromError(error) {
    return { crashed: true, chunk: isChunkLoadError(error) };
  }

  componentDidCatch(error, info) {
    // A screen from an older release: reloading loads the new one. The
    // screen loaders try this first (App.jsx); this catches the rest.
    if (isChunkLoadError(error) && reloadForNewVersion()) {
      return;
    }

    reportError(
      Object.assign(error, {
        stack: `${error.stack || ''}\n--- component stack ---${info?.componentStack || ''}`
      }),
      'render'
    );
  }

  handleRetry = () => {
    // React keeps a screen that failed to download as failed, so drawing
    // it again can't help: load the page again (keeping the active job)
    if (this.state.chunk) {
      window.location.reload();
      return;
    }

    this.setState({ crashed: false, chunk: false });
  };

  handleRestart = () => {
    // Clears the screen the crash happened on, so a reload doesn't land
    // straight back on it. Their login is untouched. Same key as
    // ACTIVE_ORDER_KEY in context/AppContext.jsx, which keeps it in
    // sessionStorage during development and localStorage otherwise.
    try {
      sessionStorage.removeItem('gigezee-active-order');
      localStorage.removeItem('gigezee-active-order');
    } catch {
      // Nothing to clear
    }

    window.location.href = '/';
  };

  render() {
    if (!this.state.crashed) {
      return this.props.children;
    }

    return (
      // Outside the app's frame, and the page itself doesn't scroll
      // (index.css), so this scrolls by itself on a short screen
      <div className="app-viewport w-full overflow-y-auto flex bg-[#f8f9ff] px-6 py-10">
        <div className="m-auto w-full max-w-sm text-center">
          <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-[#ffdbcc]">
            <span
              className="material-symbols-outlined text-[32px] text-[#a14000]"
              style={{ fontVariationSettings: "'FILL' 1" }}
            >
              sentiment_dissatisfied
            </span>
          </div>

          <h1 className="text-lg font-extrabold text-[#0b1c30]">
            Something went wrong
          </h1>

          <p className="mt-2 text-xs leading-relaxed text-[#4e5c92]">
            Sorry — GigEzee hit a problem on this screen. Nothing you had
            booked is affected, and our team has been told about it.
          </p>

          <button
            type="button"
            onClick={this.handleRetry}
            className="mt-6 w-full rounded-full bg-gradient-to-r from-[#ff6a00] to-[#ff9a56] py-3.5 text-sm font-bold text-white shadow-lg shadow-[#ff6a00]/30 active:scale-98 transition-all"
          >
            Try again
          </button>

          <button
            type="button"
            onClick={this.handleRestart}
            className="mt-2.5 w-full rounded-full border border-slate-200 bg-white py-3.5 text-sm font-bold text-[#0b1c30] active:scale-98 transition-all"
          >
            Back to start
          </button>

          <p className="mt-5 text-[11px] text-slate-400">
            If it keeps happening, please contact GigEzee support.
          </p>
        </div>
      </div>
    );
  }
}
