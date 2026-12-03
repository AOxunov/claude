"""Вход SDK кассы Realsoft: P04 на копии platon и JS стадий в Node с заглушками http, redis и userActions.

  python -I tools/check_p04_auth.py P04-Platon-покупка-карты.sql

Нужна копия platon_1202 (дамп 02.12.2026) и Node. Рабочая база pl_auth пересоздаётся и в конце удаляется.
Стадия EasyTrip_admin3 в копии — копия EasyTrip_admin2 со своим ключом кеша и подставным логином. Код стадий,
логины и пароли не печатаются.

Что проверяется:
  - P04 создаёт v1/ti/real-pay/auth/sdk со своей стадией и не трогает v1/real-pay/token;
  - проверка 3 файла видит, есть ли try/catch в стадиях v1/real-pay/token;
  - стадия auth/sdk (code и es5 одинаково): токен EasyTrip_admin3 — отдаёт его, нет токена — BAD_REQUEST;
  - стадия входа, обёрнутая в try/catch так, как написано в 00-Обзор.md: вход — токен, сбой — null без ошибки;
    без try/catch сбой — ошибка (из-за неё и падал бы весь v1/real-pay/token).
"""
import json
import os
import re
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding='utf-8')
W = tempfile.gettempdir()
P04 = sys.argv[1]
PSQL = 'D:/tools/pgsql17/bin/psql.exe'
ENV = dict(os.environ, PGHOST='127.0.0.1', PGPORT='5435', PGUSER='postgres', PGCLIENTENCODING='UTF8')
DB = 'pl_auth'
DUMMY_USER, DUMMY_PASS = 'rs-test-user', 'rs-test-pass'
AUTH = 'v1/ti/real-pay/auth/sdk'
ANCHOR_A = 'let myRedis = redis.publicGet(myRedisKey);'
ANCHOR_B = 'return myRedis;'
fails = 0


def check(cond, name, info=''):
    global fails
    print('  ok:  ' if cond else '  FAIL:', name, '' if cond else info)
    fails += 0 if cond else 1


def psql(args, db=DB):
    r = subprocess.run([PSQL, '-X', '-v', 'ON_ERROR_STOP=1', '-d', db] + args, env=ENV, capture_output=True)
    return (r.returncode, r.stdout.decode('utf-8', 'replace').replace('\r\n', '\n'),
            r.stderr.decode('utf-8', 'replace').replace('\r\n', '\n'))


def one(q):
    rc, out, err = psql(['-At', '-F', '|', '-c', q])
    assert rc == 0, err
    return out.strip()


def run_file(text):
    path = os.path.join(W, 'pl_auth_run.sql')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    try:
        return psql(['-q', '-f', path])
    finally:
        os.remove(path)


def dummy_login(t):
    t = re.sub(r'("?username"?\s*:\s*)("[^"]*"|\'[^\']*\')', lambda m: m.group(1) + '"%s"' % DUMMY_USER, t)
    return re.sub(r'("?password"?\s*:\s*)("[^"]*"|\'[^\']*\')', lambda m: m.group(1) + '"%s"' % DUMMY_PASS, t)


def wrap(code):
    """try/catch, как в инструкции: try { перед ANCHOR_A, } catch (e) { return null; } после последнего ANCHOR_B."""
    a, b = code.index(ANCHOR_A), code.rindex(ANCHOR_B) + len(ANCHOR_B)
    return code[:a] + 'try {\n' + code[a:b] + '\n} catch (e) {\n    return null;\n}' + code[b:]


def wrap_es5(es5):
    head, tail = 'return (function(){', '})();'
    assert es5.startswith(head) and es5.endswith(tail)
    return head + 'try{' + es5[len(head):-len(tail)] + '}catch(e){return null}' + tail


def stage_js(alias):
    return json.loads(json.loads(one("select attributes::text from api_stages where endpoint_id = 66 and alias = '%s'" % alias))['js_eval'])


def put_admin3(redis_key='EasyTrip_admin3'):
    js = stage_js('EasyTrip_admin2')
    js = {k: dummy_login(v.replace("'EasyTrip_admin2'", "'%s'" % redis_key).replace('"EasyTrip_admin2"', '"%s"' % redis_key))
          for k, v in js.items()}
    rc, out, err = run_file("insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, "
                            "version, created_at, attributes)\nvalues (586, 66, 30, 'EasyTrip_admin3', 'js_eval_handler', true, 1, 1, "
                            "now(), $J$%s$J$::json);\n" % json.dumps({'js_eval': json.dumps(js, ensure_ascii=False)}, ensure_ascii=False))
    assert rc == 0, err


