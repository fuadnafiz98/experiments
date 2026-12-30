export const DAILY_CRON = "17 4 * * *";

/** Milliseconds until the next 04:17 UTC, when DAILY_CRON is due. */
export function untilDaily(now: Date): number {
  const next = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 4, 17);
  return next > now.getTime() ? next - now.getTime() : next + 24 * 60 * 60 * 1000 - now.getTime();
}
