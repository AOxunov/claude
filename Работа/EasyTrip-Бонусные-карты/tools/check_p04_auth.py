"""P04 на копии platon: перенос стадии EasyTrip_admin3 (вход SDK Realsoft) в v1/ti/real-pay/auth/sdk и её JS
в Node с заглушками http, redis и userActions.

Стадия EasyTrip_admin3 в копии — копия EasyTrip_admin2 с подставными логином и паролем. Код стадий и
логины не печатаются.

  python -I tools/check_p04_auth.py P04-Platon-покупка-карты.sql

Нужна копия platon_1202 (дамп 02.12.2026) и Node. Рабочая база pl_auth пересоздаётся и в конце удаляется.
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


def fake_stage(redis_key):
    """Атрибуты стадии EasyTrip_admin3: код EasyTrip_admin2, свой ключ кеша, подставной логин."""
    attrs = json.loads(one("select attributes::text from api_stages where endpoint_id = 66 and alias = 'EasyTrip_admin2'"))
    js = json.loads(attrs['js_eval'])
    for k in ('code', 'es5'):
        t = js[k].replace("'EasyTrip_admin2'", "'%s'" % redis_key).replace('"EasyTrip_admin2"', '"%s"' % redis_key)
        t = re.sub(r'("?username"?\s*:\s*)("[^"]*"|\'[^\']*\')', lambda m: m.group(1) + '"%s"' % DUMMY_USER, t)
        t = re.sub(r'("?password"?\s*:\s*)("[^"]*"|\'[^\']*\')', lambda m: m.group(1) + '"%s"' % DUMMY_PASS, t)
        js[k] = t
    attrs['js_eval'] = json.dumps(js, ensure_ascii=False)
    return json.dumps(attrs, ensure_ascii=False)


def fresh(redis_key='EasyTrip_admin3', with_stage=True):
    rc, out, err = psql(['-q', '-c', 'drop database if exists %s' % DB, '-c', 'create database %s template platon_1202' % DB], db='postgres')
    assert rc == 0, err
    if with_stage:
        path = os.path.join(W, 'auth_stage.sql')
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write("insert into api_stages (id, endpoint_id, sort_order, alias, handler, serialize_result, state, version, created_at, attributes)\n"
                    "values (586, 66, 30, 'EasyTrip_admin3', 'js_eval_handler', true, 1, 1, now(), $J$%s$J$::json);\n" % fake_stage(redis_key))
        rc, out, err = psql(['-q', '-f', path])
        os.remove(path)
        assert rc == 0, err


def run_p04():
    return psql(['-f', P04])


def where_stage():
    return one("select e.path || '|' || s.alias || '|' || s.sort_order from api_stages s join api_endpoints e on e.id = s.endpoint_id where s.id = 586")


def token_stages():
    return one("select string_agg(s.alias, ',' order by s.sort_order) from api_stages s join api_endpoints e on e.id = s.endpoint_id "
               "where e.method = 'POST' and e.path = 'v1/real-pay/token'")


def node_run(code):
    """Тело стадии в Node с заглушками http, redis и userActions: вход, кеш, сбой входа."""
    js = r"""
const store = {}; const posts = [];
const redis = {publicGet: k => (k in store ? store[k] : null), publicSet: (k, v, ttl) => { store[k] = v; },
               publicClear: k => { delete store[k]; }};
const b64 = s => Buffer.from(s).toString('base64').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
const fake = b64('{"alg":"HS256"}') + '.' + b64(JSON.stringify({exp: Math.floor(Date.now() / 1000) + 3600})) + '.sig';
let mode = 'ok';
const http = {post: (url, body) => { posts.push([url, body.username === '%(u)s' && body.password === '%(p)s']);
                                     return mode === 'ok' ? {code: 0, data: {access_token: fake}} : {code: -1, message: 'bad'}; }};
const variables = {}; const userActions = {loadToken: () => 'user-token'};
function stage() {
%(code)s
}
const r1 = stage(); const r2 = stage();
mode = 'fail'; for (const k in store) delete store[k];
let err = null; try { stage(); } catch (e) { err = String(e.message); }
process.stdout.write(JSON.stringify({token: r1 === fake, cached: r2 === fake, sign_ins: posts.length,
    prod_url: posts.length > 0 && posts[0][0] === 'https://api-checkout.realpay.uz/api/merchant/sdk/auth/sign-in',
    own_login: posts.length > 0 && posts[0][1], keys: Object.keys(store), fail_throws: err !== null}));