def put_try_catch():
    """Все три стадии v1/real-pay/token — в try/catch, code и es5 (es5 в конструкторе пересобирается сам)."""
    for alias in ('EasyTrip_admin1', 'EasyTrip_admin2', 'EasyTrip_admin3'):
        js = stage_js(alias)
        js = {'code': wrap(js['code']), 'es5': wrap_es5(js['es5'])}
        rc, out, err = run_file("update api_stages set attributes = $J$%s$J$::json where endpoint_id = 66 and alias = '%s';\n"
                                % (json.dumps({'js_eval': json.dumps(js, ensure_ascii=False)}, ensure_ascii=False), alias))
        assert rc == 0, err


def token_stages():
    return one("select string_agg(s.alias, ',' order by s.sort_order) from api_stages s join api_endpoints e on e.id = s.endpoint_id "
               "where e.method = 'POST' and e.path = 'v1/real-pay/token'")


def node(body, prelude):
    path = os.path.join(W, 'pl_auth_stage.js')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(prelude + '\n' + body)
    try:
        r = subprocess.run(['node', path], capture_output=True)
    finally:
        os.remove(path)
    if r.returncode != 0:
        return {'node_error': r.stderr.decode('utf-8', 'replace')[-300:]}
    return json.loads(r.stdout.decode('utf-8'))


PRELUDE_AUTH = r"""
let reply = null; const calls = [];
const http = {post: (url, body, headers) => { calls.push([url, headers && headers.Authorization]); return reply; }};
const userActions = {loadToken: () => 'user-token'}; const variables = {};
const throws = {responseException: (c, m) => { const e = new Error(m); e.http = c; throw e; }};
function run(f) { try { return {value: f()}; } catch (e) { return {error: (e.http || '') + ': ' + e.message}; } }
"""


def auth_cases(fn_body):
    """Стадия auth/sdk: три ответа v1/real-pay/token."""
    js = """
function stage() {
%s
}
const out = {};
reply = {data: {EasyTrip_admin1: 'a1', EasyTrip_admin2: 'a2', EasyTrip_admin3: 'tok3'}}; out.ok = run(stage);
reply = {data: {EasyTrip_admin1: 'a1', EasyTrip_admin2: 'a2', EasyTrip_admin3: null}}; out.no_token = run(stage);
reply = null; out.no_reply = run(stage);
out.url = calls[0][0]; out.auth = calls[0][1];
process.stdout.write(JSON.stringify(out));
""" % fn_body
    return node(js, PRELUDE_AUTH)


PRELUDE_SIGNIN = r"""
const store = {}; const posts = [];
const redis = {publicGet: k => (k in store ? store[k] : null), publicSet: (k, v, ttl) => { store[k] = v; },
               publicClear: k => { delete store[k]; }};
const b64 = s => Buffer.from(s).toString('base64').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
const fake = b64('{"alg":"HS256"}') + '.' + b64(JSON.stringify({exp: Math.floor(Date.now() / 1000) + 3600})) + '.sig';
let mode = 'ok';
const http = {post: (url, body) => { posts.push(url);
    if (mode === 'down') throw new Error('connection refused');
    return mode === 'ok' ? {code: 0, data: {access_token: fake}} : {code: -1, message: 'bad credentials'}; }};
const variables = {}; const userActions = {loadToken: () => 'user-token'};
function run(f) { try { return {value: f()}; } catch (e) { return {error: String(e.message)}; } }
"""


def signin_cases(code):
    js = """
function stage() {
%s
}
const out = {};
out.ok = run(stage); out.ok_is_token = out.ok.value === fake;
out.cached = run(stage).value === fake;
for (const k in store) delete store[k];
mode = 'bad'; out.bad = run(stage);
mode = 'down'; out.down = run(stage);
out.sign_ins = posts.length;
process.stdout.write(JSON.stringify(out));
""" % code
    return node(js, PRELUDE_SIGNIN)


