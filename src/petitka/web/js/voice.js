import { html, useState, useRef, useEffect, Icon, Button, get, post, planet, isCompact, dictate, openPicker, openItem, openSheet, go } from './kit.js'
import { cleanSpeech, spokenNumber, voiceAction } from './speech.js'

const SECONDS = 30, RATE = 16000
const PROMPTS = {
  quick: 'Назовите предмет или скажите «открой рынок», «где купить рис», «промокоды» или «снежный сезон».',
  list: 'Например, «рис пять, помидор три». Сделайте паузу между предметами.',
  catches: 'Назовите пойманных существ. Например, «белый амур, иглобрюх и гамбузия».',
  search: 'Произнесите то, что хотите найти.',
  name: 'Произнесите название. Можно до 40 символов.',
}

async function quick(text) {
  const { route, query } = voiceAction(text, isCompact)
  if (route === '/codes' && !isCompact) {
    const { Codes } = await import('./pages/today.js')
    openSheet('Промокоды', () => html`<${Codes} />`)
  } else if (route) {
    go(!isCompact && route === '/shopping' ? '/today/shopping' : route)
  } else {
    openPicker({ title: 'Поиск по игре', initial: query, keep: true, people: !isCompact, onPick: item => openItem(item.id) })
  }
}

export const voiceSearch = () => dictate({ title: 'Голосовой поиск', mode: 'quick', onText: quick })

async function encode(recording) {
  const context = new OfflineAudioContext(1, 1, RATE)
  const audio = await context.decodeAudioData(await recording.arrayBuffer())
  const samples = new Int16Array(Math.min(audio.length, RATE * SECONDS))
  for (let channel = 0; channel < audio.numberOfChannels; channel++) {
    const data = audio.getChannelData(channel)
    for (let i = 0; i < samples.length; i++) samples[i] += Math.max(-1, Math.min(1, data[i])) * 32767 / audio.numberOfChannels
  }
  const bytes = new Uint8Array(samples.buffer)
  let raw = ''
  for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192))
  return btoa(raw)
}

const stopMic = stream => stream.getTracks().forEach(track => track.stop())

function explain(error) {
  switch (error.name) {
    case 'NotAllowedError': return 'Нет доступа к микрофону. Разрешите его в окне Петитки и в настройках конфиденциальности Windows.'
    case 'NotFoundError': return 'Микрофон не найден. Подключите его и попробуйте ещё раз.'
    case 'NotReadableError': return 'Не удалось включить микрофон. Проверьте, не занят ли он.'
    case 'EncodingError': return 'Запись слишком короткая. Скажите фразу и нажмите «Готово».'
    default: return error.message || 'Не удалось записать речь. Попробуйте ещё раз.'
  }
}

