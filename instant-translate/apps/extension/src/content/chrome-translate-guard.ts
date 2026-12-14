/**
 * Keeps Chrome's own page translation (Google Translate) off a page this extension translates.
 * Both would rewrite the same text, and Chrome's wraps text in new elements, which breaks web apps.
 * Chrome skips pages whose root says translate="no" or that carry <meta name="google"
 * content="notranslate">; both are marked as this extension's, so the page's own markers are kept.
 */

/** Marks the translate="no" and the meta element this extension added. */
export const OWN_NO_TRANSLATE = "data-instant-translate"

export function claimPage(): void {
  const root = document.documentElement
  if (!root) return
  if (!root.hasAttribute("translate")) {
    root.setAttribute(OWN_NO_TRANSLATE, "")
    root.setAttribute("translate", "no")
  }
  const head = document.head
  if (head && !head.querySelector(`meta[name="google"][${OWN_NO_TRANSLATE}]`)) {
    const meta = document.createElement("meta")
    meta.name = "google"
    meta.content = "notranslate"
    meta.setAttribute(OWN_NO_TRANSLATE, "")
    head.prepend(meta)
  }
}

export function releasePage(): void {
  const root = document.documentElement
  if (!root) return
  if (root.hasAttribute(OWN_NO_TRANSLATE)) {
    root.removeAttribute(OWN_NO_TRANSLATE)
    if (root.getAttribute("translate") === "no") root.removeAttribute("translate")
  }
  document.querySelector(`meta[name="google"][${OWN_NO_TRANSLATE}]`)?.remove()
}

/** Chrome's own translator marks the page root once it has translated the page. */
export function googleTranslated(): boolean {
  const classes = document.documentElement?.classList
  return !!classes && (classes.contains("translated-ltr") || classes.contains("translated-rtl"))
}