# ---------------------------------------------------------------------------------------------
print('== P04 на копии platon_1202 со стадией EasyTrip_admin3')
rc, out, err = psql(['-q', '-c', 'drop database if exists %s' % DB, '-c', 'create database %s template platon_1202' % DB], db='postgres')
assert rc == 0, err
put_admin3()
check(token_stages() == 'EasyTrip_admin1,EasyTrip_admin2,EasyTrip_admin3', 'до P04: три стадии в v1/real-pay/token', token_stages())
rc, out, err = psql(['-f', P04])
check(rc == 0, 'P04 накатился', err[-300:])
check(one("select auth_handler || '|' || has_transaction || '|' || state || '|' || "
          "(select string_agg(s.alias || ':' || s.handler, ',') from api_stages s where s.endpoint_id = e.id) "
          "from api_endpoints e where method = 'POST' and path = '%s'" % AUTH) == 'bearer|false|1|_body:js_eval_handler',
      'auth/sdk: bearer, без транзакции, одна JS-стадия _body')
check(token_stages() == 'EasyTrip_admin1,EasyTrip_admin2,EasyTrip_admin3', 'v1/real-pay/token не тронут')
check(DUMMY_PASS not in out and DUMMY_USER not in out, 'вывод P04 не показывает логин и пароль')
rows = re.findall(r'^\s*(\d+)\s*\|\s*(EasyTrip_admin\d)\s*\|\s*(\d)\s*\|\s*(\S+)\s*\|\s*([tf])\s*\|\s*([tf])\s*$', out, re.M)
check(rows == [('10', 'EasyTrip_admin1', '1', 'EasyTrip_admin1', 'f', 'f'), ('20', 'EasyTrip_admin2', '1', 'EasyTrip_admin2', 'f', 'f'),
               ('30', 'EasyTrip_admin3', '1', 'EasyTrip_admin3', 'f', 'f')],
      'проверка 3 файла: три стадии, свои ключи кеша, try/catch пока нет', rows)
rc, out2, err = psql(['-f', P04])
check(rc == 0 and out2.count('INSERT 0 0') == 2, 'повторный P04 ничего не вставил', out2[:300])

put_try_catch()
rc, out3, err = psql(['-f', P04])
rows = re.findall(r'^\s*(\d+)\s*\|\s*(EasyTrip_admin\d)\s*\|\s*(\d)\s*\|\s*(\S+)\s*\|\s*([tf])\s*\|\s*([tf])\s*$', out3, re.M)
check(len(rows) == 3 and all(r[4] == 't' and r[5] == 't' for r in rows), 'после try/catch проверка 3 показывает catch_code и catch_es5', rows)

print('== стадия auth/sdk в Node: code и es5')
js = json.loads(json.loads(one("select s.attributes::text from api_stages s join api_endpoints e on e.id = s.endpoint_id "
                               "where e.path = '%s'" % AUTH))['js_eval'])
r_code = auth_cases(js['code'])
r_es5 = auth_cases(js['es5'])
check(r_code.get('ok') == {'value': 'tok3'} and r_code.get('url') == 'https://easy-trip.com/endpoint/api/v1/real-pay/token'
      and r_code.get('auth') == 'Bearer user-token', 'code: отдаёт EasyTrip_admin3, вызывает token с токеном пользователя', r_code)
check(str(r_code.get('no_token', {}).get('error', '')).startswith('BAD_REQUEST: Realsoft kassasi')
      and str(r_code.get('no_reply', {}).get('error', '')).startswith('BAD_REQUEST: Realsoft kassasi'),
      'code: нет токена или ответа — BAD_REQUEST', r_code)
check(r_es5 == r_code, 'es5 ведёт себя так же, как code', (r_es5, r_code))

print('== стадии входа: без try/catch и с ним')
for alias in ('EasyTrip_admin1', 'EasyTrip_admin2', 'EasyTrip_admin3'):
    rc, o, e = psql(['-q', '-c', 'drop database if exists %s' % DB, '-c', 'create database %s template platon_1202' % DB], db='postgres')
    if alias == 'EasyTrip_admin3':
        put_admin3()
    code = dummy_login(stage_js(alias)['code'])
    raw, wrapped = signin_cases(code), signin_cases(wrap(code))
    check(raw.get('ok_is_token') and raw.get('cached') and 'error' in raw.get('bad', {}) and 'error' in raw.get('down', {}),
          '%s без try/catch: вход и кеш работают, сбой входа — ошибка' % alias, raw)
    check(wrapped.get('ok_is_token') and wrapped.get('cached') and wrapped.get('bad') == {'value': None}
          and wrapped.get('down') == {'value': None}, '%s с try/catch: вход и кеш те же, сбой — null без ошибки' % alias, wrapped)

psql(['-q', '-c', 'drop database if exists %s' % DB], db='postgres')
print('\nпроверок не прошло:', fails)
sys.exit(1 if fails else 0)
