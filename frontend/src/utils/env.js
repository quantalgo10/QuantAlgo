const inferDefaultApiBase = () => {
  if (typeof window === 'undefined') {
    return 'http://localhost:8000'
  }

  const { protocol, hostname, port } = window.location

  // Production: quantalgo.info uses api.quantalgo.info -- REMOVED to use relative path via Caddy
  // if (hostname === 'quantalgo.info' || hostname.endsWith('.azurestaticapps.net')) {
  //   return 'https://api.quantalgo.info'
  // }

  const scheme = protocol === 'https:' ? 'https' : 'http'

  if (!port) {
    return `${scheme}://${hostname}`
  }

  // Vite dev server ports - redirect to backend on 8000
  if (['5173', '5174', '4173'].includes(port)) {
    return `${scheme}://${hostname}:8000`
  }

  return `${scheme}://${hostname}:${port}`
}

const inferDefaultWsBase = () => {
  if (typeof window === 'undefined') {
    return 'ws://localhost:8000'
  }

  const { protocol, hostname, port } = window.location

  // Production: quantalgo.info uses api.quantalgo.info -- REMOVED to use relative path via Caddy
  // if (hostname === 'quantalgo.info' || hostname.endsWith('.azurestaticapps.net')) {
  //   return 'wss://api.quantalgo.info'
  // }

  const secure = protocol === 'https:'
  const scheme = secure ? 'wss' : 'ws'

  if (!port) {
    return `${scheme}://${hostname}`
  }

  // Vite dev server ports - redirect to backend on 8000
  if (['5173', '5174', '4173'].includes(port)) {
    return `${scheme}://${hostname}:8000`
  }

  return `${scheme}://${hostname}:${port}`
}

const normaliseBase = (value) => value.replace(/\/$/, '')

const isProdHostname = (hostname) =>
  hostname === 'quantalgo.info' ||
  hostname === 'www.quantalgo.info' ||
  hostname === 'quantalgo.rudrapriyam.in' ||
  hostname.endsWith('.rudrapriyam.in') ||
  hostname.endsWith('.azurestaticapps.net')

// Production UI is served behind Caddy on same host (or VITE_* overrides).
const isProduction =
  typeof window !== 'undefined' && isProdHostname(window.location.hostname)

const rawApiBase = (import.meta.env?.VITE_API_URL || '').trim()
const apiBase = isProduction
  ? normaliseBase(rawApiBase || `${window.location.protocol}//${window.location.hostname}`)
  : normaliseBase(rawApiBase || inferDefaultApiBase())

const rawWsBase = (import.meta.env?.VITE_WS_URL || '').trim()
const wsBase = isProduction
  ? normaliseBase(
      rawWsBase ||
        `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.hostname}`
    )
  : normaliseBase(rawWsBase || inferDefaultWsBase())

export const buildApiUrl = (path = '') => {
  if (!path) {
    return apiBase
  }

  if (!apiBase) {
    return path.startsWith('/') ? path : `/${path}`
  }

  const normalisedPath = path.startsWith('/') ? path : `/${path}`
  return `${apiBase}${normalisedPath}`
}

export const resolveWsUrl = (path = '') => {
  if (!wsBase) {
    return path
      ? path.startsWith('ws')
        ? path
        : `${inferDefaultWsBase()}${path.startsWith('/') ? path : `/${path}`}`
      : `${inferDefaultWsBase()}/ws`
  }

  if (!path) {
    return `${wsBase}/ws`
  }

  if (path.startsWith('ws://') || path.startsWith('wss://')) {
    return path
  }

  const normalisedPath = path.startsWith('/') ? path : `/${path}`
  return `${wsBase}${normalisedPath}`
}

/**
 * Get Socket.IO URL (HTTP/HTTPS, not WS)
 * Socket.IO client needs the HTTP URL, it handles upgrade internally
 */
export const getSocketIOUrl = () => {
  return apiBase || inferDefaultApiBase()
}

/**
 * 🚀 Get NSE Option Chain Server URL (standalone server on port 8081)
 * This server runs independently from the main trading backend
 */
export const getNseOptionChainUrl = () => {
  if (typeof window === 'undefined') {
    return 'http://localhost:8081'
  }
  
  const { protocol, hostname } = window.location
  const scheme = protocol === 'https:' ? 'https' : 'http'
  
  // In production, route via main domain (Caddy proxies /api/option_chain* to 8081)
  if (isProdHostname(hostname)) {
    return `${scheme}://${hostname}`
  }

  // For local development, assume same host on port 8081
  return `${scheme}://${hostname}:8081`
}

/**
 * 🚀 Build URL for NSE Option Chain API
 */
export const buildNseApiUrl = (path = '') => {
  const base = getNseOptionChainUrl()
  if (!path) return base
  const normalisedPath = path.startsWith('/') ? path : `/${path}`
  return `${base}${normalisedPath}`
}
