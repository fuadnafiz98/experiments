/**
 * Runs before the page is built, on sites this extension translates automatically, and keeps
 * Chrome's own page translation off them, so Chrome's "Always translate" setting can stay on for
 * every other site. The main content script takes over once the page is read, and lets Chrome's
 * translation back if it doesn't translate the page after all.
 */
import { primaryTag } from "../shared/languages"
import { getSettings, hostOf } from "../shared/settings"
import { claimPage } from "./chrome-translate-guard"

function topUrl(): string {
  try {
    return window.top?.location.href ?? location.href
  } catch {
    return document.referrer || location.href
  }
}

/** Calls back once the parser has made the element `ready` reports. */
function when(ready: () => boolean, then: () => void): void {
  if (ready()) return then()
  const watch = new MutationObserver(() => {
    if (!ready()) return
    watch.disconnect()
    then()
  })
  watch.observe(document, { childList: true, subtree: true })
}

void getSettings().then((settings) => {
  if (!settings.keepChromeTranslateOff) return
  const host = hostOf(topUrl())
  if (!host || settings.neverTranslate.includes(host)) return
  const always = settings.alwaysTranslate.includes(host)
  if (!always && settings.autoTranslate !== "foreign") return
  when(
    () => !!document.head,
    () => {
      // "Every page that isn't in English": only pages that declare another language are claimed
      // this early; the rest wait for the main script to detect the language.
      const declared = primaryTag(document.documentElement.lang)
      if (always || (declared && declared !== settings.targetLanguage)) claimPage()
    },
  )
})
