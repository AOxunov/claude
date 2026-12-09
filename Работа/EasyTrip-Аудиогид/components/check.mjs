/*
  Проверка компонентов против чек-листа из «Как писать компонент в конструкторе
  realsoft (Platon)», п.10, плюс то, что важно именно гиду:
    - в файлах нет символов вне Windows-1251 (п.7.6);
    - каждая подпись t.xxx / fmtN('xxx') есть в tools/ui.json на всех языках.
  Запуск:  node check.mjs
*/
import fs from 'fs'
import path from 'path'

const DIRS = ['AudioGuideList', 'AudioGuidePlace']
const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'))
const root = decodeURIComponent(here)
let fail = 0
const ok = (d, m) => console.log('  ok   ' + d + ': ' + m)
const bad = (d, m) => { console.log('  FAIL ' + d + ': ' + m); fail++ }

// Все символы Windows-1251: декодируем 256 байт
const cp1251 = new Set(new TextDecoder('windows-1251').decode(Uint8Array.from({ length: 256 }, (_, i) => i)))
cp1251.add('\n'); cp1251.add('\r'); cp1251.add('\t')

const ui = JSON.parse(fs.readFileSync(path.join(root, '..', 'tools', 'ui.json'), 'utf8'))
delete ui._about
const OPTIONAL = new Set(['dir'])                 // только у арабского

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

  // Проверяем код, а не комментарии: иначе упоминание приёма в пояснении
  // засчитывается как его использование.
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

  // --- все реактивные ключи объявлены заранее ---
  if (opts && typeof opts.data === 'function') {
    // data() зовёт методы (wantedLang) — даём их ей, как это делает Vue 2
    const self = Object.assign({ $l: () => '' }, opts.methods || {})
    const declared = new Set(Object.keys(opts.data.call(self)))
    const assigned = new Set()
    const re = /this\.([a-zA-Z_$][\w$]*)\s*=[^=]/g
    let m
    while ((m = re.exec(js))) if (!m[1].startsWith('_')) assigned.add(m[1])
    const missing = [...assigned].filter(k => !declared.has(k))
    if (missing.length) bad(d, 'присваиваются, но не объявлены в data(): ' + missing.join(', '))
    else ok(d, 'все реактивные ключи объявлены в data() (' + declared.size + ')')

    if (/Object\.freeze\(/.test(js)) ok(d, 'константы через Object.freeze')
    else bad(d, 'нет Object.freeze для больших констант')
  }

  // --- парная очистка подписок и таймеров ---
  const adds = [...js.matchAll(/addEventListener\(\s*'([^']+)'/g)].map(x => x[1])
  const rems = [...js.matchAll(/removeEventListener\(\s*'([^']+)'/g)].map(x => x[1])
  const leaked = adds.filter(e => !rems.includes(e))
  if (leaked.length) bad(d, 'подписки без отписки: ' + leaked.join(', '))
  else if (adds.length) ok(d, 'каждой подписке есть парная (' + adds.length + ')')
  else ok(d, 'подписок нет')

  const timers = (js.match(/setTimeout\(/g) || []).length
  const clears = (js.match(/clearTimeout\(/g) || []).length
  if (timers && clears < 1) bad(d, 'setTimeout без clearTimeout')
  else ok(d, 'таймеры: ' + timers + ' setTimeout / ' + clears + ' clearTimeout')

  if (timers || adds.length) {
    if (/beforeDestroy\s*\(/.test(js)) ok(d, 'есть beforeDestroy')
    else bad(d, 'нет beforeDestroy при наличии подписок/таймеров')
  }
  if (/beforeUnmount/.test(js)) bad(d, 'beforeUnmount — это Vue 3')

  // --- прокрутка: не offsetTop, не только smooth ---
  if (/\.offsetTop/.test(js)) bad(d, 'используется offsetTop (врёт в таблицах)')
  else ok(d, 'offsetTop не используется')
  if (/behavior:\s*'smooth'/.test(js)) bad(d, "полагается на behavior:'smooth'")
  else ok(d, "нет зависимости от behavior:'smooth'")

  // --- присваивание по индексу массива ---
  if (/this\.[\w$]+\[[^\]]+\]\s*=[^=]/.test(js)) bad(d, 'присваивание по индексу массива')
  else ok(d, 'нет присваивания по индексу массива')

  // --- guard от двойного запроса там, где есть загрузка ---
  if (/loading\s*=\s*true/.test(js)) {
    if (/if\s*\(\s*this\.(loading|saving)/.test(js) || /_loadToken/.test(js))
      ok(d, 'есть guard перед загрузкой')
    else bad(d, 'нет guard перед повторной загрузкой')
  }

  // --- шаблон: один корень ---
  const body = tpl.replace(/<!--[^]*?-->/g, '').trim()
  const first = body.match(/^<([a-zA-Z][\w-]*)[^>]*>/)
  const tag = first ? first[1] : null
  if (tag && new RegExp('</' + tag + '>\\s*$').test(body)) ok(d, 'один корневой элемент <' + tag + '>')
  else bad(d, 'корневой элемент не определяется однозначно')

  // --- подписи: всё, что берётся из словаря, есть на всех языках ---
  const keys = new Set()
  for (const src of [tpl, js]) {
    for (const x of src.matchAll(/\bt\.([a-zA-Z]\w*)/g)) keys.add(x[1])
    for (const x of src.matchAll(/fmtN\('(\w+)'/g)) keys.add(x[1])
  }
  const gaps = []
  for (const k of keys) {
    if (OPTIONAL.has(k)) continue
    for (const lang of Object.keys(ui)) if (!(k in ui[lang])) gaps.push(lang + '.' + k)
  }
  if (gaps.length) bad(d, 'нет подписи в ui.json: ' + gaps.join(', '))
  else ok(d, 'подписи ' + keys.size + ' шт. есть на всех ' + Object.keys(ui).length + ' вариантах языка')

  // --- css: всё под корневым классом, переменные не на :root ---
  if (/^\s*:root\s*\{/m.test(css)) bad(d, 'переменные объявлены на :root — утекут глобально')
  else ok(d, 'нет объявлений на :root')

  const rootClass = css.match(/^\.([a-z]+-root)/m)
  if (!rootClass) { bad(d, 'не найден корневой класс'); continue }
  const selectors = [...css.matchAll(/^([.#\[][^{@]+)\{/gm)].map(x => x[1].trim())
    .flatMap(s => s.split(',').map(x => x.trim()).filter(Boolean))
  const stray = selectors.filter(s => !s.startsWith('.' + rootClass[1]))
  if (stray.length) bad(d, 'селекторы вне корневого класса: ' + stray.slice(0, 3).join(' | '))
  else ok(d, 'все ' + selectors.length + ' селекторов под .' + rootClass[1])
}

console.log(fail ? '\nпровалов: ' + fail : '\nчек-лист пройден полностью')
process.exit(fail ? 1 : 0)
