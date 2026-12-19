"""Group 6 study scheduler. Run with python app.py on a local computer."""
from datetime import datetime
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from html import escape
from http.cookies import SimpleCookie
from pathlib import Path
from secrets import token_hex
import sqlite3
from urllib.parse import parse_qsl
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parent
db = sqlite3.connect(ROOT / 'study.db')
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, salt TEXT, digest BLOB);
CREATE TABLE IF NOT EXISTS sessions(
 id INTEGER PRIMARY KEY, owner INTEGER, title TEXT, subject TEXT, description TEXT,
 date TEXT, start TEXT, end TEXT, location TEXT, cancelled INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS members(
 session INTEGER, student INTEGER, PRIMARY KEY(session, student));
""")
logins = {}
fields = ['title', 'subject', 'description', 'date', 'start', 'end', 'location']


def one(sql, *params):
    return db.execute(sql, params).fetchone()


def digest(password, salt):
    return pbkdf2_hmac('sha256', password.encode(), salt.encode(), 600000)


def form(names, button, values=None):
    values = dict(values or {})
    types = dict(email='email', password='password', date='date', start='time', end='time')
    html = '<form method="post">'
    for key in names:
        value = '' if key == 'password' else escape(values.get(key, ''))
        kind = types.get(key, 'text')
        html += f'<label>{key.title()}<input required name="{key}" type="{kind}" value="{value}"></label>'
    return html + f'<button>{button}</button></form>'


def card(row):
    status = 'Cancelled' if row['cancelled'] else ('Upcoming' if row['date']+' '+row['start'] > datetime.now().strftime('%Y-%m-%d %H:%M') else 'Started')
    return (f'<article><strong>{status}</strong><a href="/details?id={row["id"]}">'
            f'{escape(row["title"])}</a> · {escape(row["subject"])}'
            f'<p>{row["date"]} · {row["start"]} – {row["end"]} · {escape(row["location"])}</p></article>')


def schedule(path, sid, user, data, post):
    uid = user['id']
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    if path in ('/', '/mine'):
        if path == '/':
            title = 'Upcoming sessions'
            rows = db.execute("SELECT * FROM sessions WHERE cancelled=0 AND date||' '||start>? ORDER BY date,start", (now,))
        else:
            title = 'My Sessions'
            rows = db.execute("""SELECT * FROM sessions WHERE owner=? OR id IN
                (SELECT session FROM members WHERE student=?) ORDER BY date,start""", (uid, uid))
        return f'<h1>{title}</h1>' + (''.join(map(card, rows)) or 'No sessions yet.')

    row = one('SELECT s.*, u.name FROM sessions s JOIN users u ON u.id=s.owner WHERE s.id=?', sid)
    if path != '/create' and not row:
        return 'Session not found.'
    owner = row and row['owner'] == uid
    active = row and not row['cancelled'] and row['date'] + ' ' + row['start'] > now
    joined = one('SELECT 1 FROM members WHERE session=? AND student=?', sid, uid)
    if path in ('/edit', '/cancel', '/participants') and not owner:
        return 'Only the organizer can do this.'
    if path not in ('/create', '/details', '/participants') and not active:
        return 'This session is no longer available.'

    if path in ('/create', '/edit'):
        title = 'Create session' if path == '/create' else 'Edit session'
        page = f'<h1>{title}</h1>' + form(fields, 'Save session', data if post else row)
        if not post:
            return page
        values = [data.get(k, '').strip() for k in fields]
        if not all(values):
            return '<b>Complete every field.</b>' + page
        date, start, end = values[3:6]
        try:
            for time in (start, end):
                stamp = date + ' ' + time
                if datetime.strptime(stamp, '%Y-%m-%d %H:%M').strftime('%Y-%m-%d %H:%M') != stamp:
                    raise ValueError
        except ValueError:
            return '<b>Check the date and times.</b>' + page
        if date + ' ' + start <= now or end <= start:
            return '<b>Choose a future start and a later end time.</b>' + page
        if path == '/create':
            sid = db.execute('INSERT INTO sessions(owner,title,subject,description,date,start,end,location) VALUES(?,?,?,?,?,?,?,?)', [uid]+values).lastrowid
        else:
            db.execute('UPDATE sessions SET title=?,subject=?,description=?,date=?,start=?,end=?,location=? WHERE id=?', values+[sid])
        return f'/details?id={sid}'

    if path == '/participants':
        names = db.execute('SELECT name FROM members JOIN users ON users.id=student WHERE session=? ORDER BY name', (sid,))
        return '<h1>Participants</h1>' + card(row) + (''.join(f'<p>{escape(n[0])}</p>' for n in names) or 'Nobody has joined yet.')
    if path == '/cancel':
        if not post:
            return '<h1>Cancel this session?</h1>' + card(row) + form([], 'Confirm cancellation')
        db.execute('UPDATE sessions SET cancelled=1 WHERE id=?', (sid,))
        return '/mine'
    if post and not owner and path in ('/join', '/leave'):
        if path == '/join':
            db.execute('INSERT OR IGNORE INTO members VALUES(?,?)', (sid, uid))
        else:
            db.execute('DELETE FROM members WHERE session=? AND student=?', (sid, uid))
        return '/mine'
    page = ('<h1>Session details</h1>' + card(row) + f'<p>{escape(row["description"])}</p>'
            f'<p>Organizer · {escape(row["name"])}</p>')
    if owner:
        page += f'<a href="/participants?id={sid}">Participants</a> '
        if active:
            page += f'<a href="/edit?id={sid}">Edit</a> <a href="/cancel?id={sid}">Cancel session</a>'
    elif active:
        action = 'leave' if joined else 'join'
        page += f'<form method="post" action="/{action}?id={sid}"><button>{action.title()} session</button></form>'
    return page


def application(env, respond):
    path = env['PATH_INFO']
    post = env['REQUEST_METHOD'] == 'POST'
    cookie = SimpleCookie(env.get('HTTP_COOKIE', ''))
    token = cookie['login'].value if 'login' in cookie else ''
    user = logins.get(token)
    headers = [('Content-Type', 'text/html; charset=utf-8'), ('Cache-Control', 'no-store')]
    if post and env.get('HTTP_ORIGIN', 'http://127.0.0.1:8000') != 'http://127.0.0.1:8000':
        respond('403 Forbidden', headers)
        return [b'Invalid origin']
    data = dict(parse_qsl(env['wsgi.input'].read(min(int(env.get('CONTENT_LENGTH') or 0), 65536)).decode())) if post else {}
    sid = dict(parse_qsl(env['QUERY_STRING'])).get('id', '')
    sid = sid if sid.isascii() and sid.isdigit() else ''
    nav = '<a href="/register">Register</a><a href="/login">Log in</a>'
    with db:
        if path == '/logout' and post:
            logins.pop(token, None)
            page = '/login'
        elif not user:
            register = path == '/register'
            title = 'Register' if register else 'Log in'
            page = f'<h1>{title}</h1>' + form(['name','email','password'] if register else ['email','password'], title)
            if post and path in ('/login', '/register'):
                email = data.get('email','').strip().lower()
                name = data.get('name','').strip()
                password = data.get('password','')
                account = one('SELECT * FROM users WHERE email=?', email)
                if register:
                    if account:
                        page = '<b>Email already registered.</b>' + page
                    elif name and '@' in email and password.strip():
                        salt = token_hex(16)
                        db.execute('INSERT INTO users(name,email,salt,digest) VALUES(?,?,?,?)', (name,email,salt,digest(password,salt)))
                        page = '/login'
                    else:
                        page = '<b>Enter a name, email and password.</b>' + page
                elif account and compare_digest(account['digest'], digest(password,account['salt'])):
                    token = token_hex(32)
                    logins[token] = account
                    headers.append(('Set-Cookie', f'login={token}; HttpOnly; SameSite=Strict; Path=/'))
                    page = '/'
                else:
                    page = '<b>Check your email and password.</b>' + page
        else:
            nav = ('<a href="/">Upcoming</a><a href="/mine">My Sessions</a><a href="/create">Create</a>'
                   f'<form method="post" action="/logout"><button>Log out</button></form>')
            page = f'<small>Signed in as {escape(user["name"])}</small>' + (result := schedule(path,sid,user,data,post))
            if result.startswith('/'):
                page = result
    if page.startswith('/'):
        respond('303 See Other', headers + [('Location', page)])
        return [b'']
    respond('200 OK', headers)
    style = (ROOT / 'style.css').read_text()
    return [f'<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Study Groups</title><style>{style}</style><nav>Study Groups {nav}</nav><main>{page}</main></html>'.encode()]


if __name__ == '__main__':
    with make_server('127.0.0.1', 8000, application) as server:
        print('Open http://127.0.0.1:8000')
        server.serve_forever()
