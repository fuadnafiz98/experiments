/**
 * Translation cache: an in-memory map in front of IndexedDB. Keys are the target language, the
 * reader's instructions and the source text, so a phrase translated once (a menu item, a cookie
 * banner) is instant on every later page. Short text such as "Konto" or "Abmelden" depends on the
 * site, so it is also keyed by host.
 *
 * Each site also keeps a list of its recent short translations, which a page loads when it starts
 * so menus and tooltips seen on an earlier visit appear without a round trip. The most recently
 * visited pages keep all their translations in one record too, so a page seen before is translated
 * in one read, before it is shown.
 */

const DB_NAME = "translations"
const STORE = "segments"
const SITES = "sites"
const MEMORY_LIMIT = 20_000
const SHORT_TEXT = 40
const SITE_LIMIT = 1500
const PAGES = "pages"
/** Pages that keep a record of their own, and translations kept per page. */
const PAGE_LIMIT = 300
const PAGE_ENTRIES = 5000
/** The key in PAGES under which the page keys are kept, least recently used first. */
const PAGE_ORDER = "\u0000order"

const memory = new Map<string, string>()
let dbPromise: Promise<IDBDatabase> | null = null

function open(): Promise<IDBDatabase> {
  dbPromise ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 3)
    request.onupgradeneeded = () => {
      const db = request.result
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE)
      if (!db.objectStoreNames.contains(SITES)) db.createObjectStore(SITES)
      if (!db.objectStoreNames.contains(PAGES)) db.createObjectStore(PAGES)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
  return dbPromise
}

/** Stands in for the reader's instructions in keys of translations made by Chrome's translator. */
export const ON_DEVICE = "\u0000on-device"

export function cacheKey(targetLanguage: string, instructions: string, host: string, source: string): string {
  const site = source.length < SHORT_TEXT ? host : ""
  return [targetLanguage, hash(instructions), site, source].join("\u0001")
}

function hash(text: string): string {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193)
  return (h >>> 0).toString(36)
}

function siteKey(targetLanguage: string, instructions: string, host: string): string {
  return [targetLanguage, hash(instructions), host].join("\u0001")
}

const siteMemory = new Map<string, Map<string, string>>()
const dirtySites = new Set<string>()
const pageMemory = new Map<string, Map<string, string>>()
const dirtyPages = new Set<string>()
let pageOrder: Promise<string[]> | null = null

function read(storeName: string, key: string): Promise<unknown> {
  return open().then(
    (db) =>
      new Promise((resolve, reject) => {
        const request = db.transaction(storeName, "readonly").objectStore(storeName).get(key)
        request.onsuccess = () => resolve(request.result)
        request.onerror = () => reject(request.error)
      }),
  )
}

async function entriesOf(storeName: string, cache: Map<string, Map<string, string>>, key: string): Promise<Map<string, string>> {
  let entries = cache.get(key)
  if (entries) return entries
  entries = new Map()
  try {
    const stored = await read(storeName, key)
    if (Array.isArray(stored)) entries = new Map(stored as [string, string][])
  } catch {
    // Start empty.
  }
  // Another read may have finished first.
  entries = cache.get(key) ?? entries
  cache.set(key, entries)
  return entries
}

const siteEntries = (key: string) => entriesOf(SITES, siteMemory, key)

function pageKey(targetLanguage: string, instructions: string, url: string): string {
  return [targetLanguage, hash(instructions), url].join("\u0001")
}

/** Every translation saved for a page, for the page to apply as soon as it is read. */
export async function pageTranslations(targetLanguage: string, instructions: string, url: string): Promise<[string, string][]> {
  if (!url) return []
  return [...(await entriesOf(PAGES, pageMemory, pageKey(targetLanguage, instructions, url)))]
}

async function rememberForPage(targetLanguage: string, instructions: string, url: string, source: string, value: string) {
  const key = pageKey(targetLanguage, instructions, url)
  const entries = await entriesOf(PAGES, pageMemory, key)
  entries.delete(source)
  entries.set(source, value)
  while (entries.size > PAGE_ENTRIES) entries.delete(entries.keys().next().value!)
  if (!dirtyPages.has(key)) {
    dirtyPages.add(key)
    pageOrder ??= read(PAGES, PAGE_ORDER).then(
      (stored) => (Array.isArray(stored) ? (stored as string[]) : []),
      () => [],
    )
    const order = await pageOrder
    const at = order.indexOf(key)
    if (at >= 0) order.splice(at, 1)
    order.push(key)
  }
  flushTimer ??= setTimeout(() => void flush(), 500)
}

