// Постоянная кнопка оверлея в меню: про него узнают, не заглядывая в настройки.
import { html, Icon, act } from './kit.js'
import { useDesktop, openOverlay, keys } from './panel.js'

const hide = () => act('/desktop/compact', { show: false }, null)

export function OverlayButton() {
  const { data } = useDesktop()
  if (!data?.available) return null
  const shortcut = data.swap_registered ? keys(data.swap_hotkey) : ''
  const title = data.compact ? 'Скрыть оверлей' : 'Открыть оверлей поверх игры' + (shortcut && ` (${shortcut})`)
  return html`<button type="button" class="nav-overlay" title=${title} onClick=${data.compact ? hide : openOverlay}>
    <${Icon} name="picture-in-picture" size="22px" />
    <span><b>${data.compact ? 'Скрыть оверлей' : 'Открыть оверлей'}</b>${!data.compact && shortcut && html`<small>${shortcut}</small>`}</span></button>`
}
