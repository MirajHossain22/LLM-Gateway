import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseMetrics } from './metrics.ts'

test('aggregates real counters and weighted latency without counting created samples', () => {
  const metrics = parseMetrics(`
# HELP llm_gateway_requests_total Requests
llm_gateway_requests_total{model="demo",provider="mock-a",status="200",team="x"} 3
llm_gateway_requests_total{model="demo",provider="none",status="502",team="x"} 1
llm_gateway_requests_created{provider="mock-a"} 99999
llm_gateway_fallbacks_total{from_provider="mock-a",to_provider="mock-b"} 2
llm_gateway_request_duration_seconds_sum{provider="mock-a"} 0.6
llm_gateway_request_duration_seconds_count{provider="mock-a"} 3
llm_gateway_rejected_total{reason="rate_limited",team="x"} 5
llm_gateway_tokens_total{type="prompt"} 1.2e2
`)
  assert.equal(metrics.requests, 4)
  assert.equal(metrics.successful, 3)
  assert.equal(metrics.latencyMs, 200)
  assert.equal(metrics.fallbacks, 2)
  assert.equal(metrics.rejected, 5)
  assert.equal(metrics.tokens, 120)
  assert.equal(metrics.providers['mock-a'], 3)
})

test('empty counters produce an honest empty state', () => {
  assert.equal(parseMetrics('# no observations').latencyMs, null)
  assert.equal(parseMetrics('').requests, 0)
})
