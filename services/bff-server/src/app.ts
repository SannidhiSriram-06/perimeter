import express, { NextFunction, Request, Response } from 'express';
import cors from 'cors';
import { Pool } from 'pg';
import { authRouter } from './auth/routes';
import { requireAuth } from './auth/middleware';
import { teamsRouter } from './teams/routes';
import { incidentsRouter } from './incidents/routes';
import { servicesRouter } from './services/routes';
import { alertsRouter } from './alerts/routes';
import { evaluationRouter } from './evaluation/routes';
import { createLimiters } from './rateLimit';
import type { PagingOptions } from './paging/page';

export interface AppDeps {
  pool: Pool;
  authSecret: string;
  /** Base URL of the correlation engine, e.g. http://localhost:8000 */
  correlationUrl: string;
  /** Shared secret Alertmanager must send as a bearer token */
  webhookSecret: string;
  /** Browser origins allowed to call the API. Defaults to the Vite dev server. */
  corsOrigins?: string[];
  /** Number of reverse proxies in front of the BFF (so rate limits use the real client IP). 0 means none. */
  trustProxy?: number;
  /** Bearer token for the correlation engine, when it requires one */
  engineToken?: string;
  /** Telegram settings. Without a bot token, pages are recorded as skipped. */
  paging?: Omit<PagingOptions, 'engineToken'>;
}

/** Builds the Express app. Kept separate from server.ts so tests can run it without listening on a port. */
export function createApp({
  pool,
  authSecret,
  correlationUrl,
  webhookSecret,
  corsOrigins = ['http://localhost:5173'],
  trustProxy = 0,
  engineToken,
  paging,
}: AppDeps) {
  const app = express();
  app.disable('x-powered-by');
  if (trustProxy > 0) app.set('trust proxy', trustProxy);
  app.use((req: Request, res: Response, next: NextFunction) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Referrer-Policy', 'no-referrer');
    if (req.secure) {
      res.setHeader('Strict-Transport-Security', 'max-age=31536000; includeSubDomains');
    }
    next();
  });
  app.use(cors({ origin: corsOrigins }));

  app.get('/health', (_req: Request, res: Response) => {
    res.status(200).json({
      status: 'ok',
      timestamp: new Date().toISOString(),
      service: 'perimeter-bff',
    });
  });

  const limiters = createLimiters();
  app.use('/api/v1/alerts', limiters.webhook, alertsRouter(pool, correlationUrl, webhookSecret, { ...paging, engineToken }));
  app.use(express.json());

  app.use('/api/v1/auth', limiters.login, authRouter(pool, authSecret));
  app.use(
    '/api/v1',
    limiters.api,
    requireAuth(pool, authSecret),
    teamsRouter(pool),
    incidentsRouter(pool),
    servicesRouter(pool),
    evaluationRouter()
  );

  // Unknown routes return JSON instead of Express's default HTML page.
  app.use((_req: Request, res: Response) => {
    res.status(404).json({ error: 'Not Found', message: 'Route not found' });
  });

  // Last, so parser errors (bad JSON, oversize bodies) and rejected handlers get clean JSON instead of stack traces or HTML.
  app.use((err: Error & { status?: number; type?: string }, _req: Request, res: Response, _next: NextFunction) => {
    if (err.type === 'entity.parse.failed') {
      res.status(400).json({ error: 'Bad Request', message: 'Invalid JSON payload' });
      return;
    }
    if (err.type === 'entity.too.large' || err.status === 413) {
      res.status(413).json({ error: 'Payload Too Large', message: 'Request body exceeds size limit' });
      return;
    }
    const status = err.status && err.status >= 400 && err.status < 500 ? err.status : 500;
    if (status === 500) console.error('Unhandled error:', err.message);
    res.status(status).json({
      error: status === 500 ? 'Internal Server Error' : 'Bad Request',
      message: status === 500 ? 'Internal Server Error' : err.message,
    });
  });

  return app;
}
