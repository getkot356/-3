"""Integration tests against an isolated database and real local HTTP server."""
import os,tempfile, subprocess, sys,time,http.cookiejar,urllib.request,urllib.parse,urllib.error,re,sqlite3
from pathlib import Path
from socket import socket
root=Path(__file__).parent
tmp=tempfile.TemporaryDirectory()
db=Path(tmp.name)/'test.sqlite3'
with socket() as sock: sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
p=subprocess.Popen([sys.executable,str(root/'app.py')],env={**os.environ,'ENERGY_DB':str(db),'ENERGY_PORT':str(port)},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def client():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def request(op,path,fields=None):
    data=urllib.parse.urlencode(fields).encode() if fields is not None else None
    try:
        with op.open(base+path,data,timeout=5) as r: return r.status,r.read().decode()
    except urllib.error.HTTPError as error:return error.code,error.read().decode()
def csrf(html):return re.search(r'name="csrf" value="([^"]+)"',html).group(1)
def post(op,path,data,source='/login'):
    sc,html=request(op,source)
    return request(op,path,{'csrf':csrf(html),**data})
def passed(n,description): print(f'{n:02d}. PASS — {description}',flush=True)
try:
    for i in range(60):
        try:
            if request(client(),'/')[0]==200:break
        except OSError:time.sleep(.12)
    public=client()
    assert request(public,'/')[0]==200 and request(public,'/register')[0]==200 and request(public,'/login')[0]==200
    passed(1,'Главная, регистрация и вход отвечают HTTP 200')
    s,h=post(public,'/register',{'name':'Тест','email':'test@example.local','password':'Strong123!','confirm':'Wrong123!'},'/register');assert s==400
    passed(2,'Несовпадение паролей отклонено (400)')
    s,h=post(public,'/register',{'name':'Тест','email':'test@example.local','password':'Strong123!','confirm':'Strong123!'},'/register');assert s==200 and 'Личный кабинет' in h
    passed(3,'Регистрация абонента и назначение счёта/счётчика')
    s,h=request(public,'/admin');assert s==403
    passed(4,'Абоненту запрещена панель администратора (403)')
    s,h=post(public,'/reading',{'value':'100'},'/cabinet');assert s==200 and '550,00 ₽' in h
    passed(5,'100 кВт·ч × 5,50 ₽ = 550,00 ₽')
    s,h=post(public,'/reading',{'value':'90'},'/cabinet');assert s==400
    passed(6,'Уменьшение показаний отклонено (400)')
    s,h=post(public,'/ticket',{'subject':'Проверка','body':'Тестовая заявка'},'/cabinet');assert s==200 and 'Проверка' in h
    passed(7,'Обращение сохранено и отображается в кабинете')
    s,h=request(public,'/ticket',{'csrf':'bad','subject':'X','body':'Y'});assert s==403
    passed(8,'Запрос без корректного CSRF-токена отклонён (403)')
    adm=client();s,h=post(adm,'/login',{'email':'admin@demo.local','password':'incorrect'});assert s==400
    s,h=post(adm,'/login',{'email':'admin@demo.local','password':'AdminDemo2026!'});assert s==200 and 'Панель администратора' in h and 'Проверка' in h
    passed(9,'Неверный пароль отклонён; администратор вошёл')
    with sqlite3.connect(db) as c:
        tid=c.execute("SELECT id FROM tickets WHERE subject='Проверка'").fetchone()[0]
        assert c.execute("SELECT pass FROM users WHERE email='test@example.local'").fetchone()[0] != 'Strong123!'
    s,h=post(adm,'/update-ticket',{'id':tid,'status':'Закрыта','reply':'Проверено'},'/admin');assert s==200
    s,h=request(public,'/cabinet');assert 'Проверено' in h and 'Закрыта' in h
    passed(10,'Администратор обработал заявку, ответ виден абоненту')
    post(public,'/logout',{},'/cabinet');s,h=request(public,'/cabinet');assert 'Вход в систему' in h
    passed(11,'Выход завершает сессию; закрытая страница требует вход')
    print('ИТОГ: 11/11 проверок пройдено.')
finally:p.terminate();p.wait(timeout=10);tmp.cleanup()
