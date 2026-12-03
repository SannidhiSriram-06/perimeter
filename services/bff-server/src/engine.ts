/** Headers for calls to the correlation engine. The token must match the engine's PERIMETER_ENGINE_TOKEN. */
export const engineHeaders = (token?: string): Record<string, string> => ({
  'content-type': 'application/json',
  ...(token ? { authorization: `Bearer ${token}` } : {}),
});
