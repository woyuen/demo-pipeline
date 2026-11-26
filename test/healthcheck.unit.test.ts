import { describe, expect, it } from 'vitest'
import { runHealthcheck } from '../src/healthcheck.js'

describe('runHealthcheck', () => {
  it('returns exit code 0 when /health answers 200', async () => {
    const lines: string[] = []
    const code = await runHealthcheck({
      port: 3000,
      fetchImpl: async () => ({ status: 200 }),
      out: (line) => lines.push(line),
    })
    expect(code).toBe(0)
    expect(lines).toEqual(['health: ok'])
  })

  it('returns a non-zero exit code when /health answers 503', async () => {
    const lines: string[] = []
    const code = await runHealthcheck({
      port: 3000,
      fetchImpl: async () => ({ status: 503 }),
      out: (line) => lines.push(line),
    })
    expect(code).not.toBe(0)
    expect(lines).toEqual(['health: unavailable'])
  })

  it('returns a non-zero exit code on connection failure', async () => {
    const lines: string[] = []
    const code = await runHealthcheck({
      port: 3000,
      fetchImpl: async () => {
        throw new Error('connect ECONNREFUSED')
      },
      out: (line) => lines.push(line),
    })
    expect(code).not.toBe(0)
    expect(lines).toEqual(['health: unreachable'])
  })

  it('returns a non-zero exit code on an invalid PORT without echoing it', async () => {
    const lines: string[] = []
    const code = await runHealthcheck({
      env: { PORT: 'not-a-port' },
      out: (line) => lines.push(line),
    })
    expect(code).not.toBe(0)
    expect(lines).toEqual(['health: invalid configuration'])
  })

  it('prints status text only and never environment values', async () => {
    const lines: string[] = []
    await runHealthcheck({
      env: {
        PORT: '9911',
        NODE_ENV: 'production',
        JWT_SECRET: 'super-secret-value',
      },
      fetchImpl: async () => ({ status: 503 }),
      out: (line) => lines.push(line),
    })
    const output = lines.join('\n')
    expect(output).not.toContain('9911')
    expect(output).not.toContain('production')
    expect(output).not.toContain('super-secret-value')
  })

  it('defaults the port to 3000 when PORT is unset', async () => {
    let requested = ''
    await runHealthcheck({
      env: {},
      fetchImpl: async (url) => {
        requested = url
        return { status: 200 }
      },
    })
    expect(requested).toBe('http://127.0.0.1:3000/health')
  })
})
