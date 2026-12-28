// Output speed of the main agent, for the Chibi pane header in the herdr desktop app. Draws nothing.
// The same measure as the statusbar HUD: API-reported output tokens over the time from the first streamed block to
// the stop, summed over the session and kept in the plugin store as `tps:<session id>`, where the collector reads it.
import type { Register } from 'claude-code'

type Totals = { outputTokens: number; elapsedMs: number }
const isTotals = (v: unknown): v is Totals => {
  const t = v as Totals | null
  return !!t && Number.isFinite(t.outputTokens) && t.outputTokens >= 0 && Number.isFinite(t.elapsedMs) && t.elapsedMs >= 0
}

export const register: Register = on => {
  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) return yield* next(e)
    let first: number | undefined, stop: number | undefined
    const now = () => $.clock.now().catch(() => undefined)
    const stream = next(e)
    let item = await stream.next()
    while (!item.done) {
      const kind = item.value.kind
      if (kind === 'text' || kind === 'thinking' || kind === 'input' || kind === 'tool') first ??= await now()
      else if (kind === 'stop') stop = await now()
      yield item.value
      item = await stream.next()
    }
    const result = item.value
    try {
      const tokens = result.usage?.output_tokens ?? 0
      const elapsed = first === undefined || stop === undefined ? 0 : stop - first
      if (tokens > 0 && elapsed > 0) {
        const key = 'tps:' + await $.session.id()
        const old = await $.store.get(key)
        const t = isTotals(old) ? old : { outputTokens: 0, elapsedMs: 0 }
        await $.store.set(key, { outputTokens: t.outputTokens + tokens, elapsedMs: t.elapsedMs + elapsed })
      }
    } catch {} // a speed that cannot be kept must never disturb the answer
    return result
  })
}
