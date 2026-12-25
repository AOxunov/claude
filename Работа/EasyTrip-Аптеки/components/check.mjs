/*
  Проверка компонента против чек-листа из «Как писать компонент в конструкторе realsoft (Platon)», п.10,
  и подписи: каждая t.xxx есть во всех четырёх словарях. Запуск: node check.mjs
*/
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const NAME = 'v2-panel-pharmacies-et'
const PREFIX = 'tph'
const LOCALS = ['f', 'n', 'p', 'm', 'g', 'x']            // имена из v-for
const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), NAME)
const read = f => fs.readFileSync(path.join(dir, f), 'utf8')
const [raw, tpl, css] = ['js.txt', 'content.txt', 'css.txt'].map(read)
let fail = 0
const check = (cond, msg, extra) => {
  if (!cond) fail++
  console.log((cond ? '  ok   ' : '  FAIL ') + msg + (!cond && extra ? ': ' + extra : ''))
}

// Символы Windows-1251: всё остальное по дороге в конструктор может стать «?»
const cp1251 = new Set(new TextDecoder('windows-1251').decode(Uint8Array.from({ length: 256 }, (_, i) => i)))
for (const [name, text] of [['js.txt', raw], ['content.txt', tpl], ['css.txt', css]]) {
  const out = [...new Set([...text].filter(c => !cp1251.has(c)))]
  check(!out.length, name + ': только Windows-1251', out.map(c => 'U+' + c.codePointAt(0).toString(16)).join(' '))
}

const js = raw.replace(/\/\*[^]*?\*\//g, '').replace(/(^|[^:\\'`])\/\/.*$/gm, '$1')
check(!/^\s*(import|export)\s/m.test(js), 'нет import и export default')
const opts = new Function('return (' + raw + ')')()
const data = opts.data.call(Object.assign({}, opts.methods))
const declared = new Set(Object.keys(data))
const assigned = [...js.matchAll(/this\.([a-zA-Z$][\w$]*)\s*(?:=[^=]|\+=|-=)/g)].map(m => m[1])
check(assigned.every(k => declared.has(k)), 'реактивные ключи объявлены в data() (' + declared.size + ')', assigned.filter(k => !declared.has(k)).join(', '))
check(/Object\.freeze\(/.test(js), 'константы через Object.freeze')
check(!/this\.[\w$]+\[[^\]]+\]\s*=[^=]/.test(js.replace(/this\.on\[[^\]]+\]\s*=/g, '')), 'нет присваивания по индексу массива')

// Имена в шаблоне
const known = new Set([...declared, ...Object.keys(opts.computed), ...Object.keys(opts.methods), ...LOCALS, 'true', 'false', 'null', 'in'])
const exprs = [...tpl.matchAll(/(?:\{\{([^}]+)\}\}|(?:v-[\w-]+|:[\w-]+|@[\w.-]+)="([^"]*)")/g)].map(x => x[1] || x[2] || '')
const unknown = new Set()
for (const e of exprs) {
  const clean = e.replace(/'[^']*'/g, "''").replace(/([{,]\s*)[\w-]+\s*:/g, '$1')
  for (const x of clean.matchAll(/(^|[^.\w$])([A-Za-z_$][\w$]*)/g)) if (!known.has(x[2])) unknown.add(x[2])
}
check(!unknown.size, 'все имена в шаблоне объявлены (' + exprs.length + ' выражений)', [...unknown].join(', '))
const body = tpl.replace(/<!--[^]*?-->/g, '').trim()
const tag = (body.match(/^<([a-zA-Z][\w-]*)[^>]*>/) || [])[1]
check(tag && new RegExp('</' + tag + '>\\s*$').test(body), 'один корневой элемент')
check([...tpl.matchAll(/target="_blank"(?![^>]*rel="noopener")/g)].length === 0, 'внешние ссылки с rel="noopener"')

