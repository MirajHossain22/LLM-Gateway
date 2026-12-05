export type Metrics = {
  requests: number; successful: number; fallbacks: number; rejected: number;
  tokens: number; latencyMs: number | null; providers: Record<string, number>;
}

// Only consume the gateway's known numeric samples; ignore HELP/TYPE and *_created.
export function parseMetrics(text: string): Metrics {
  const out: Metrics = { requests: 0, successful: 0, fallbacks: 0, rejected: 0, tokens: 0, latencyMs: null, providers: {} }
  let duration = 0, count = 0
  for (const line of text.split('\n')) {
    const sample = line.match(/^(llm_gateway_\w+)(?:\{(.*)\})?\s+([\d.eE+-]+)(?:\s|$)/)
    if (!sample) continue
    const [, name, labels = '', raw] = sample
    const value = Number(raw)
    if (!Number.isFinite(value) || value < 0) continue
    if (name === 'llm_gateway_requests_total') {
      out.requests += value
      if (/(?:^|,)status="2\d\d"(?:,|$)/.test(labels)) {
        out.successful += value
        const provider = labels.match(/(?:^|,)provider="([^"\\]*)"(?:,|$)/)?.[1]
        if (provider) out.providers[provider] = (out.providers[provider] ?? 0) + value
      }
    }
    if (name === 'llm_gateway_fallbacks_total') out.fallbacks += value
    if (name === 'llm_gateway_rejected_total') out.rejected += value
    if (name === 'llm_gateway_tokens_total') out.tokens += value
    if (name === 'llm_gateway_request_duration_seconds_sum') duration += value
    if (name === 'llm_gateway_request_duration_seconds_count') count += value
  }
  out.latencyMs = count > 0 ? Math.round(duration / count * 1000) : null
  return out
}
