// Turns a spoken request ("I need a plumber, the water is leaking") into
// one of GigEzee's jobs.
// Runs entirely in the browser: no extra API calls or cost per request.

// Keys are service titles in the backend's services table (a renamed
// service needs its key renamed here too). Words are
// matched as substrings of the lower-cased transcript, so stems like
// "leak" also cover "leaking" and "leakage". Tamil, Kannada and Hindi
// words cover what the browser transcribes for those languages.
const SERVICE_KEYWORDS = {
  'Plumbing & Repair': [
    'plumb', 'leak', 'pipe', 'tap', 'water', 'drain', 'clog', 'block',
    'flush', 'toilet', 'sink', 'basin', 'geyser', 'heater', 'tank',
    'bathroom', 'shower', 'overflow', 'motor',
    'குழாய்', 'தண்ணீர்', 'கசிவு', 'ಪೈಪ್', 'ನೀರು', 'ನಲ್ಲಿ', 'नल', 'पानी', 'पाइप'
  ],
  'Electrical Works': [
    'electric', 'wiring', 'wire', 'switch', 'socket', 'plug', 'power',
    'current', 'shock', 'short circuit', 'fuse', 'mcb', 'light', 'bulb',
    'tube', 'fan', 'inverter', 'meter', 'spark',
    'மின்', 'கரண்ட்', 'ವಿದ್ಯುತ್', 'ಕರೆಂಟ್', 'बिजली', 'करंट'
  ],
  'AC & Appliance': [
    'ac ', ' ac', 'a/c', 'air condition', 'aircon', 'cooling', 'not cool',
    'gas refill', 'split ac', 'window ac',
    'ஏசி', 'ಎಸಿ', 'एसी',
    'appliance', 'fridge', 'refrigerator', 'washing machine', 'microwave',
    'oven', 'mixer', 'grinder', 'tv', 'television', 'ro ', 'purifier',
    'chimney', 'stove',
    'ஃப்ரிட்ஜ்', 'ಫ್ರಿಡ್ಜ್', 'फ्रिज'
  ],
  'Cleaning & Sanitize': [
    'clean', 'dust', 'sweep', 'mop', 'sanitiz', 'sanitis', 'deep clean',
    'maid', 'housekeep',
    'சுத்தம்', 'ಸ್ವಚ್ಛ', 'सफाई',
    'pest', 'cockroach', 'termite', 'ant', 'mosquito', 'rat', 'mice',
    'mouse', 'bug', 'insect', 'lizard',
    'கரப்பான்', 'எறும்பு', 'ಜಿರಳೆ', 'कॉकरोच', 'दीमक'
  ],
  'Carpentry & Decor': [
    'carpent', 'wood', 'door', 'furniture', 'cupboard', 'wardrobe',
    'table', 'chair', 'bed', 'hinge', 'lock', 'drawer', 'shelf',
    'தச்சு', 'கதவு', 'ಬಡಗಿ', 'ಬಾಗಿಲು', 'बढ़ई', 'दरवाजा'
  ],
  'Painting & Decor': [
    'paint', 'wall', 'colour', 'color', 'whitewash', 'putty', 'polish',
    'damp',
    'பெயிண்ட்', 'வர்ணம்', 'ಬಣ್ಣ', 'पेंट'
  ],
  'Tech & Wi-Fi': [
    'wifi', 'wi-fi', 'internet', 'router', 'modem', 'broadband', 'network',
    'laptop', 'computer', 'printer', 'cctv', 'camera', 'set top', 'dth',
    'வைஃபை', 'இணையம்', 'ವೈಫೈ', 'ಇಂಟರ್ನೆಟ್', 'वाईफाई', 'इंटरनेट'
  ],
  'Elder & Pets': [
    'elder', 'elderly', 'old age', 'grandfather', 'grandmother', 'caretaker',
    'companion', 'attendant', 'pet', 'dog', 'cat', 'puppy', 'groom',
    'முதியோர்', 'நாய்', 'ಹಿರಿಯ', 'ನಾಯಿ', 'बुजुर्ग', 'कुत्ता'
  ]
};

// Short words that would match inside unrelated words ("ant" in
// "want", "rat" in "rate") only count as whole words
const WHOLE_WORD_ONLY = new Set(['ant', 'rat', 'tap', 'bed', 'fan', 'tv', 'mice', 'pet', 'dog', 'cat', 'dth']);

const countMatches = (text, words) =>
  words.reduce((count, word) => {
    if (WHOLE_WORD_ONLY.has(word)) {
      return count + (new RegExp(`\\b${word}s?\\b`).test(text) ? 1 : 0);
    }

    return count + (text.includes(word) ? 1 : 0);
  }, 0);

/**
 * The service title the request is most likely about, or null.
 * Naming the trade outright ("plumber", "electrician") wins over
 * symptoms that could belong to several ("water" is also in "water
 * heater"), because it's counted alongside them.
 */
// The words worth boosting when a clip is transcribed by the server.
// Taken from the lists above so boosting and matching can never drift
// apart. The speech service only takes the first 50, so they are dealt out
// one service at a time: every service gets its share. Words in a script
// the speaker isn't using would only waste places.
const SCRIPTS = { en: /^[a-z-]+$/, ta: /^[a-z\u0B80-\u0BFF-]+$/, kn: /^[a-z\u0C80-\u0CFF-]+$/ };

export const boostWords = (language = 'en') => {
  const script = SCRIPTS[language] || SCRIPTS.en;
  const isLatin = (word) => /^[a-z]/.test(word);

  // The speaker's own script first, then English loan words
  const lists = Object.values(SERVICE_KEYWORDS).map((words) =>
    words
      .map((word) => word.trim())
      .filter((word) => script.test(word))
      .sort((a, b) => isLatin(a) - isLatin(b))
  );

  const dealt = [];

  for (let i = 0; i < Math.max(...lists.map((list) => list.length)); i += 1) {
    lists.forEach((list) => list[i] && dealt.push(list[i]));
  }

  return Array.from(new Set(dealt));
};


export const detectService = (spokenText) => {
  const text = ` ${String(spokenText || '').toLowerCase()} `;

  let best = null;
  let bestScore = 0;

  for (const [service, words] of Object.entries(SERVICE_KEYWORDS)) {
    const score = countMatches(text, words);

    if (score > bestScore) {
      best = service;
      bestScore = score;
    }
  }

  return best;
};