""" % {'u': DUMMY_USER, 'p': DUMMY_PASS, 'code': code}
    path = os.path.join(W, 'auth_stage.js')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(js)
    r = subprocess.run(['node', path], capture_output=True)
    os.remove(path)
    return json.loads(r.stdout.decode('utf-8')) if r.returncode == 0 else {'node_error': r.stderr.decode('utf-8', 'replace')[-300:]}


print('== стадия EasyTrip_admin3 в v1/real-pay/token, свой ключ кеша')
fresh()
check(token_stages() == 'EasyTrip_admin1,EasyTrip_admin2,EasyTrip_admin3', 'до P04: три стадии в v1/real-pay/token', token_stages())
rc, out, err = run_p04()
check(rc == 0, 'P04 накатился', err[-300:])
check(where_stage() == AUTH + '|_body|10', 'стадия 586 переехала в auth/sdk как _body', where_stage())
check(token_stages() == 'EasyTrip_admin1,EasyTrip_admin2', 'в v1/real-pay/token остались admin1 и admin2', token_stages())
check(one("select auth_handler || '|' || has_transaction || '|' || state from api_endpoints where method = 'POST' and path = '%s'" % AUTH)
      == 'bearer|false|1', 'auth/sdk: bearer, без транзакции, включён')
check(DUMMY_PASS not in out and DUMMY_USER not in out, 'вывод P04 не показывает логин и пароль')
m = re.search(r'v1/ti/real-pay/auth/sdk\s*\|\s*586\s*\|\s*_body\s*\|\s*1\s*\|\s*EasyTrip_admin3\s*\|\s*t\s*\|\s*t', out)
check(m is not None, 'проверка 3 файла: _body, state 1, свой ключ EasyTrip_admin3, own_cache и prod_signin — да', out[-1500:])
check(re.search(r'10\s*\|\s*EasyTrip_admin1\s*\|\s*1\s*\n\s*20\s*\|\s*EasyTrip_admin2\s*\|\s*1\s*\n\(2', out) is not None,
      'проверка 4 файла: в v1/real-pay/token две стадии', out[-400:])
rc, out2, err = run_p04()
check(rc == 0 and 'UPDATE 0' in out2 and out2.count('INSERT 0 0') == 2, 'повторный P04: ничего не вставил и не двигал', out2[:600])
check(where_stage() == AUTH + '|_body|10' and token_stages() == 'EasyTrip_admin1,EasyTrip_admin2', 'после повтора всё на месте')

code = json.loads(json.loads(one("select attributes::text from api_stages where id = 586"))['js_eval'])['code']
r = node_run(code)
check(r.get('token') and r.get('cached') and r.get('sign_ins') == 2 and r.get('prod_url') and r.get('own_login')
      and r.get('keys') == [] and r.get('fail_throws'),
      'JS: _body — токен; второй вызов из кеша; вход на api-checkout своим логином; сбой входа — ошибка', r)

print('== ключ кеша скопирован от EasyTrip_admin2')
fresh(redis_key='EasyTrip_admin2')
rc, out, err = run_p04()
m = re.search(r'v1/ti/real-pay/auth/sdk\s*\|\s*586\s*\|\s*_body\s*\|\s*1\s*\|\s*EasyTrip_admin2\s*\|\s*f\s*\|\s*t', out)
check(rc == 0 and m is not None, 'проверка 3 показывает чужой ключ: own_cache = false', out[-1200:])

print('== стадии EasyTrip_admin3 нет')
fresh(with_stage=False)
rc, out, err = run_p04()
check(rc == 0 and one("select count(*) from api_stages s join api_endpoints e on e.id = s.endpoint_id where e.path = '%s'" % AUTH) == '0'
      and token_stages() == 'EasyTrip_admin1,EasyTrip_admin2', 'auth/sdk создан без стадий, v1/real-pay/token не тронут')

psql(['-q', '-c', 'drop database if exists %s' % DB], db='postgres')
print('\nпроверок не прошло:', fails)
sys.exit(1 if fails else 0)
