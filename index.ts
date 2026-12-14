// AI SDK + Vercel AI Gateway example.
// A plain "provider/model" string is sent through the AI Gateway, which
// authenticates with AI_GATEWAY_API_KEY (kept in .env.local).
//
//   node --env-file=.env.local index.ts
import { generateText } from 'ai';

const { text } = await generateText({
  model: 'google/gemini-2.5-flash-lite',
  prompt: 'Invent a brand-new holiday and describe its traditions.',
});

console.log(text);
