export type Provider = { kind: string; available: boolean; circuit: string }
export type Team = {
  usage: { daily_usd: number; monthly_usd: number } | null
  budget: { daily_usd: number | null; monthly_usd: number | null }
  rate_limit: { requests_per_minute: number; burst: number | null }
}
export type Status = { providers: Record<string, Provider>; teams: Record<string, Team> }
export type ModelList = { data: { id: string }[] }

export async function request(path: string, key = '', init: RequestInit = {}) {
  const response = await fetch(path, {
    ...init, cache: 'no-store', signal: init.signal ?? AbortSignal.timeout(15000),
    headers: { ...(key ? { Authorization: `Bearer ${key}` } : {}), ...init.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const message = body?.error?.message ?? `Request failed (${response.status}).`
    throw new Error(`${message}${response.status === 429 ? ` Retry after ${response.headers.get('retry-after') ?? 'a few'} seconds.` : ''}`)
  }
  return response
}

export const money = (value: number) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 3 }).format(value)
export const number = (value: number) => new Intl.NumberFormat('en-US').format(value)
