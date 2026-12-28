import { test, expect, mock } from 'claude-code/testing'
import type { Engine, MockClock } from 'claude-code/testing'
import type { On, TurnStepResult } from 'claude-code'

function world(on: On, failStore = false) {
  const clock = mock.clock(on, { now: 0 })
  const saved: Record<string, unknown> = {}
  const w = { tokens: 98, delay: 1000 }
  on('store.get', (_$, e) => ({ value: saved[e.key] }))
  on('store.set', (_$, e) => {
    if (failStore) return { deny: 'fixture storage unavailable' }
    saved[e.key] = e.value
    return { value: undefined }
  })
  on('session.id', () => ({ value: 's1' }))
  on('turn.step', async function* (_$, e) {
    yield { kind: 'text', index: 0, text: 'unchanged' }
    await clock.sleep(w.delay)
    const result: TurnStepResult = { turnId: e.turnId, index: e.index, answer: 'unchanged', toolUses: [], stopReason: 'end_turn',
      usage: w.tokens ? { model: e.model, input_tokens: 1, output_tokens: w.tokens, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 } : null }
    yield { kind: 'stop', stopReason: 'end_turn', usage: result.usage }
    return result
  })
  return { clock, saved, w }
}
async function step($: Engine, clock: MockClock, delay: number, agentId?: string) {
  const stream = $.turn.step({ turnId: 't', index: 0, model: 'claude-opus-5-5', effort: 'high', messageCount: 1, agentId })
  const drained = (async () => { while (true) { const i = await stream.next(); if (i.done) return i.value } })()
  await clock.settle()
  await clock.advance(delay)
  return drained
}

test('sums the main agent and leaves the answer alone', async ($, on) => {
  const { clock, saved, w } = world(on)
  expect((await step($, clock, 1000)).answer).toBe('unchanged')
  w.tokens = 2; w.delay = 2000
  await step($, clock, 2000)
  expect(saved['tps:s1']).toEqual({ outputTokens: 100, elapsedMs: 3000 })
})
test('subagents and answers without usage do not count', async ($, on) => {
  const { clock, saved, w } = world(on)
  await step($, clock, 1000, 'a1')
  w.tokens = 0
  await step($, clock, 1000)
  expect(saved['tps:s1']).toBeUndefined()
})
test('a store that refuses does not disturb the answer', async ($, on) => {
  const { clock } = world(on, true)
  expect((await step($, clock, 1000)).answer).toBe('unchanged')
})
