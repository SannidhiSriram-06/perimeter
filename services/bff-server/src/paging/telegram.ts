const ATTEMPTS = 3;
const TIMEOUT_MS = 5000;

/** Telegram chat IDs are integers (negative for groups). The seed data's `chat_101` placeholders are not. */
export const isChatId = (value: string | null | undefined): value is string => /^-?\d{1,20}$/.test(value ?? '');

export interface TelegramTarget {
  botToken: string;
  apiUrl?: string;
  retryDelayMs?: number;
}

/**
 * Sends one message. Retries network errors, rate limits and server errors; returns false when it could not be
 * delivered. The bot token is part of the URL, so the URL is never logged.
 */
export async function sendTelegram(
  { botToken, apiUrl = 'https://api.telegram.org', retryDelayMs = 1000 }: TelegramTarget,
  chatId: string,
  text: string,
): Promise<boolean> {
  let problem = '';
  for (let attempt = 1; attempt <= ATTEMPTS; attempt++) {
    try {
      const res = await fetch(`${apiUrl}/bot${botToken}/sendMessage`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ chat_id: chatId, text }),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (res.ok) return true;
      problem = `Telegram answered ${res.status}`;
      if (res.status !== 429 && res.status < 500) break; // a wrong chat id or token will not fix itself
    } catch (err) {
      problem = (err as Error).name;
    }
    if (attempt < ATTEMPTS) await new Promise((resolve) => setTimeout(resolve, retryDelayMs * attempt));
  }
  console.error('[Paging] Telegram delivery failed: %s', problem);
  return false;
}
