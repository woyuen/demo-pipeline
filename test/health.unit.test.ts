import { describe, expect, it } from 'vitest'
import { healthBody } from '../src/health.js'

describe('healthBody', () => {
  it('returns {"status":"ok"} when the service is ready', () => {
    expect(healthBody(true)).toEqual({ status: 'ok' })
  })

  it('returns {"status":"unavailable"} when the service is not ready', () => {
    expect(healthBody(false)).toEqual({ status: 'unavailable' })
  })
})