// Уборка за собой
const adds = [...js.matchAll(/addEventListener\(\s*'([^']+)'/g)].map(x => x[1])
const rems = [...js.matchAll(/removeEventListener\(\s*'([^']+)'/g)].map(x => x[1])
check(adds.every(e => rems.includes(e)), 'каждой подписке есть отписка (' + adds.length + ')')
const destroy = (js.match(/beforeDestroy\s*\(\)\s*\{([^]*?)\n {2}\},/) || [])[1] || ''
const timers = new Set([...js.matchAll(/this\.(_\w+) = setTimeout/g)].map(x => x[1]))
check([...timers].every(t => destroy.includes('clearTimeout(this.' + t + ')')), 'все таймеры гасятся при уходе (' + timers.size + ')')
check(destroy.includes('this._map.destroy()'), 'карта удаляется при уходе')
check(!/beforeUnmount|\.offsetTop|behavior:\s*'smooth'/.test(js), 'нет beforeUnmount, offsetTop и behavior: smooth')

// Устаревшие ответы и чужой HTML
check(/if \(seq !== this\._seq/.test(js) && /if \(seq !== this\._medSeq/.test(js), 'ответ на устаревший запрос отбрасывается')
check(!/v-html/.test(tpl), 'нет v-html')
const balloon = (js.match(/balloon\(p\) \{([^]*?)\n {4}\},/) || [])[1] || ''
check(balloon && [...balloon.matchAll(/\+\s*(this\.\w+|p\.\w+)/g)].every(x => x[1] === 'this.esc'), 'в карточку на карте всё идёт через esc()')
check((js.match(/hintContent: (?!this\.esc)/g) || []).length === 0, 'подсказки на карте — через esc()')
check(/useAuthorization: false/.test(js), 'открытые эндпоинты зовутся без токена')

// Подписи
const flat = (o, p = '') => Object.keys(o).flatMap(k => typeof o[k] === 'object' && !Array.isArray(o[k]) ? flat(o[k], p + k + '.') : [p + k])
const langs = Object.keys(data.UI)
const base = flat(data.UI.la).sort().join(',')
check(langs.join() === 'uz,la,ru,en' && langs.every(l => flat(data.UI[l]).sort().join(',') === base), 'четыре словаря с одинаковыми ключами (' + base.split(',').length + ')')
const used = new Set([tpl, js].flatMap(s => [...s.matchAll(/\bt\.([a-zA-Z]\w*)/g)].map(x => x[1])))
check([...used].every(k => k in data.UI.la), 'подписи из кода есть в словарях (' + used.size + ')', [...used].filter(k => !(k in data.UI.la)).join(', '))
const extra = Object.keys(data.UI.la).filter(k => !used.has(k) && !['otc', 'rx', 'both'].includes(k))
check(!extra.length, 'лишних подписей нет', extra.join(', '))
check(langs.every(l => data.UI[l].days.length === 7 && data.UI[l].popularList.length === 5), 'семь дней и пять популярных лекарств')
check(langs.every(l => flat(data.UI[l]).every(k => String(k.split('.').reduce((o, x) => o[x], data.UI[l])).trim())), 'пустых подписей нет')

// CSS
const plain = css.replace(/\/\*[^]*?\*\//g, '')
const selectors = [...plain.matchAll(/(?:^|\})\s*([^{}@]+?)\s*\{/g)].map(x => x[1].trim()).filter(s => !/^(from|to|\d+%)/.test(s))
  .flatMap(s => s.split(',').map(x => x.trim()).filter(Boolean))
check(selectors.every(s => s.startsWith('.' + PREFIX + '-root')), 'все селекторы под .' + PREFIX + '-root (' + selectors.length + ')',
  selectors.filter(s => !s.startsWith('.' + PREFIX + '-root')).slice(0, 3).join(' | '))
check([...css.matchAll(/@keyframes\s+([\w-]+)/g)].every(x => x[1].startsWith(PREFIX + '-')), 'имена анимаций с префиксом')
const classes = new Set([...tpl.matchAll(new RegExp('\\b(' + PREFIX + '-[\\w-]+)', 'g'))].map(x => x[1]).filter(c => !c.endsWith('-')))
const styled = new Set([...css.matchAll(new RegExp('\\.(' + PREFIX + '-[\\w-]+)', 'g'))].map(x => x[1]))
const bare = [...classes].filter(c => !styled.has(c))
check(!bare.length, 'у каждого класса шаблона есть стиль', bare.join(', '))

console.log(fail ? '\nпровалов: ' + fail : '\nчек-лист пройден полностью')
process.exit(fail ? 1 : 0)
