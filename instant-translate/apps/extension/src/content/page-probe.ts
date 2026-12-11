/**
 * Runs in the page's own JavaScript world (the content script can't see page variables) and answers
 * one question: has the page's framework finished taking over the server-rendered HTML?
 *
 * React and Vue "hydrate" server-rendered pages: they walk the existing DOM and expect the text the
 * server sent. Text changed before that point makes React throw the page away and render it again,
 * so the content script holds its writes until this probe reports "ready".
 *
 * Answers an `instant-translate:probe` event on document with an `instant-translate:probe-result`
 * event whose detail is one of:
 * - "hydrating": a React root is still taking over the page;
 * - "not started": the page was rendered on the server by a framework that hasn't started yet;
 * - "ready": nothing to wait for.
 */
const QUERY = "instant-translate:probe"
const RESULT = "instant-translate:probe-result"

/** Globals and elements server-rendering frameworks leave in the page before they start. */
const SERVER_RENDERED_GLOBALS = [
  "__NEXT_DATA__", "__next_f", "__NUXT__", "__PRELOADED_STATE__", "__INITIAL_STATE__", "__APOLLO_STATE__",
  "__remixContext", "__staticRouterHydrationData", "__RELAY_STORE__", "__REDUX_STATE__",
]
const SERVER_RENDERED_ROOTS = "#__next, #__nuxt, #___gatsby, [data-reactroot], [data-server-rendered]"
const ROOT_CANDIDATES = "#root, #app, #__next, #__nuxt, #___gatsby, [data-reactroot], [data-server-rendered], body > div"

type Hydration = "hydrating" | "not started" | "ready"

interface FiberRoot {
  current?: { memoizedState?: { isDehydrated?: boolean } }
}

function state(): Hydration {
  const candidates: object[] = [document, document.documentElement, document.body ?? document.documentElement]
  for (const el of Array.from(document.querySelectorAll(ROOT_CANDIDATES)).slice(0, 40)) candidates.push(el)
  let foundRoot = false
  for (const candidate of candidates) {
    const record = candidate as Record<string, unknown>
    for (const key of Object.keys(record)) {
      if (key.startsWith("__reactContainer$")) {
        foundRoot = true
        const root = (record[key] as { stateNode?: FiberRoot } | null)?.stateNode
        if (root?.current?.memoizedState?.isDehydrated) return "hydrating"
      } else if (key === "_reactRootContainer" || key === "__vue_app__") {
        foundRoot = true
      }
    }
  }
  if (foundRoot) return "ready"
  const page = window as unknown as Record<string, unknown>
  const serverRendered =
    SERVER_RENDERED_GLOBALS.some((name) => page[name] !== undefined) || document.querySelector(SERVER_RENDERED_ROOTS) !== null
  return serverRendered ? "not started" : "ready"
}

document.addEventListener(QUERY, () => {
  let result: Hydration = "ready"
  try {
    result = state()
  } catch {
    // Unusual page objects; don't hold anything back.
  }
  document.dispatchEvent(new CustomEvent(RESULT, { detail: result }))
})
