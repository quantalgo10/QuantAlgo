import { lazy } from 'react'

const CHUNK_RELOAD_KEY = 'qa_chunk_reload'

function isChunkLoadError(err) {
  const msg = String(err?.message || err || '')
  return /Failed to fetch dynamically imported module|Loading chunk [\d]+ failed|Importing a module script failed|error loading dynamically imported module/i.test(
    msg
  )
}

/**
 * lazy() wrapper: after a FE deploy, open tabs still request old hashed chunks (404).
 * Reload once so the browser picks up the new index.html asset map.
 */
export function lazyWithReload(factory) {
  return lazy(() =>
    factory().catch((err) => {
      if (typeof window !== 'undefined' && isChunkLoadError(err)) {
        const already = sessionStorage.getItem(CHUNK_RELOAD_KEY)
        if (!already) {
          sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()))
          window.location.reload()
          return new Promise(() => {})
        }
        sessionStorage.removeItem(CHUNK_RELOAD_KEY)
      }
      throw err
    })
  )
}

export function clearChunkReloadFlag() {
  try {
    sessionStorage.removeItem(CHUNK_RELOAD_KEY)
  } catch {
    /* ignore */
  }
}

export { isChunkLoadError, CHUNK_RELOAD_KEY }