/** Recent short translations for a site, for the page to apply without asking. */
export async function siteTranslations(targetLanguage: string, instructions: string, host: string): Promise<[string, string][]> {
  if (!host) return []
  return [...(await siteEntries(siteKey(targetLanguage, instructions, host)))]
}

async function rememberForSite(targetLanguage: string, instructions: string, host: string, source: string, value: string) {
  if (!host || source.length > 120) return
  const key = siteKey(targetLanguage, instructions, host)
  const entries = await siteEntries(key)
  entries.delete(source)
  entries.set(source, value)
  while (entries.size > SITE_LIMIT) entries.delete(entries.keys().next().value!)
  dirtySites.add(key)
  flushTimer ??= setTimeout(() => void flush(), 500)
}

function remember(key: string, value: string): void {
  memory.delete(key)
  memory.set(key, value)
  if (memory.size > MEMORY_LIMIT) {
    const oldest = memory.keys().next().value
    if (oldest !== undefined) memory.delete(oldest)
  }
}

export async function getMany(keys: string[]): Promise<(string | undefined)[]> {
  const result: (string | undefined)[] = keys.map((k) => memory.get(k))
  const missing = result.flatMap((v, i) => (v === undefined ? [i] : []))
  if (missing.length === 0) return result
  try {
    const db = await open()
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly")
      const store = tx.objectStore(STORE)
      for (const i of missing) {
        const request = store.get(keys[i]!)
        request.onsuccess = () => {
          if (typeof request.result === "string") {
            result[i] = request.result
            remember(keys[i]!, request.result)
          }
        }
      }
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
  } catch {
    // A cache miss is fine; the text is translated again.
  }
  return result
}

const writes = new Map<string, string>()
let flushTimer: ReturnType<typeof setTimeout> | null = null

export function put(
  targetLanguage: string,
  instructions: string,
  host: string,
  source: string,
  value: string,
  url = "",
): void {
  const key = cacheKey(targetLanguage, instructions, host, source)
  remember(key, value)
  writes.set(key, value)
  flushTimer ??= setTimeout(() => void flush(), 500)
  void rememberForSite(targetLanguage, instructions, host, source, value)
  if (url) void rememberForPage(targetLanguage, instructions, url, source, value)
}

async function flush(): Promise<void> {
  flushTimer = null
  const entries = [...writes]
  writes.clear()
  const sites = [...dirtySites].flatMap((key) => {
    const value = siteMemory.get(key)
    return value ? [[key, [...value]] as const] : []
  })
  dirtySites.clear()
  const pages = [...dirtyPages].flatMap((key) => {
    const value = pageMemory.get(key)
    return value ? [[key, [...value]] as const] : []
  })
  dirtyPages.clear()
  const order = pages.length && pageOrder ? await pageOrder : null
  const dropped = order ? order.splice(0, Math.max(0, order.length - PAGE_LIMIT)) : []
  for (const key of dropped) pageMemory.delete(key)
  try {
    const db = await open()
    const tx = db.transaction([STORE, SITES, PAGES], "readwrite")
    const store = tx.objectStore(STORE)
    for (const [key, value] of entries) store.put(value, key)
    for (const [key, value] of sites) tx.objectStore(SITES).put(value, key)
    for (const [key, value] of pages) if (!dropped.includes(key)) tx.objectStore(PAGES).put(value, key)
    for (const key of dropped) tx.objectStore(PAGES).delete(key)
    if (order) tx.objectStore(PAGES).put(order, PAGE_ORDER)
  } catch {
    // Not saved; it stays in memory for this session.
  }
}

export async function clear(): Promise<void> {
  memory.clear()
  writes.clear()
  siteMemory.clear()
  dirtySites.clear()
  pageMemory.clear()
  dirtyPages.clear()
  pageOrder = null
  const db = await open()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction([STORE, SITES, PAGES], "readwrite")
    tx.objectStore(STORE).clear()
    tx.objectStore(SITES).clear()
    tx.objectStore(PAGES).clear()
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}
