from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sqlite3, hashlib, hmac, secrets, time, os, re, json
from urllib.parse import parse_qs, urlsplit
from http.cookies import SimpleCookie
from html import escape
from pathlib import Path
from datetime import date
from decimal import Decimal
ROOT=Path(__file__).parent
DB=os.getenv('ENERGY_DB',str(ROOT/'energy.sqlite3'))
TARIFF=550 # учебный тариф, копейки за кВт·ч
def conn():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c
def hashpw(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(salt),250000).hex()
def checkpw(p,h):
    return hmac.compare_digest(hashpw(p,h.split(':')[0]),h)
def money(c): return f'{c/100:,.2f}'.replace(',',' ').replace('.',',')+' ₽'
def e(x): return escape(str(x),quote=True)
def init():
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,pass TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('customer','admin')),account TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS meters(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),serial TEXT UNIQUE NOT NULL,last INTEGER NOT NULL CHECK(last>=0));
        CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY,meter_id INTEGER NOT NULL REFERENCES meters(id),value INTEGER NOT NULL,used INTEGER NOT NULL,stamp TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS bills(id INTEGER PRIMARY KEY,reading_id INTEGER UNIQUE NOT NULL REFERENCES readings(id),user_id INTEGER NOT NULL REFERENCES users(id),amount INTEGER NOT NULL,stamp TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),subject TEXT NOT NULL,body TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'Новая',reply TEXT NOT NULL DEFAULT '',stamp TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),csrf TEXT NOT NULL,until INTEGER NOT NULL);
        ''')
        if not c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            c.execute('INSERT INTO users VALUES(1,?,?,?,?,NULL)',('Администратор','admin@demo.local',hashpw('AdminDemo2026!'),'admin'))
            c.execute('INSERT INTO users VALUES(2,?,?,?,?,?)',('Иван Петров','abonent@demo.local',hashpw('ClientDemo2026!'),'customer','100000000001'))
            c.execute('INSERT INTO meters VALUES(1,2,?,1250)',('EM-104582',))
            c.execute('INSERT INTO readings VALUES(1,1,1250,120,?)',('2026-11-25',))
            c.execute('INSERT INTO bills VALUES(1,1,2,66000,?)',('2026-11-25',))
            c.execute('INSERT INTO tickets(user_id,subject,body,stamp) VALUES(2,?,?,?)',('Уточнение начисления','Прошу уточнить начисление за ноябрь.','2026-12-01'))
def form(action,csrf,body,button):
    return f'<form method="post" action="{action}"><input type="hidden" name="csrf" value="{e(csrf)}">{body}<button class="primary" type="submit">{e(button)}</button></form>'
def field(label,name,type='text',extra=''):
    return f'<label>{e(label)}<input name="{name}" type="{type}" required {extra}></label>'
def table(headers,rows):
    return '<table><thead><tr>'+''.join(f'<th>{e(x)}</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{x}</td>' for x in r)+'</tr>' for r in rows)+'</tbody></table>' if rows else '<p class="muted">Пока нет записей.</p>'
def layout(title,content,user,csrf,msg=''):
    nav='<a href="/">Главная</a>'
    if not user: nav+='<a href="/login">Войти</a><a class="navbtn" href="/register">Регистрация</a>'
    else:
        nav += '<a href="/admin">Панель администратора</a>' if user['role']=='admin' else '<a href="/cabinet">Личный кабинет</a>'
        nav += f'<span>{e(user["name"])}</span>'+form('/logout',csrf,'','Выйти')
    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} — ЭнергоЛиния</title><link rel="stylesheet" href="/style.css"></head><body><header><div class="top"><a class="brand" href="/">⚡ ЭнергоЛиния</a><nav>{nav}</nav></div></header><main>{('<div class="notice" role="status">'+e(msg)+'</div>') if msg else ''}{content}</main><footer>ЭнергоЛиния · Учебная информационная система · ПМ.05</footer></body></html>'''
def auth_content(kind,csrf):
    if kind=='register':
        inputs=field('Фамилия и имя','name',extra='maxlength="100"')+field('Электронная почта','email','email', 'maxlength="150"')+field('Пароль (не менее 8 символов)','password','password','minlength="8" maxlength="128"')+field('Повторите пароль','confirm','password','minlength="8" maxlength="128"')
        return '<section class="auth"><div class="authaside"><h2>Подключите личный кабинет</h2><p>Передавайте показания, проверяйте начисления и обращайтесь в службу поддержки.</p></div><div class="authform"><h1>Регистрация</h1><p class="muted">Создайте аккаунт абонента</p>'+form('/register',csrf,inputs,'Зарегистрироваться')+'<p>Уже есть аккаунт? <a href="/login">Войти</a></p></div></section>'
    inputs=field('Электронная почта','email','email')+field('Пароль','password','password')
    return '<section class="auth"><div class="authaside"><h2>Ваши услуги в одном месте</h2><p>Управление лицевым счётом и показаниями без посещения офиса.</p></div><div class="authform"><h1>Вход в систему</h1><p class="muted">Введите данные своей учётной записи</p>'+form('/login',csrf,inputs,'Войти')+'<p>Нет аккаунта? <a href="/register">Зарегистрироваться</a></p></div></section>'
