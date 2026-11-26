/**
 * Body of the `GET /health` response, produced by a pure function of readiness
 * so the contract is unit-testable without HTTP (design D5).
 */
export function healthBody(ready: boolean): { status: 'ok' | 'unavailable' } {
  return ready ? { status: 'ok' } : { status: 'unavailable' }
}
