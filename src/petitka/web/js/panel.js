import { useApi, useEffect, listen, act } from './kit.js'

export function useDesktop() {
  const state = useApi('/desktop/status')
  useEffect(() => listen(event => { if (event.type === 'desktop') state.reload() }), [state.reload])
  return state
}

export const setPanelButtons = buttons => act('/desktop/compact', { buttons }, null)