def home():
    return '''<section class="hero"><div><p class="eyebrow">ЛИЧНЫЙ КАБИНЕТ АБОНЕНТА</p><h1>Электроэнергия<br>под контролем</h1><p>Передавайте показания счётчика, узнавайте начисления и отправляйте обращения в одном месте.</p><div class="actions"><a class="primary" href="/login">Войти в кабинет</a><a class="secondary" href="/register">Создать аккаунт</a></div></div><div class="herocard"><div class="meter-icon">⚡</div><h2>Передача показаний</h2><p>Укажите текущее значение прибора учёта. Система рассчитает расход и сумму начисления.</p><span class="tag">Учебные данные</span></div></section><h2>Услуги</h2><div class="cards"><article><h3>Показания</h3><p>Внесение и история показаний счётчика.</p><a href="/cabinet">Передать показания →</a></article><article><h3>Начисления</h3><p>Объём потребления и стоимость электроэнергии.</p><a href="/cabinet#bills">Посмотреть начисления →</a></article><article><h3>Обращения</h3><p>Заявки и ответы специалиста.</p><a href="/cabinet#tickets">Написать обращение →</a></article></div>'''
def cabinet(c,u,csrf):
    m=c.execute('SELECT * FROM meters WHERE user_id=?',(u['id'],)).fetchone()
    readings=c.execute('SELECT * FROM readings WHERE meter_id=? ORDER BY id DESC',(m['id'],)).fetchall()
    bills=c.execute('SELECT * FROM bills WHERE user_id=? ORDER BY id DESC',(u['id'],)).fetchall()
    tickets=c.execute('SELECT * FROM tickets WHERE user_id=? ORDER BY id DESC',(u['id'],)).fetchall()
    return f'''<h1>Личный кабинет</h1><p class="muted">{e(u['name'])} · Лицевой счёт {e(u['account'])}</p><div class="stats"><article><small>Номер счётчика</small><strong>{e(m['serial'])}</strong></article><article><small>Последние показания</small><strong>{m['last']} кВт·ч</strong></article><article><small>Последнее начисление</small><strong>{money(bills[0]['amount']) if bills else '0,00 ₽'}</strong></article></div><div class="subnav"><a href="#readings">Показания</a><a href="#bills">Начисления</a><a href="#tickets">Обращения</a></div><section class="panel" id="readings"><h2>Передать показания</h2><p>Учебный тариф: 5,50 ₽/кВт·ч</p>{form('/reading',csrf,field('Текущее значение, кВт·ч','value','number',f'min="{m["last"]}" max="999999999" step="1"'),'Передать')}{table(['Дата','Показания','Расход'],[[e(r['stamp']),e(r['value']),e(r['used'])+' кВт·ч'] for r in readings])}</section><section class="panel" id="bills"><h2>Начисления</h2>{table(['Дата','Сумма'],[[e(b['stamp']),money(b['amount'])] for b in bills])}</section><section class="panel" id="tickets"><h2>Обращения</h2>{form('/ticket',csrf,field('Тема','subject',extra='maxlength="120"')+'<label>Описание<textarea name="body" required maxlength="2000"></textarea></label>','Отправить обращение')}{table(['№','Тема','Статус','Ответ'],[[e(t['id']),e(t['subject']),e(t['status']),e(t['reply'] or '—')] for t in tickets])}</section>'''
