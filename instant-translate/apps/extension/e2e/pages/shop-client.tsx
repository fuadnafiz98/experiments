/* @jsxRuntime automatic */
import { hydrateRoot } from "react-dom/client"
import { makeProducts, Shop } from "./shop"

declare global {
  interface Window {
    recoverableErrors: string[]
    hydratedAt: number
  }
}

window.recoverableErrors = []
hydrateRoot(document.getElementById("root")!, <Shop initial={makeProducts(0, 96)} />, {
  onRecoverableError: (error) => window.recoverableErrors.push(String((error as Error)?.message ?? error)),
})
requestAnimationFrame(() => (window.hydratedAt = performance.now()))
