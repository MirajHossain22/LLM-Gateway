"""Tiny async load generator. Usage: python scripts/load_test.py --requests 300 --concurrency 20 --model demo"""
import argparse
import asyncio
import collections
import os
import statistics
import time

import httpx


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.getenv("BASE", "http://localhost:8000"))
    ap.add_argument("--key", default=os.getenv("KEY", "sk-gw-platform-demo"))
    ap.add_argument("--model", default="demo")
    ap.add_argument("--requests", type=int, default=200)
    ap.add_argument("--concurrency", type=int, default=10)
    args = ap.parse_args()

    status = collections.Counter()
    providers = collections.Counter()
    latencies: list[float] = []
    sem = asyncio.Semaphore(args.concurrency)

    async with httpx.AsyncClient(base_url=args.base, timeout=60) as client:

        async def one(i: int) -> None:
            async with sem:
                t0 = time.perf_counter()
                r = await client.post(
                    "/v1/chat/completions",
                    headers={"Authorization": f"Bearer {args.key}"},
                    json={"model": args.model, "messages": [{"role": "user", "content": f"request {i}"}]},
                )
                latencies.append(time.perf_counter() - t0)
                status[r.status_code] += 1
                providers[r.headers.get("x-gateway-provider", "-")] += 1

        t0 = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(args.requests)))
        wall = time.perf_counter() - t0

    latencies.sort()
    print(f"{args.requests} requests in {wall:.2f}s ({args.requests / wall:.1f} req/s)")
    print("status codes:", dict(status))
    print("served by:   ", dict(providers))
    print(f"latency p50={statistics.median(latencies)*1000:.0f}ms  p95={latencies[int(len(latencies)*0.95)-1]*1000:.0f}ms")


if __name__ == "__main__":
    asyncio.run(main())
