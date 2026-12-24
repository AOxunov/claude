/*
  Проверка компонента против чек-листа из «Как писать компонент в конструкторе realsoft (Platon)»,
  п.10 (как check.mjs аудиогида), плюс то, что важно переводчику:
    - в файлах нет символов вне Windows-1251 (п.7.6);
    - каждая подпись t.xxx есть во всех четырёх словарях (uz, la, ru, en), словари одинаковые;
    - у каждого кода отказа из REASONS есть подпись.
  Запуск:  node check.mjs
*/
import fs from 'fs'
import path from 'path'

const DIRS = ['v2-panel-translator-et']
const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'))
const root = decodeURIComponent(here)
let fail = 0
const ok = (d, m) => console.log('  ok   ' + d + ': ' + m)
const bad = (d, m) => { console.log('  FAIL ' + d + ': ' + m); fail++ }

// Все символы Windows-1251: декодируем 256 байт
const cp1251 = new Set(new TextDecoder('windows-1251').decode(Uint8Array.from({ length: 256 }, (_, i) => i)))
cp1251.add('\n'); cp1251.add('\r'); cp1251.add('\t')

for (const d of DIRS) {
  console.log('\n' + d)
  const raw = fs.readFileSync(path.join(root, d, 'js.txt'), 'utf8')
  const tpl = fs.readFileSync(path.join(root, d, 'content.txt'), 'utf8')
  const css = fs.readFileSync(path.join(root, d, 'css.txt'), 'utf8')

  // --- Windows-1251 ---
  for (const [name, text] of [['js.txt', raw], ['content.txt', tpl], ['css.txt', css]]) {
    const out = [...new Set([...text].filter(c => !cp1251.has(c)))]
    if (out.length) bad(d, name + ': символы вне Windows-1251: ' +
      out.map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' '))
    else ok(d, name + ': только Windows-1251')
  }

  // Проверяем код, а не комментарии
  const js = raw.replace(/\/\*[^]*?\*\//g, '').replace(/(^|[^:\\])\/\/.*$/gm, '$1')

  // --- js: голый объект, без import/export ---
  if (/^\s*(import|export)\s/m.test(js)) bad(d, 'в js есть import или export')
  else ok(d, 'нет import / export default')

  let opts = null
  try {
    opts = new Function('return (' + raw + ')')()
    if (!opts || typeof opts !== 'object') throw new Error('не объект')
    ok(d, 'js разворачивается в объект опций')
  } catch (e) { bad(d, 'js не разбирается: ' + e.message) }

  let data = null
  if (opts && typeof opts.data === 'function') {
    // data() зовёт методы (readOther, hasToken) — даём их ей, как это делает Vue 2
    const self = Object.assign({}, opts.methods || {})
    data = opts.data.call(self)
    const declared = new Set(Object.keys(data))
    const assigned = new Set()
    const re = /this\.([a-zA-Z_$][\w$]*)\s*(?:=[^=]|\+=|-=)/g
    let m
    while ((m = re.exec(js))) if (!m[1].startsWith('_')) assigned.add(m[1])
    const missing = [...assigned].filter(k => !declared.has(k))
    if (missing.length) bad(d, 'присваиваются, но не объявлены в data(): ' + missing.join(', '))
    else ok(d, 'все реактивные ключи объявлены в data() (' + declared.size + ')')

    if (/Object\.freeze\(/.test(js)) ok(d, 'константы через Object.freeze')
    else bad(d, 'нет Object.freeze для больших констант')

    // поля шаблона: всё, что упомянуто как имя, есть в data / computed / methods / props
    const known = new Set([...declared, ...Object.keys(opts.computed || {}), ...Object.keys(opts.methods || {}),
      ...Object.keys(opts.props || {})])
    const exprs = [...tpl.matchAll(/(?:\{\{([^}]+)\}\}|(?:v-[\w-]+|:[\w-]+|@[\w.-]+)="([^"]*)")/g)].map(x => x[1] || x[2])
    const locals = new Set(['l', 'c', 'p', 'h', 'g', '$event', 'true', 'false', 'null', 'in', 'of'])
    const unknown = new Set()
    for (const e of exprs) {
      const clean = e.replace(/'[^']*'/g, "''")
      for (const x of clean.matchAll(/(^|[^.\w$])([A-Za-z_$][\w$]*)/g)) {
        if (!locals.has(x[2]) && !known.has(x[2])) unknown.add(x[2])
      }
    }
    if (unknown.size) bad(d, 'в шаблоне неизвестные имена: ' + [...unknown].join(', '))
    else ok(d, 'все имена в шаблоне объявлены (' + exprs.length + ' выражений)')
  }

  // --- парная очистка подписок и таймеров ---
  const adds = [...js.matchAll(/addEventListener\(\s*'([^']+)'/g)].map(x => x[1])
  const rems = [...js.matchAll(/removeEventListener\(\s*'([^']+)'/g)].map(x => x[1])
  const leaked = adds.filter(e => !rems.includes(e))
  if (leaked.length) bad(d, 'подписки без отписки: ' + leaked.join(', '))
  else if (adds.length) ok(d, 'каждой подписке есть парная (' + adds.length + ')')
  else ok(d, 'подписок нет')

  for (const [set, clear] of [['setTimeout', 'clearTimeout'], ['setInterval', 'clearInterval']]) {
    const n = (js.match(new RegExp(set + '\\(', 'g')) || []).length
    const c = (js.match(new RegExp(clear + '\\(', 'g')) || []).length
    if (n && c < 1) bad(d, set + ' без ' + clear)
    else ok(d, 'таймеры: ' + n + ' ' + set + ' / ' + c + ' ' + clear)
  }
  if (/beforeDestroy\s*\(/.test(js)) ok(d, 'есть beforeDestroy')
  else bad(d, 'нет beforeDestroy при наличии подписок и таймеров')
  if (/beforeUnmount/.test(js)) bad(d, 'beforeUnmount — это Vue 3')

  // запись и звук отпускаются при уходе со страницы
  const destroy = (js.match(/beforeDestroy\s*\(\)\s*\{([^]*?)\n {2}\},/) || [])[1] || ''
  for (const need of ['releaseMic()', 'stopSpeaking()', 'revokeObjectURL', 'clearTimeout(this._debounceTimer)']) {
    if (destroy.includes(need)) ok(d, 'beforeDestroy: ' + need)
    else bad(d, 'beforeDestroy не делает ' + need)
  }

  // --- прокрутка: не offsetTop, не только smooth ---
  if (/\.offsetTop/.test(js)) bad(d, 'используется offsetTop (врёт в таблицах)')
  else ok(d, 'offsetTop не используется')
  if (/behavior:\s*'smooth'/.test(js)) bad(d, "полагается на behavior:'smooth'")
  else ok(d, "нет зависимости от behavior:'smooth'")

  // --- присваивание по индексу массива ---
  if (/this\.[\w$]+\[[^\]]+\]\s*=[^=]/.test(js)) bad(d, 'присваивание по индексу массива')
  else ok(d, 'нет присваивания по индексу массива')

  // --- двойные запросы: старый ответ не перетирает новый, лайк не уходит дважды ---
  for (const [re, what] of [[/if \(seq !== this\._seq\) return/, 'перевод: ответ на устаревший запрос отбрасывается'],
    [/if \(seq !== this\._histSeq\) return/, 'история: ответ на устаревший запрос отбрасывается'],
    [/this\.likeBusy\) return/, 'лайк: повторное нажатие во время запроса не уходит'],
    [/if \(key === this\._lastKey\) return/, 'тот же текст второй раз не отправляется'],
    [/if \(this\.micState\) return/, 'микрофон: второе нажатие во время записи не запускает новую']]) {
    if (re.test(js)) ok(d, what)
    else bad(d, 'нет защиты: ' + what)
  }

  // --- шаблон: один корень ---
  const body = tpl.replace(/<!--[^]*?-->/g, '').trim()
  const first = body.match(/^<([a-zA-Z][\w-]*)[^>]*>/)
  const tag = first ? first[1] : null
  if (tag && new RegExp('</' + tag + '>\\s*$').test(body)) ok(d, 'один корневой элемент <' + tag + '>')
  else bad(d, 'корневой элемент не определяется однозначно')

  // --- подписи ---
  if (data && data.UI) {
    const langs = Object.keys(data.UI)
    const base = Object.keys(data.UI[langs[0]]).sort().join(',')
    const odd = langs.filter(l => Object.keys(data.UI[l]).sort().join(',') !== base)
    if (odd.length) bad(d, 'словари подписей различаются по ключам: ' + odd.join(', '))
    else ok(d, 'словари ' + langs.join(', ') + ' — одинаковые ' + Object.keys(data.UI[langs[0]]).length + ' ключей')
    const keys = new Set()
    for (const src of [tpl, js]) for (const x of src.matchAll(/\bt\.([a-zA-Z]\w*)/g)) keys.add(x[1])
    const gaps = []
    for (const k of keys) for (const l of langs) if (!(k in data.UI[l])) gaps.push(l + '.' + k)
    if (gaps.length) bad(d, 'нет подписи: ' + gaps.join(', '))
    else ok(d, 'подписи ' + keys.size + ' шт. есть во всех словарях')
    const noReason = (data.REASONS || []).filter(r => langs.some(l => !(r in data.UI[l])))
    if (noReason.length) bad(d, 'коды отказа без подписи: ' + noReason.join(', '))
    else ok(d, 'у всех ' + (data.REASONS || []).length + ' кодов отказа есть подпись')
    const empty = []
    for (const l of langs) for (const [k, v] of Object.entries(data.UI[l])) if (!String(v).trim()) empty.push(l + '.' + k)
    if (empty.length) bad(d, 'пустые подписи: ' + empty.join(', '))
  }

  // --- css: всё под корневым классом, переменные не на :root ---
  if (/^\s*:root\s*\{/m.test(css)) bad(d, 'переменные объявлены на :root — утекут глобально')
  else ok(d, 'нет объявлений на :root')

  const rootClass = css.match(/^\.([a-z]+-root)/m)
  if (!rootClass) { bad(d, 'не найден корневой класс'); continue }
  const plain = css.replace(/\/\*[^]*?\*\//g, '')
  const selectors = [...plain.matchAll(/(?:^|\})\s*([^{}@]+?)\s*\{/g)].map(x => x[1].trim())
    .filter(s => !/^(from|to|\d+%)/.test(s))
    .flatMap(s => s.split(',').map(x => x.trim()).filter(Boolean))
  const stray = selectors.filter(s => !s.startsWith('.' + rootClass[1]))
  if (stray.length) bad(d, 'селекторы вне корневого класса: ' + stray.slice(0, 3).join(' | '))
  else ok(d, 'все ' + selectors.length + ' селекторов под .' + rootClass[1])
  const frames = [...css.matchAll(/@keyframes\s+([\w-]+)/g)].map(x => x[1]).filter(n => !n.startsWith('ttr-'))
  if (frames.length) bad(d, 'анимации без префикса ttr-: ' + frames.join(', '))
  else ok(d, 'имена анимаций с префиксом ttr-')
}

console.log(fail ? '\nпровалов: ' + fail : '\nчек-лист пройден полностью')
process.exit(fail ? 1 : 0)
