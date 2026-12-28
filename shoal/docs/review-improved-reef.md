# Security review of the move onto the improved Reef (commit 643c299)

Independent review. Findings are open unless a later commit says otherwise.

Security review of `git diff dc7ad08 643c299 -- shoal/apps/web`: no way found for a non-administrator or outsider to read hidden content, plans or namespace names. Five defects, all low or medium, worst first. Paths are relative to `shoal/apps/web`.

1. **Medium (defence in depth) — word counts are no longer checked row by row.** `lib/search.ts:567-573` (countFacets), `:804-806` (total beyond 10,000), `:866-869` (countMessages) and `:486-493` (countThreads), with `lib/scoped.ts:180`. With a newer Reef these counts come from Reef's groups under the `ContainsAnyToken` condition, and the second check can only test a group's channel label. Before, they were built from matches whose channel, author, month and kind came from the app database. So a row the index holds under a readable channel while the app has it in a hidden one, with no queue job waiting, is now counted per word. Counts without a text already had this limit.

2. **Medium (test gap) — the newer path is never tested against an index that ignores the filter.** `fromIndex: true` of the fake Reef is used only in `lib/newer-reef.test.ts`; `lib/writes-second-check.test.ts:36` and the hidden-rows tests run the released path. I ran a throwaway script against the fake Reef as a non-administrator, with hidden rows and groups returned:
   - Covered: list by time, one per thread, channel choice, phrase, text relevance, two words, and `countMessages` by all five groupings.
   - Result: nothing hidden came back, every query carried the channel filter, and no `paths`, `plans` or scan count appeared.
   - The script is not in the repository, at `scratch/newer-second-check.test.mts`.

3. **Low — one content query bypasses `scoped.ts`.** `lib/capabilities.ts:37-43` (`knowsMaxDistance`) sends `{ rank_by: ["id","asc"], limit: 1, max_distance: 1 }` by `fetch` to the first `shoal-` namespace with no channel filter. The answer is only matched against a regular expression and dropped, so nothing reaches a person, but it breaks the rule that every content query goes through `scoped.ts`.

4. **Low (test gap) — administrator-only actions are tested with one kind only.** `lib/writes-routes.test.ts:59` tries the operations route as a non-administrator with `rebuild` alone; `export`, `incremental` and `backup` are not tried. `/api/index/status` (which now carries Reef's recall metrics) and `/api/search/warm` are not in any 401/403 test, and `scripts/e2e-writes.mjs:152` lists neither. The gate itself is correct: `requireAdministrator` runs before the body is read in `app/api/index/operations/route.ts:13-14` and `app/api/index/explain/route.ts:7`.

5. **Low — unsafe default for who sees Reef's work.** `lib/reef.ts:95`: `showsWork = person?.showsWork !== false`, so a call without a person is treated as an administrator's for `paths` and the scan count. Today every query passes a person (`lib/scoped.ts:66`) and writes carry no plan header, so nothing leaks.

**Checked and found in order**
- **(1) Scoped queries:** the single word condition, grouped counts, per-thread counts and server-side paging all go through `scopedQuery` with the filter and second check. Every grouping includes `channel_id`.
- **(2) Plans:** only `explainSearch` sets `explains`, and it sits behind `requireAdministrator`. Request schemas drop unknown keys, so `matching`, `onlyClose` and `explains` cannot come from a request. The improved Reef's plan text (`plan.py` `describe`, in `reef`) holds path, document count and operator names, no filter values.
- **(3) Capability probe:** it depends only on the process environment and Reef's own `/metrics` and query answer, nothing from a request. No capability removes a filter.
- **(3) `SHOAL_REEF_FEATURES=released`:** from reading the diff it sends the same requests as before. The differences are the order of the `reef` call list (`sideBySide`), one `/metrics` request on the status page, and where the local Reef folder is looked for.
- **(4) Warm hint:** it runs only after a successful sign-in (`app/api/session/route.ts:28-29`) or with a session and same-site check (`app/api/search/warm/route.ts`). It is not awaited, answers `{}`, and errors go to the server log only.
- **(5) Export and backups:** `lib/backups.ts` writes under `SHOAL_BACKUPS` or beside the database. Names come from the clock, from `index_namespaces` (app-generated) and from Reef's output matched without path separators (`:95`). Folders are 0700 and export files 0600.

**Not checked**
- The full test suite and the e2e scripts.
- The real improved Reef; I used only the fake one.
- Encrypted parts (`lib/parts.ts`) with the new text conditions.
- The pages under `components/` (whether the panel is hidden there).
- Timing side channels; `clientMs` and `serverMs` still go to non-administrators as before.
- A Reef downgrade without a connection error, where the capability cache would stay stale.
- Symlink attacks on the backup folder by another local user.
- Reef's own code beyond `plan.py` `describe` and the metric names.
- The eval folders, which I did not open.

Log: `.agent/next-reef-review.md`. No repository files were edited apart from the log.
