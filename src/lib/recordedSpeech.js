import { authorizedFetch, BACKEND_URL } from './authorizedFetch';
import { boostWords } from './voiceIntent';

// Dictation through GigEzee's own server.
//
// The clip is recorded with MediaRecorder, sent to the backend, and
// transcribed there (docs/SPEECH-TO-TEXT.md). Android WebView has no SpeechRecognition, so
// this is the only way the packaged app can listen at all; elsewhere it is
// used whenever the server says it is preferred.
//
// There are no interim words: the transcript arrives once, after they
// stop, so the caller should show that it is working.

// Long enough to describe a fault, short enough to stay inside the
// API's 30-second comfortable limit.
export const MAX_RECORDING_MS = 25000;

// Below this there is no speech worth sending, only a mis-tap
const MIN_BYTES = 1200;

export const recordingSupported = () =>
  typeof window !== 'undefined' &&
  typeof window.MediaRecorder !== 'undefined' &&
  Boolean(navigator?.mediaDevices?.getUserMedia);

// Whichever container this browser actually produces. Chrome and the
// Android WebView give webm/opus; Safari gives mp4. The server reads both.
const pickMimeType = () => {
  const candidates = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4',
    'audio/ogg;codecs=opus'
  ];

  return candidates.find(
    (type) => window.MediaRecorder?.isTypeSupported?.(type)
  ) || '';
};

// What the server offers: whether it can transcribe at all, and whether to
// use it even where the browser can listen for itself. Remembered once it
// has answered, so the app never offers a mic it cannot honour.
const NO_SERVER_SPEECH = { available: false, preferred: false };
let offer = null;

export const serverSpeech = async () => {
  if (offer) {
    return offer;
  }

  try {
    const response = await fetch(`${BACKEND_URL}/speech/available`);
    if (!response.ok) return NO_SERVER_SPEECH;

    const answer = await response.json();
    offer = {
      available: Boolean(answer?.available),
      preferred: Boolean(answer?.available && answer?.preferred)
    };
    return offer;
  } catch {
    return NO_SERVER_SPEECH;
  }
};

// The speech service failed: use the browser's own recognition, where it
// has one, until the app is next opened
export const stopPreferringServer = () => {
  if (offer) offer = { ...offer, preferred: false };
  return offer || NO_SERVER_SPEECH;
};

/**
 * Record until `stop()` is called, then resolve with the transcript.
 *
 * Returns { stop, cancel, done } — `done` resolves with the text, or
 * rejects with a message worth showing. `cancel` throws the clip away
 * without spending a request. `onSending` is called when the recording has
 * ended and its words are on their way. `canListen` says the browser has its
 * own recognition to fall back on.
 */
export const recordAndTranscribe = async ({ language = 'en', canListen = false, onSending } = {}) => {
  if (!recordingSupported()) {
    throw new Error('This device cannot record audio. Please type instead.');
  }

  let stream;

  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (error) {
    throw new Error(
      error?.name === 'NotAllowedError'
        ? 'Allow microphone access to use voice typing.'
        : 'No microphone was found. Please type instead.'
    );
  }

  const mimeType = pickMimeType();
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  const chunks = [];

  let cancelled = false;
  let settle;
  let fail;

  const done = new Promise((resolve, reject) => {
    settle = resolve;
    fail = reject;
  });

  // Always release the microphone, or the recording indicator stays on
  const release = () => {
    stream.getTracks().forEach((track) => track.stop());
    clearTimeout(limit);
  };

  recorder.ondataavailable = (event) => {
    if (event.data?.size) chunks.push(event.data);
  };

  recorder.onerror = () => {
    release();
    fail(new Error("That recording didn't work. Please try again."));
  };

  recorder.onstop = async () => {
    release();

    if (cancelled) {
      settle('');
      return;
    }

    const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });

    if (blob.size < MIN_BYTES) {
      fail(new Error('Nothing was recorded. Please hold the button and speak.'));
      return;
    }

    onSending?.();

    const form = new FormData();
    const extension = (recorder.mimeType || '').includes('mp4') ? 'mp4' : 'webm';

    form.append('audio', blob, `speech.${extension}`);
    form.append('language', language);
    form.append('can_listen', String(canListen));
    // Weight the words the matcher looks for, so "geyser" and "MCB"
    // come back as themselves rather than as something near them
    form.append('bias', boostWords(language).join(','));

    try {
      const { transcript } = await authorizedFetch('/speech/transcribe', {
        method: 'POST',
        body: form
      });

      settle((transcript || '').trim());
    } catch (error) {
      const failure = new Error(error.message || 'Could not transcribe that. Please type instead.');
      failure.status = error.status;
      fail(failure);
    }
  };

  // Stop on our own terms rather than uploading a clip the API will refuse
  const limit = setTimeout(() => {
    if (recorder.state === 'recording') recorder.stop();
  }, MAX_RECORDING_MS);

  recorder.start();

  return {
    done,
    stop: () => {
      if (recorder.state === 'recording') recorder.stop();
    },
    cancel: () => {
      cancelled = true;
      if (recorder.state === 'recording') recorder.stop();
      else release();
    }
  };
};
