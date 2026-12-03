const TELEGRAM_TIMEOUT_MS = 5000;

export type PageStatus = 'sent' | 'failed' | 'skipped';

export type TelegramSender = (chatId: string, text: string) => Promise<PageStatus>;

/**
 * Creates a Telegram Bot API message sender using `fetch` with a 5 s timeout.
 * Never logs or exposes the bot token. Returns `'skipped'` when token is empty.
 */
export function createTelegramSender(
  botToken: string | undefined = process.env.TELEGRAM_BOT_TOKEN,
  apiBaseUrl = 'https://api.telegram.org',
): TelegramSender {
  const token = (botToken ?? '').trim();
  const base = apiBaseUrl.replace(/\/+$/, '');

  return async (chatId: string, text: string): Promise<PageStatus> => {
    if (!token || !chatId.trim()) {
      return 'skipped';
    }

    try {
      const res = await fetch(`${base}/bot${token}/sendMessage`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ chat_id: chatId, text }),
        signal: AbortSignal.timeout(TELEGRAM_TIMEOUT_MS),
      });
      if (!res.ok) {
        console.error('[Paging] Telegram send failed for chat %s: HTTP %d', chatId, res.status);
        return 'failed';
      }
      return 'sent';
    } catch (err) {
      const safeMessage = (err as Error).message.replaceAll(token, '[REDACTED]');
      console.error('[Paging] Telegram send error for chat %s: %s', chatId, safeMessage);
      return 'failed';
    }
  };
}
