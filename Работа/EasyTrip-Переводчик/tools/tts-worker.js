// Конвертер озвучки для Платона: Cloudflare Worker. Платон ждёт от внешних сервисов JSON и mp3 целым не
// передаёт (easy-trip, проверено 24.12.2026): эндпоинт v1/ti/translator/tts отвечает TTS_BINARY.
//
// Принимает тот же запрос, что POST https://rs-voice.uz/v1/tts, и отдаёт звук в JSON:
// {mime, audio_base64}. Отказ — {error: {code, message}} с кодом 200: на 4xx Платон теряет текст ошибки.
//
// Ключа rs-voice здесь нет. Он приходит от Платона в заголовке Authorization и уходит только в
// rs-voice, поэтому без вашего ключа конвертер бесполезен.
//
// Установка: dash.cloudflare.com → Workers & Pages → Create application → Create Worker → Deploy →
// Edit code → вставить этот файл целиком вместо примера → Deploy. Потом в microservice записать адрес
// воркера (https://<имя>.<аккаунт>.workers.dev) в rsvoice_tts_url.
// Бесплатного тарифа хватает: он даёт 100 000 запросов в день и 10 мс процессора на запрос, а самый
// длинный текст занимает около 3 мс (замер на ПК).

const TTS = 'https://rs-voice.uz/v1/tts';

const answer = data => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } });
const refuse = (code, message) => answer({ error: { code, message } });

export default {
  async fetch(request) {
    const auth = request.headers.get('Authorization') || '';
    if (request.method !== 'POST' || !auth.startsWith('Bearer ')) return refuse(400, 'POST, Authorization: Bearer <ключ rs-voice>');
    let r;
    try {
      r = await fetch(TTS, {
        method: 'POST',
        headers: { Authorization: auth, 'Content-Type': 'application/json' },
        body: await request.text()
      });
    } catch (e) {
      return refuse(502, 'rs-voice недоступен: ' + e.message);
    }
    const mime = (r.headers.get('Content-Type') || '').split(';')[0];
    if (!r.ok || !mime.startsWith('audio/')) return refuse(r.status, (await r.text()).slice(0, 300));
    return answer({ mime, audio_base64: base64(new Uint8Array(await r.arrayBuffer())) });
  }
};

// toBase64 есть в новых движках и почти не тратит процессор; без него — по частям
function base64(bytes) {
  if (bytes.toBase64) return bytes.toBase64();
  let s = '';
  for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
  return btoa(s);
}
