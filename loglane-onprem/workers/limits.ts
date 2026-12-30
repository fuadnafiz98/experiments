/** A rate limiter in this worker's memory. Cloudflare's own is a network service, because it counts across many workers. */
export function rateLimiter(limit: number, periodMs = 60_000) {
  let started = 0;
  let counts = new Map<string, number>();
  return {
    async limit({ key }: { key: string }): Promise<{ success: boolean }> {
      const now = Date.now();
      if (now - started >= periodMs) {
        started = now;
        counts = new Map();
      }
      const count = (counts.get(key) ?? 0) + 1;
      counts.set(key, count);
      return { success: count <= limit };
    },
  };
}
