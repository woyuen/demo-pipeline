import request from 'supertest'
import { describe, expect, it } from 'vitest'
import { createApp } from '../src/app.js'

describe('GET /health', () => {
  it('returns 200 and an ok body when the readiness provider reports ready', async () => {
    const app = createApp({ readiness: () => true })
    const res = await request(app).get('/health')
    expect(res.status).toBe(200)
    expect(res.headers['content-type']).toContain('application/json')
    expect(res.body).toEqual({ status: 'ok' })
  })

  it('returns 503 and an unavailable body when the readiness provider reports not ready', async () => {
    const app = createApp({ readiness: () => false })
    const res = await request(app).get('/health')
    expect(res.status).toBe(503)
    expect(res.headers['content-type']).toContain('application/json')
    expect(res.body).toEqual({ status: 'unavailable' })
  })

  it('exposes exactly one body key with no configuration leakage', async () => {
    const app = createApp({ readiness: () => true })
    const res = await request(app).get('/health')
    expect(Object.keys(res.body)).toEqual(['status'])
  })

  it('answers anonymous probes and flips with the readiness provider', async () => {
    let ready = false
    const app = createApp({ readiness: () => ready })
    const notReady = await request(app).get('/health')
    expect(notReady.status).toBe(503)
    ready = true
    const readyNow = await request(app).get('/health')
    expect(readyNow.status).toBe(200)
  })

  it('runs in-process without opening a listener', () => {
    const app = createApp({ readiness: () => true })
    expect(
      (app as unknown as { listening?: unknown }).listening,
    ).toBeUndefined()
  })
})
