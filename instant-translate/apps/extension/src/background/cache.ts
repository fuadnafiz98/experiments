/**
 * Translation cache: an in-memory map in front of IndexedDB. Keys are the target language plus
 * the source text, so a phrase translated once (a menu item, a cookie banner) is instant on every
 * later page.
 */

const DB_NAME = "translations"
const STORE = "segments"
const MEMORY_LIMIT = 20_000

const memory = new Map<string, string>()
let dbPromise: Promise<IDBDatabase> | null = null

function open(): Promise<IDBDatabase> {
  dbPromise ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1)
    request.onupgradeneeded = () => request.result.createObjectStore(STORE)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
  return dbPromise
}

export function cacheKey(targetLanguage: string, source: string): string {
  return `${targetLanguage}\u0001${source}`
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

export function put(key: string, value: string): void {
  remember(key, value)
  writes.set(key, value)
  flushTimer ??= setTimeout(() => void flush(), 500)
}

async function flush(): Promise<void> {
  flushTimer = null
  const entries = [...writes]
  writes.clear()
  try {
    const db = await open()
    const tx = db.transaction(STORE, "readwrite")
    const store = tx.objectStore(STORE)
    for (const [key, value] of entries) store.put(value, key)
  } catch {
    // Not saved; it stays in memory for this session.
  }
}

export async function clear(): Promise<void> {
  memory.clear()
  writes.clear()
  const db = await open()
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite")
    tx.objectStore(STORE).clear()
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}