def admin(c,csrf):
    users=c.execute("SELECT * FROM users WHERE role='customer'").fetchall()
    meters=c.execute('SELECT meters.*,users.name FROM meters JOIN users ON users.id=meters.user_id').fetchall()
    readings=c.execute('SELECT readings.*,meters.serial,users.name FROM readings JOIN meters ON meters.id=readings.meter_id JOIN users ON users.id=meters.user_id ORDER BY readings.id DESC').fetchall()
    bills=c.execute('SELECT bills.*,users.name FROM bills JOIN users ON users.id=bills.user_id ORDER BY bills.id DESC').fetchall()
    tickets=c.execute('SELECT tickets.*,users.name FROM tickets JOIN users ON users.id=tickets.user_id ORDER BY tickets.id DESC').fetchall()
    def process(t):
        controls=f'<input type="hidden" name="id" value="{t["id"]}"><label>Статус<select name="status"><option>Новая</option><option>В работе</option><option>Закрыта</option></select></label><label>Ответ<textarea name="reply" maxlength="2000">{e(t["reply"])}</textarea></label>'
        return form('/update-ticket',csrf,controls,'Сохранить')
    return f'''<h1>Панель администратора</h1><p class="muted">Обслуживание абонентов и обработка обращений</p><div class="stats"><article><small>Абонентов</small><strong>{len(users)}</strong></article><article><small>Приборов учёта</small><strong>{len(meters)}</strong></article><article><small>Новых обращений</small><strong>{sum(t['status']=='Новая' for t in tickets)}</strong></article></div><div class="subnav"><a href="#users">Абоненты</a><a href="#meters">Приборы</a><a href="#readings">Показания</a><a href="#bills">Начисления</a><a href="#tickets">Заявки</a></div><section class="panel" id="tickets"><h2>Очередь обращений</h2>{table(['№','Абонент и тема','Статус','Обработка'],[[e(t['id']),e(t['name'])+'<br>'+e(t['subject'])+'<br>'+e(t['body']),e(t['status']),process(t)] for t in tickets])}</section><section class="panel" id="users"><h2>Абоненты</h2>{table(['ФИО','Счёт','Email'],[[e(a['name']),e(a['account']),e(a['email'])] for a in users])}</section><section class="panel" id="meters"><h2>Приборы учёта</h2>{table(['Абонент','Номер','Показания'],[[e(m['name']),e(m['serial']),e(m['last'])] for m in meters])}</section><section class="panel" id="readings"><h2>Показания</h2>{table(['Прибор','Дата','Значение','Расход'],[[e(r['serial']),e(r['stamp']),e(r['value']),e(r['used'])] for r in readings])}</section><section class="panel" id="bills"><h2>Начисления</h2>{table(['Абонент','Дата','Сумма'],[[e(b['name']),e(b['stamp']),money(b['amount'])] for b in bills])}</section>'''
