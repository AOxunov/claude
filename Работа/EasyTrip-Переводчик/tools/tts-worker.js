// Конвертер озвучки для Платона (Cloudflare Worker et-tts). Платон не передаёт mp3 целым, ему нужен JSON.
// Принимает тот же запрос, что POST https://rs-voice.uz/v1/tts, отвечает {mime, audio_base64} или {error}.
// Отказ тоже с кодом 200: на 4xx Платон теряет текст ошибки. Ключа rs-voice здесь нет: он приходит от Платона.
// Каждая строка кода цельная: так её можно набрать в редакторе Cloudflare. Установка и адрес: 00-Обзор.md.
const TTS = 'https://rs-voice.uz/v1/tts';
const answer = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } });
const refuse = (code, message) => answer({ error: { code, message } });
const byParts = (b, s = '') => { for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(null, b.subarray(i, i + 8192)); return btoa(s); };
const base64 = b => b.toBase64 ? b.toBase64() : byParts(b);
const sound = async (r, mime) => answer({ mime, audio_base64: base64(new Uint8Array(await r.arrayBuffer())) });
const problem = async r => refuse(r.status, (await r.text()).slice(0, 300));
const convert = (r, mime = (r.headers.get('Content-Type') || '').split(';')[0]) => r.ok && mime.startsWith('audio/') ? sound(r, mime) : problem(r);
const speak = (auth, body) => fetch(TTS, { method: 'POST', headers: { Authorization: auth, 'Content-Type': 'application/json' }, body });
const allowed = (method, auth) => method === 'POST' && auth.startsWith('Bearer ');
const pass = async (req, auth) => speak(auth, await req.text()).then(r => convert(r)).catch(e => refuse(502, 'rs-voice: ' + e.message));
const handle = (req, auth = req.headers.get('Authorization') || '') => allowed(req.method, auth) ? pass(req, auth) : refuse(400, 'POST, Authorization: Bearer');
export default { fetch: req => handle(req) };
