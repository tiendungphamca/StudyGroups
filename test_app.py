"""Run the two-account scenario on a temporary copy of the app."""
import tempfile
import subprocess
import shutil
import sys
import time
from pathlib import Path
import urllib.request as u
from datetime import date, timedelta

root = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as folder:
    for filename in ['app.py', 'style.css']:
        shutil.copy(root / filename, folder)
    server = subprocess.Popen([sys.executable, 'app.py'], cwd=folder)
    try:
        for attempt in range(80):
            time.sleep(.05)
            if server.poll() is not None:
                raise RuntimeError('Check that port 8000 is free.')
            if (Path(folder) / 'study.db').exists():
                time.sleep(.2)
                break
        import urllib.request as u, http.cookiejar as cj,urllib.parse as url
        def client():
         return u.build_opener(u.HTTPCookieProcessor(cj.CookieJar()))
        a,m=client(),client()
        def get(path,post=None,expected='',shot=''):
         r=p.open('http://127.0.0.1:8000/'+path,None if post is None else url.urlencode(post).encode())
         s=r.read().decode()
         assert expected in s,s
         return s
        for p,n in [(a,'Alex'),(m,'Mia')]:
         get('mine',None,'Log in')
         d=dict(name=n,email=n+'@example.org',password='testpass')
         get('register',d,'Log in');get('register',d,'already registered');get('login',d,'No sessions')
        p=a
        d=dict(title='Sprint review',subject='CPAN 359',description='Review user stories together.',date=str(date.today()+timedelta(days=7)),start='15:00',end='14:00',location='Room 204')
        get('create',d,'future start','invalid')
        d['end']='16:00'
        get('create',d,'Organizer','owner')
        get('participants?id=1',None,'Nobody')
        p=m
        get('',None,'Sprint review','list');get('details?id=1',None,'Join session','join')
        get('join?id=1',{},'Room 204','mine');get('join?id=1',{},'My Sessions')
        for t in ['edit','cancel','participants']:get(t+'?id=1',{},'Only the organizer')
        p=a
        assert get('participants?id=1',None,'Mia','people').count('Mia')==1
        p=m
        get('details?id=1',None,'Leave session','leave');get('leave?id=1',{},'No sessions','empty')
        p=a
        get('participants?id=1',None,'Nobody')
        p=m
        get('join?id=1',{},'Room 204')
        p=a
        d['location']='Room 310'
        get('edit?id=1',d,'Room 310')
        p=m
        for t in ('','details?id=1','mine'):get(t,None,'Room 310','room' if t=='mine' else '')
        p=a
        get('cancel?id=1',None,'Confirm cancellation','confirm');get('cancel?id=1',{},'Cancelled')
        p=m
        get('mine',None,'Cancelled','cancel');get('',None,'No sessions');get('join?id=1',{},'no longer available')
        get('logout',{},'Log in');get('mine',None,'Log in')
        print('Passed')
    finally:
        server.terminate()
        server.wait()