export function Dictation({ options, close }) {
  const { mode, label, min, max, onText } = options
  const [view, show] = useState({ stage: 'checking' }), [elapsed, tick] = useState(0)
  const active = useRef(null), closed = useRef(false), target = useRef(planet.shown)
  const { stage, error, value } = view
  const numeric = mode === 'number'
  const hint = numeric ? `Назовите число от ${min} до ${max}.` : PROMPTS[mode]
  const fail = problem => { if (!closed.current) show({ stage: 'error', error: explain(problem) }) }
  const apply = result => {
    if (closed.current) return
    if (target.current !== planet.shown) return fail(new Error('Планета сменилась. Откройте поле ещё раз.'))
    close()
    onText(result)
  }

  const recognize = async blob => {
    try {
      const pcm = await encode(blob)
      if (closed.current) return
      const { text } = await post('/voice/transcribe', { pcm, search: mode === 'search' || mode === 'quick' })
      if (closed.current) return
      const phrase = cleanSpeech(text)
      if (!phrase) throw new Error('Не расслышала. Повторите ещё раз.')
      if (numeric) {
        const number = spokenNumber(phrase)
        if (number === null || number < min || number > max) throw new Error(`Распознано «${phrase}». ${hint}`)
        show({ stage: 'confirm', value: number })
      } else if (mode === 'name') {
        if (phrase.length > 40) throw new Error('Название длиннее 40 символов. Скажите покороче.')
        show({ stage: 'confirm', value: phrase })
      } else apply(phrase)
    } catch (problem) { fail(problem) }
  }

  const finish = (accept = false) => {
    const session = active.current
    if (!session) return
    active.current = null
    clearInterval(session.timer)
    if (!session.recorder) return
    if (accept) show({ stage: 'recognizing' })
    else session.recorder.onstop = null
    if (session.recorder.state !== 'inactive') session.recorder.stop()
    stopMic(session.recorder.stream)
  }

  const start = async () => {
    if (active.current || closed.current) return
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return fail(new Error('Для записи нужен микрофон и обновлённый WebView2.'))
    const session = active.current = {}
    show({ stage: 'permission' })
    let stream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 }, video: false })
      if (active.current !== session) return stopMic(stream)
      const recorder = session.recorder = new MediaRecorder(stream)
      const chunks = []
      recorder.ondataavailable = event => chunks.push(event.data)
      recorder.onstop = () => {
        if (active.current === session) finish(true)
        if (!closed.current) recognize(new Blob(chunks, { type: recorder.mimeType }))
      }
      recorder.onerror = event => { finish(); fail(event.error) }
      recorder.start()
      const since = performance.now()
      tick(0)
      show({ stage: 'recording' })
      session.timer = setInterval(() => {
        const seconds = Math.floor((performance.now() - since) / 1000)
        tick(seconds)
        if (seconds >= SECONDS) finish(true)
      }, 200)
    } catch (problem) {
      if (stream) stopMic(stream)
      if (active.current === session) { active.current = null; fail(problem) }
    }
  }

  const check = async () => {
    try {
      show({ stage: 'checking' })
      const { ready } = await get('/voice/status')
      if (!closed.current) ready && !document.hidden ? start() : show({ stage: ready ? 'ready' : 'install' })
    } catch (problem) { fail(problem) }
  }
  const install = async () => {
    show({ stage: 'installing' })
    try {
      await post('/voice/prepare')
      if (!closed.current) show({ stage: 'ready' })
    } catch (problem) { fail(problem) }
  }

  useEffect(() => {
    check()
    const suspend = () => {
      if (document.hidden && active.current) { finish(); show({ stage: 'ready' }) }
    }
    document.addEventListener('visibilitychange', suspend)
    return () => { closed.current = true; finish(); document.removeEventListener('visibilitychange', suspend) }
  }, [])

  const progress = { checking: 'Проверяю TinyASR…', permission: 'Разрешите доступ к микрофону', installing: 'Загружаю TinyASR…', recognizing: 'Распознаю речь…' }[stage]
  return html`<div class="dictation" role="status">
    <div class=${'voice-orb ' + stage}><${Icon} name=${stage === 'confirm' ? 'check' : stage === 'error' ? 'warning-circle' : 'microphone'} size="34px" /></div>
    ${label && html`<div class="strong">${label}</div>`}
    ${progress ? html`<p>${progress}</p>`
    : stage === 'install' ? html`<p>Для диктовки один раз скачайте модель Telegram TinyASR с Hugging Face. Затем можно говорить без интернета.</p>
      <${Button} kind="main" icon="cloud-arrow-down" onClick=${install}>Скачать · 35 МБ<//>`
    : stage === 'error' ? html`<p>${error}</p><${Button} icon="arrow-counter-clockwise" onClick=${check}>Попробовать ещё раз<//>`
    : stage === 'confirm' ? html`<strong class="voice-value">${value}</strong><div class="row wrap">
      <${Button} kind="main" icon="check" onClick=${() => apply(value)}>Применить<//>
      <${Button} icon="microphone" onClick=${start}>Повторить<//></div>`
    : html`<p class="muted">${hint}</p>
      ${stage === 'recording' ? html`<div class="voice-timer">Слушаю · 0:${String(elapsed).padStart(2, '0')} / 0:30</div>
        <${Button} kind="main" icon="check" onClick=${() => finish(true)}>Готово<//>`
        : html`<${Button} kind="main" icon="microphone" onClick=${start}>Начать запись<//>`}`}
    <span class="muted small">Запись остаётся на компьютере и не сохраняется.</span>
  </div>`
}
