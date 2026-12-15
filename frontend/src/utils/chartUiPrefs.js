import { buildApiUrl } from './env'

export const DEFAULT_CHART_INDICATORS = {
  fastEma: true,
  slowEma: true,
  macd: true,
  vwap: true,
}

export const DEFAULT_CHART_UI = {
  indicators: { ...DEFAULT_CHART_INDICATORS },
  interval: '1min',
  activeTab: 'fut',
}

export async function fetchChartUiPrefs() {
  try {
    const res = await fetch(buildApiUrl('/api/chart_ui'), { credentials: 'include' })
    if (!res.ok) return { ...DEFAULT_CHART_UI, indicators: { ...DEFAULT_CHART_INDICATORS } }
    const data = await res.json()
    const settings = data?.settings || {}
    return {
      indicators: {
        ...DEFAULT_CHART_INDICATORS,
        ...(settings.indicators || {}),
      },
      interval: settings.interval || DEFAULT_CHART_UI.interval,
      activeTab: ['fut', 'ce', 'pe'].includes(settings.activeTab)
        ? settings.activeTab
        : DEFAULT_CHART_UI.activeTab,
    }
  } catch (err) {
    console.warn('Failed to load chart UI prefs:', err)
    return { ...DEFAULT_CHART_UI, indicators: { ...DEFAULT_CHART_INDICATORS } }
  }
}

export async function saveChartUiPrefs(partial) {
  try {
    const res = await fetch(buildApiUrl('/api/chart_ui'), {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(partial),
    })
    if (!res.ok) {
      console.warn('Failed to save chart UI prefs:', res.status)
      return null
    }
    const data = await res.json()
    return data?.settings || null
  } catch (err) {
    console.warn('Failed to save chart UI prefs:', err)
    return null
  }
}
