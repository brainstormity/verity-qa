import { expect, type Page, type TestInfo } from '@playwright/test';
import { aiEnabled, claudeJson } from '../../lib/ai/anthropic.ts';

export interface AiVerdict {
  pass: boolean;
  confidence: number;
  reasoning: string;
}

/**
 * AI assertion: asks a vision model whether a screenshot satisfies a plain-English claim.
 *
 * Useful for checks that are hard to express with selectors (layout meaning,
 * "does this look like an error state?", copy tone) and for apps where DOM
 * access is limited (canvas, maps, PDFs). The verdict and reasoning are attached
 * to the report so a human can audit every AI decision.
 */
export async function expectAI(page: Page, testInfo: TestInfo, claim: string, minConfidence = 0.7): Promise<AiVerdict> {
  if (!aiEnabled()) throw new Error('expectAI needs ANTHROPIC_API_KEY');
  const shot = await page.screenshot({ fullPage: true });
  await testInfo.attach('ai-input.png', { body: shot, contentType: 'image/png' });
  const { data, usage, model } = await claudeJson<AiVerdict>({
    system:
      'You are a meticulous QA engineer verifying a web page screenshot. Judge only what is visible. ' +
      'If the claim cannot be verified from the image, the claim fails.',
    prompt:
      `Claim to verify: "${claim}"\n\n` +
      'Return {"pass": boolean, "confidence": number between 0 and 1, "reasoning": "one or two sentences citing what you see"}.',
    images: [{ mediaType: 'image/png', base64: shot.toString('base64') }],
    maxTokens: 400,
  });
  await testInfo.attach('ai-verdict.json', {
    body: JSON.stringify({ claim, ...data, model, usage }, null, 2),
    contentType: 'application/json',
  });
  testInfo.annotations.push({ type: 'ai-verdict', description: `${data.pass ? 'PASS' : 'FAIL'} (${data.confidence}): ${data.reasoning}` });
  expect(data.pass && data.confidence >= minConfidence, `AI check failed: ${data.reasoning}`).toBe(true);
  return data;
}
