/**
 * Minimal Anthropic Messages API client shared by the test suite and the dashboard.
 * No SDK dependency: one fetch call, explicit timeouts, and a JSON helper that
 * tolerates fenced code blocks in model output.
 */
export interface ClaudeImage {
  mediaType: 'image/png' | 'image/jpeg';
  base64: string;
}

export interface ClaudeRequest {
  system?: string;
  prompt: string;
  images?: ClaudeImage[];
  maxTokens?: number;
  temperature?: number;
  timeoutMs?: number;
}

export interface ClaudeUsage {
  inputTokens: number;
  outputTokens: number;
}

export const aiModel = () => process.env.AI_MODEL || 'claude-sonnet-5-6';
export const aiEnabled = () => Boolean(process.env.ANTHROPIC_API_KEY);

export class AiUnavailableError extends Error {
  constructor() {
    super('AI is not configured: set ANTHROPIC_API_KEY to enable AI features.');
  }
}

export async function claude(req: ClaudeRequest): Promise<{ text: string; usage: ClaudeUsage; model: string }> {
  const key = process.env.ANTHROPIC_API_KEY;
  if (!key) throw new AiUnavailableError();
  const content: unknown[] = (req.images ?? []).map((img) => ({
    type: 'image',
    source: { type: 'base64', media_type: img.mediaType, data: img.base64 },
  }));
  content.push({ type: 'text', text: req.prompt });
  const res = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: { 'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json' },
    body: JSON.stringify({
      model: aiModel(),
      max_tokens: req.maxTokens ?? 1500,
      // Newer models reject sampling parameters, so temperature is only sent when a caller asks for it.
      ...(req.temperature !== undefined ? { temperature: req.temperature } : {}),
      ...(req.system ? { system: req.system } : {}),
      messages: [{ role: 'user', content }],
    }),
    signal: AbortSignal.timeout(req.timeoutMs ?? 90_000),
  });
  const body = (await res.json().catch(() => ({}))) as {
    content?: { type: string; text?: string }[];
    usage?: { input_tokens: number; output_tokens: number };
    model?: string;
    error?: { message?: string };
  };
  if (!res.ok) throw new Error(`Anthropic API ${res.status}: ${body.error?.message ?? 'request failed'}`);
  const text = (body.content ?? []).filter((c) => c.type === 'text').map((c) => c.text ?? '').join('');
  return {
    text,
    usage: { inputTokens: body.usage?.input_tokens ?? 0, outputTokens: body.usage?.output_tokens ?? 0 },
    model: body.model ?? aiModel(),
  };
}

/** Extracts the first JSON object or array from model text. */
export function parseJsonLoose<T>(text: string): T {
  const fenced = /```(?:json)?\s*([\s\S]*?)```/.exec(text);
  const candidate = fenced ? fenced[1] : text;
  const start = candidate.search(/[[{]/);
  if (start < 0) throw new Error('Model reply contained no JSON.');
  const open = candidate[start];
  const close = open === '{' ? '}' : ']';
  let depth = 0;
  let inString = false;
  for (let i = start; i < candidate.length; i++) {
    const ch = candidate[i];
    if (inString) {
      if (ch === '\\') i++;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') inString = true;
    else if (ch === open) depth++;
    else if (ch === close && --depth === 0) return JSON.parse(candidate.slice(start, i + 1)) as T;
  }
  throw new Error('Model reply contained incomplete JSON.');
}

export async function claudeJson<T>(req: ClaudeRequest): Promise<{ data: T; usage: ClaudeUsage; model: string; raw: string }> {
  const out = await claude({ ...req, prompt: `${req.prompt}\n\nReply with JSON only, no prose.` });
  return { data: parseJsonLoose<T>(out.text), usage: out.usage, model: out.model, raw: out.text };
}