class Handler(BaseHTTPRequestHandler):
    def session(self,c):
        ck=SimpleCookie(self.headers.get('Cookie','')); token=ck['session'].value if 'session' in ck else ''
        row=c.execute('SELECT * FROM sessions WHERE token=? AND until>?',(token,int(time.time()))).fetchone()
        self.new_cookie=None
        if not row:
            token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32)
            c.execute('INSERT INTO sessions VALUES(?,NULL,?,?)',(token,csrf,int(time.time())+3600));self.new_cookie=token
            row=c.execute('SELECT * FROM sessions WHERE token=?',(token,)).fetchone()
        u=c.execute('SELECT * FROM users WHERE id=?',(row['user_id'],)).fetchone()
        return row,u
    def headers_out(self,status,ctype='text/html; charset=utf-8',location=None):
        self.send_response(status);self.send_header('Content-Type',ctype)
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Cache-Control','no-store')
        if getattr(self,'new_cookie',None):self.send_header('Set-Cookie',f'session={self.new_cookie}; HttpOnly; SameSite=Lax; Path=/; Max-Age=3600')
        if location:self.send_header('Location',location)
        self.end_headers()
    def page(self,content,s,u,status=200,msg='',title='ИС'):
        self.headers_out(status);self.wfile.write(layout(title,content,u,s['csrf'],msg).encode())
    def redirect(self,to): self.headers_out(303,location=to)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/style.css':
            self.new_cookie=None;self.headers_out(200,'text/css; charset=utf-8');self.wfile.write((ROOT/'style.css').read_bytes());return
        with conn() as c:
            s,u=self.session(c)
            if path=='/':self.page(home(),s,u,title='Главная')
            elif path in ('/register','/login'):self.page(auth_content(path[1:],s['csrf']),s,u,title='Регистрация' if path=='/register' else 'Вход')
            elif path in ('/cabinet','/admin'):
                if not u:self.redirect('/login')
                elif path=='/cabinet' and u['role']=='customer':self.page(cabinet(c,u,s['csrf']),s,u,title='Личный кабинет')
                elif path=='/admin' and u['role']=='admin':self.page(admin(c,s['csrf']),s,u,title='Панель администратора')
                else:self.page('<h1>Доступ запрещён</h1>',s,u,403)
            else:self.page('<h1>Страница не найдена</h1>',s,u,404)
    def do_POST(self):
        path=urlsplit(self.path).path
        size=int(self.headers.get('Content-Length',0))
        if not 0<size<=16000: self.new_cookie=None;self.headers_out(400);return
        d={k:v[0].strip() for k,v in parse_qs(self.rfile.read(size).decode('utf-8'),keep_blank_values=True).items()}
        with conn() as c:
            s,u=self.session(c)
            if not hmac.compare_digest(d.get('csrf',''),s['csrf']):self.page('<h1>Запрос отклонён</h1>',s,u,403);return
            def reject(msg,content=None):self.page(content or '<h1>Ошибка</h1><a href="/">На главную</a>',s,u,400,msg)
            def login(uid):
                token=secrets.token_urlsafe(32)
                c.execute('DELETE FROM sessions WHERE token=?',(s['token'],))
                c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(token,uid,secrets.token_urlsafe(32),int(time.time())+3600));self.new_cookie=token
            if path=='/register':
                name=d.get('name','');email=d.get('email','').lower();pw=d.get('password','')
                if not (1<=len(name)<=100 and len(email)<=150 and re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) and 8<=len(pw)<=128 and pw==d.get('confirm')):reject('Проверьте заполнение полей и совпадение паролей.',auth_content('register',s['csrf']));return
                try:
                    uid=c.execute('INSERT INTO users(name,email,pass,role,account) VALUES(?,?,?,?,?)',(name,email,hashpw(pw),'customer',str(secrets.randbelow(900000000000)+100000000000))).lastrowid
                    c.execute('INSERT INTO meters(user_id,serial,last) VALUES(?,?,0)',(uid,'DEMO-'+str(uid)))
                except sqlite3.IntegrityError:reject('Не удалось создать аккаунт: проверьте уникальность email.',auth_content('register',s['csrf']));return
                login(uid);self.redirect('/cabinet')
            elif path=='/login':
                found=c.execute('SELECT * FROM users WHERE email=?',(d.get('email','').lower(),)).fetchone()
                if not found or not checkpw(d.get('password',''),found['pass']): reject('Неверные данные для входа.',auth_content('login',s['csrf']));return
                login(found['id']);self.redirect('/admin' if found['role']=='admin' else '/cabinet')
            elif path=='/logout':
                c.execute('DELETE FROM sessions WHERE token=?',(s['token'],));self.redirect('/')
            elif path in ('/reading','/ticket'):
                if not u or u['role']!='customer':self.page('<h1>Доступ запрещён</h1>',s,u,403);return
                if path=='/reading':
                    m=c.execute('SELECT * FROM meters WHERE user_id=?',(u['id'],)).fetchone()
                    raw=d.get('value','')
                    if not re.fullmatch(r'[0-9]{1,9}',raw) or int(raw)<m['last']:reject('Показания должны быть целыми и не ниже предыдущих.',cabinet(c,u,s['csrf']));return
                    val=int(raw); used=val-m['last']; stamp=date.today().isoformat()
                    c.execute('BEGIN IMMEDIATE') if not c.in_transaction else None
                    m=c.execute('SELECT * FROM meters WHERE user_id=?',(u['id'],)).fetchone()
                    used=val-m['last']
                    if used<0:reject('Показания ниже уже сохранённых.',cabinet(c,u,s['csrf']));return
                    rid=c.execute('INSERT INTO readings(meter_id,value,used,stamp) VALUES(?,?,?,?)',(m['id'],val,used,stamp)).lastrowid
                    c.execute('INSERT INTO bills(reading_id,user_id,amount,stamp) VALUES(?,?,?,?)',(rid,u['id'],used*TARIFF,stamp));c.execute('UPDATE meters SET last=? WHERE id=?',(val,m['id']))
                else:
                    subject=d.get('subject','');body=d.get('body','')
                    if not 1<=len(subject)<=120 or not 1<=len(body)<=2000:reject('Заполните тему и описание.',cabinet(c,u,s['csrf']));return
                    c.execute('INSERT INTO tickets(user_id,subject,body,stamp) VALUES(?,?,?,?)',(u['id'],subject,body,date.today().isoformat()))
                self.redirect('/cabinet')
            elif path=='/update-ticket':
                if not u or u['role']!='admin':self.page('<h1>Доступ запрещён</h1>',s,u,403);return
                if d.get('status') not in ('Новая','В работе','Закрыта') or len(d.get('reply',''))>2000 or not d.get('id','').isdigit():reject('Недопустимый статус или ответ.');return
                c.execute('UPDATE tickets SET status=?,reply=? WHERE id=?',(d['status'],d.get('reply',''),int(d['id']))); self.redirect('/admin')
            else:self.page('<h1>Страница не найдена</h1>',s,u,404)
if __name__=='__main__':
    init();port=int(os.getenv('ENERGY_PORT','8000'));print(f'http://127.0.0.1:{port}',flush=True);ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
