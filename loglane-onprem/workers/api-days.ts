const DAY_MS = 24 * 60 * 60 * 1000;

/** Loglane's charts leave out what is older than the retention. While old days are restored, they must reach those too. */
export function chartDays(retentionDays: string, restoredFrom: string | undefined, now: number): string {
  if (!restoredFrom) return retentionDays;
  return String(Math.max(Number(retentionDays), Math.ceil((now - Date.parse(restoredFrom)) / DAY_MS) + 2));
}
