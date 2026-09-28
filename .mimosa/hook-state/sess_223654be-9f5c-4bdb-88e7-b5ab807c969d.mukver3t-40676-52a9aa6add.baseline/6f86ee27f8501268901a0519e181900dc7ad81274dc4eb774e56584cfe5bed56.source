/**
 * submitFeedback.test.ts — TDD tests for submitFeedback API wiring
 *
 * Phase 4a verification: like/dislike buttons must actually call
 * the feedback API (not just show message.success).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { submitFeedback } from '../src/api/chat'

describe('submitFeedback', () => {
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(() => {
    fetchMock = vi.fn()
    global.fetch = fetchMock as any
    // Mock localStorage so client.ts request() doesn't crash on auth
    ;(global as any).localStorage = {
      getItem: vi.fn(() => 'mock-access-token'),
      setItem: vi.fn(),
      removeItem: vi.fn(),
    }
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('POSTs to /api/feedback with message_id and rating', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ received: true }),
    })

    await submitFeedback('msg_123', 'up')

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/feedback')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({
      message_id: 'msg_123',
      rating: 'up',
    })
  })

  it('supports rating=down with optional comment', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ received: true }),
    })

    await submitFeedback('msg_456', 'down', '回答有误')

    const [, init] = fetchMock.mock.calls[0]
    expect(JSON.parse(init.body)).toEqual({
      message_id: 'msg_456',
      rating: 'down',
      comment: '回答有误',
    })
  })

  it('returns { received: true } on 200', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ received: true }),
    })

    const result = await submitFeedback('msg_789', 'up')
    expect(result).toEqual({ received: true })
  })

  it('throws on non-2xx response', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 500,
      json: async () => ({ detail: '服务器错误' }),
    })

    await expect(submitFeedback('msg_err', 'up')).rejects.toThrow('服务器错误')
  })

  it('includes Authorization header (from localStorage token)', async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ received: true }),
    })

    await submitFeedback('msg_auth', 'up')

    const [, init] = fetchMock.mock.calls[0]
    expect(init.headers.Authorization).toBe('Bearer mock-access-token')
  })
})
