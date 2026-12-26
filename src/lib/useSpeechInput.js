import { useEffect, useRef, useState } from 'react';
import { auth } from './firebase';
import {
  recordAndTranscribe,
  recordingSupported,
  serverSpeech,
  stopPreferringServer
} from './recordedSpeech';

// Browser speech recognition language for each app language
export const SPEECH_LANGUAGES = {
  en: 'en-IN',
  ta: 'ta-IN',
  kn: 'kn-IN'
};

export const speechSupported = () =>
  typeof window !== 'undefined' &&
  Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

/**
 * Dictation into a text field, in the member's own language.
 *
 * Built for members who find typing hard - an older person describing a
 * fault is far more likely to say it than type it.
 *
 * `onFinal` is handed each finished phrase so the caller can append it;
 * `interim` is the words still being spoken, to show while they talk.
 *
 * With Azure or Sarvam set up on the server, a clip is recorded and the backend
 * transcribes it. The browser's own recognition is used instead when the
 * server doesn't prefer that, when nobody is signed in (the server only
 * transcribes for members), or after the speech service has failed. Same
 * interface either way, so callers don't branch; `mode` says which is in
 * use, since the recorded path has no interim words and the caller may
 * want to say "listening…" rather than show nothing.
 */
export const useSpeechInput = ({ language = 'en', onFinal, onError }) => {
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState('');
  const [transcribing, setTranscribing] = useState(false);

  const [server, setServer] = useState({ available: false, preferred: false });

  // 'recorded' when the server does the listening, 'live' when the browser
  // does, '' while neither is available
  const mode = speechSupported()
    ? (server.preferred && auth?.currentUser ? 'recorded' : 'live')
    : (server.available ? 'recorded' : '');

  const recognitionRef = useRef(null);
  const recordingRef = useRef(null);
  const startingRef = useRef(false);
  const closedRef = useRef(false);

  // Keep the latest callbacks without restarting recognition
  const finalRef = useRef(onFinal);
  const errorRef = useRef(onError);

  finalRef.current = onFinal;
  errorRef.current = onError;

  // Ask once what the server can do
  useEffect(() => {
    if (!recordingSupported()) {
      return undefined;
    }

    let cancelled = false;

    serverSpeech().then((offered) => {
      if (!cancelled) setServer(offered);
    });

    return () => {
      cancelled = true;
    };
  }, []);

  // Stop the microphone if the screen closes mid-sentence
  useEffect(() => {
    closedRef.current = false;

    return () => {
      closedRef.current = true;
      recognitionRef.current?.abort?.();
      recognitionRef.current = null;
      recordingRef.current?.cancel?.();
      recordingRef.current = null;
    };
  }, []);

  const stop = () => {
    if (recordingRef.current) {
      // Keep `listening` true until the transcript lands, so the button
      // doesn't go idle while the clip is still being sent
      recordingRef.current.stop();
      return;
    }

    recognitionRef.current?.stop?.();
    setListening(false);
    setInterim('');
  };

  // Stop, and hand back the words still on their way instead of passing
  // them to onFinal. For a caller about to use what was said.
  const takeWords = async () => {
    const recording = recordingRef.current;

    if (!recording) {
      stop();
      return '';
    }

    recording.taken = true;
    recording.stop();
    return recording.done.catch(() => '');
  };

  // Record a clip and let the backend transcribe it
  const startRecording = async () => {
    if (startingRef.current) return;
    startingRef.current = true;

    let recording = null;

    try {
      recording = await recordAndTranscribe({
        language,
        canListen: speechSupported(),
        onSending: () => setTranscribing(true)
      });

      // The screen closed while the phone was asking about the microphone
      if (closedRef.current) {
        recording.cancel();
        return;
      }

      recordingRef.current = recording;
      startingRef.current = false;
      setListening(true);
      setInterim('');

      const transcript = await recording.done;

      if (transcript && !recording.taken) {
        finalRef.current?.(transcript);
      }
    } catch (error) {
      // The speech service is down or out of credit: the next tap uses the
      // browser's own recognition, where there is one
      if (error.status === 503) setServer(stopPreferringServer());

      if (!recording?.taken) {
        errorRef.current?.(error.message || 'Voice typing failed. Please type instead.');
      }
    } finally {
      startingRef.current = false;
      recordingRef.current = null;
      setListening(false);
      setTranscribing(false);
      setInterim('');
    }
  };

  const start = () => {
    if (listening) {
      stop();
      return;
    }

    if (mode === 'recorded') {
      startRecording();
      return;
    }

    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      errorRef.current?.(
        'Voice typing is not available on this device. You can still type.'
      );
      return;
    }

    const recognition = new SpeechRecognition();

    recognition.lang = SPEECH_LANGUAGES[language] || 'en-IN';
    // Keep listening between sentences: people pause while thinking
    recognition.continuous = true;
    recognition.interimResults = true;

    recognition.onstart = () => {
      setInterim('');
      setListening(true);
    };

    recognition.onresult = (event) => {
      let stillSpeaking = '';

      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const text = result[0]?.transcript || '';

        if (result.isFinal) {
          const phrase = text.trim();
          if (phrase) finalRef.current?.(phrase);
        } else {
          stillSpeaking += text;
        }
      }

      setInterim(stillSpeaking);
    };

    recognition.onerror = (event) => {
      // A pause isn't a failure; neither is us stopping it
      if (event.error === 'no-speech' || event.error === 'aborted') {
        return;
      }

      setListening(false);
      setInterim('');

      errorRef.current?.(
        event.error === 'not-allowed'
          ? 'Allow microphone access to use voice typing.'
          : "I couldn't hear that. Please try again, or type it instead."
      );
    };

    recognition.onend = () => {
      setListening(false);
      setInterim('');
    };

    recognitionRef.current = recognition;

    try {
      recognition.start();
    } catch (error) {
      // start() throws if it is already running
      console.error('Could not start voice typing:', error);
      setListening(false);
    }
  };

  return {
    listening,
    interim,
    transcribing,
    mode,
    start,
    stop,
    takeWords,
    // True when a mic is worth showing at all, by either route
    supported: mode !== ''
  };
};
