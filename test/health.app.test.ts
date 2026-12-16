import request from 'supertest'
import { afterEach, describe, expect, it } from 'vitest'
import { createTestApp, type TestApp } from './support/testapp.js'

describe('GET /health', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('returns 200 and an ok body when the readiness provider reports ready', async () => {
    t = createTestApp()
    const res = await request(t.app).get('/health')
    expect(res.status).toBe(200)
    expect(res.headers['content-type']).toContain('application/json')
    expect(res.body).toEqual({ status: 'ok' })
  })

  it('returns 503 and an unavailable body when the readiness provider reports not ready', async () => {
    t = createTestApp({ readiness: () => false })
    const res = await request(t.app).get('/health')
    expect(res.status).toBe(503)
    expect(res.headers['content-type']).toContain('application/json')
    expect(res.body).toEqual({ status: 'unavailable' })
  })

  it('exposes exactly one body key with no configuration leakage', async () => {
    t = createTestApp()
    const res = await request(t.app).get('/health')
    expect(Object.keys(res.body)).toEqual(['status'])
  })

  it('answers anonymous probes and flips with the readiness provider', async () => {
    let ready = false
    t = createTestApp({ readiness: () => ready })
    const notReady = await request(t.app).get('/health')
    expect(notReady.status).toBe(503)
    ready = true
    const readyNow = await request(t.app).get('/health')
    expect(readyNow.status).toBe(200)
  })

  it('runs in-process without opening a listener', () => {
    t = createTestApp()
    expect(
      (t.app as unknown as { listening?: unknown }).listening,
    ).toBeUndefined()
  })
})
