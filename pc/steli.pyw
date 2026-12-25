# -*- coding: utf-8 -*-
"""Стелі: програма для Windows. Вікно Edge WebView2, файли застосунку на диску, дані з GitHub."""
import base64, ctypes, hashlib, hmac, json, os, re, secrets, shutil, ssl, subprocess, sys, tempfile, threading, time
import traceback, urllib.request, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = os.environ.get('STELI_SITE', 'https://hm7dcbffhc-max.github.io/Steli/')
WIN = sys.platform == 'win32'
BASE = Path(__file__).resolve().parent
APP = BASE / 'app'
DATA = Path(os.environ.get('STELI_DATA') or (Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Steli'))
DATA.mkdir(parents=True, exist_ok=True)
PORTS = [47831, 47832, 47833, 47834]
KEY = secrets.token_urlsafe(24)
LOCK = threading.RLock()
STATE = {'win': None, 'dirty': False, 'open': None, 'port': None, 'closing': False}
NOWIN = 0x08000000 if WIN else 0


def log(msg):
    try:
        p = DATA / 'log.txt'
        if p.exists() and p.stat().st_size > 300000:
            p.unlink()
        with open(p, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + str(msg) + '\n')
    except OSError:
        pass


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(3) + '.tmp')
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text('utf-8'))
    except (OSError, ValueError):
        return default


# ---------- захист Windows (DPAPI) ----------
def dpapi(data, protect):
    if not WIN:
        return data
    class Blob(ctypes.Structure):
        _fields_ = [('n', ctypes.c_ulong), ('p', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError('DPAPI')
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.p, ctypes.c_void_p))


# ---------- налаштування і збережені значення ----------
def documents():
    if WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as k:
                return Path(os.path.expandvars(winreg.QueryValueEx(k, 'Personal')[0]))
        except OSError:
            pass
    return Path.home() / 'Documents'


CONF = read_json(DATA / 'settings.json', {})


def conf_save():
    with LOCK:
        write_atomic(DATA / 'settings.json', json.dumps(CONF, ensure_ascii=False, indent=1).encode('utf-8'))


def root():
    return Path(CONF.get('dir') or documents() / 'Стелі')


KV_OK = ('st-cache', 'st-dirty', 'st-cfg', 'st-snooze')


def secret_load():
    try:
        return json.loads(dpapi((DATA / 'key.bin').read_bytes(), False))
    except (OSError, ValueError):
        return {}


def secret_save(s):
    if s.get('key'):
        write_atomic(DATA / 'key.bin', dpapi(json.dumps(s).encode(), True))
    elif (DATA / 'key.bin').exists():
        (DATA / 'key.bin').unlink()


def pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac('sha256', str(pin).encode(), bytes.fromhex(salt), 300000).hex()


def kv_all():
    out = {}
    for k in KV_OK:
        p = DATA / 'store' / k
        if p.exists():
            out[k] = p.read_text('utf-8')
    s = secret_load()
    if s.get('key') and not s.get('pin'):
        out['st-key'] = s['key']
    return out


def kv_set(k, v):
    with LOCK:
        if k == 'st-key':
            s = secret_load() if v else {}
            if v:
                s['key'] = v
                s.pop('bad', None)
            return secret_save(s)
        if k not in KV_OK:
            raise ValueError('kv')
        p = DATA / 'store' / k
        if v is None:
            if p.exists():
                p.unlink()
        else:
            write_atomic(p, str(v).encode('utf-8'))


# ---------- файли в папці користувача ----------
BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


def free_name(folder, name):
    """Вільна назва в папці: Креслення.pdf, Креслення (2).pdf..."""
    p, i = Path(folder) / (name or 'Файл'), 2
    while p.exists():
        p, i = Path(folder) / ('%s (%d)%s' % (Path(name).stem, i, Path(name).suffix)), i + 1
    return str(p)


def show_file(d):
    if WIN and d and Path(d).exists():
        subprocess.Popen('explorer /select,"%s"' % d)


def inside(rel):
    parts = [x for x in str(rel).replace('\\', '/').split('/') if x]
    if any(x in ('.', '..') or BAD.search(x) for x in parts):
        raise ValueError('Недопустима назва файлу')
    r = root().resolve()
    p = r.joinpath(*parts)
    if p != r and r not in p.resolve().parents:
        raise ValueError('Файл поза папкою')
    return p


def file_error(e):
    if isinstance(e, PermissionError):
        return 'Файл відкритий в іншій програмі або немає доступу. Закрий його і повтори.'
    if isinstance(e, OSError) and getattr(e, 'errno', 0) == 28:
        return 'На диску немає місця'
    return str(e) or e.__class__.__name__


# ---------- діалоги ----------
def form():
    """Вікно WinForms. У pywebview 4.x (Windows 8.1) поля native ще немає."""
    w = STATE['win']
    if not WIN or w is None:
        return None
    n = getattr(w, 'native', None)
    if n is not None:
        return n
    try:
        from webview.platforms.winforms import BrowserView
        return BrowserView.instances.get(w.uid)
    except Exception as e:
        log(e)
        return None


def on_ui(fn):
    """Виконати у потоці вікна: системні діалоги Windows працюють лише там."""
    f = form()
    if f is None:
        return fn()
    from System import Func, Type
    box = {}

    def go():
        try:
            box['v'] = fn()
        except Exception as e:
            box['e'] = e
    f.Invoke(Func[Type](go))
    if 'e' in box:
        raise box['e']
    return box.get('v')


def dialog(kind, name=''):
    return on_ui(lambda: dialog_show(kind, name))


def dialog_show(kind, name):
    w = STATE['win']
    if w is not None:
        import webview
        fd = getattr(webview, 'FileDialog', None)
        if kind == 'folder':
            t = fd.FOLDER if fd else webview.FOLDER_DIALOG
            r = w.create_file_dialog(t, directory=str(root()) if root().exists() else '')
        else:
            t = fd.SAVE if fd else webview.SAVE_DIALOG
            ext = Path(name).suffix.lstrip('.') or 'bin'
            d = CONF.get('save_dir') or str(documents())
            r = w.create_file_dialog(t, directory=d if os.path.isdir(d) else '', save_filename=name, file_types=('Файл (*.%s)' % ext, 'Усі файли (*.*)'))
        if not r:
            return None
        return r if isinstance(r, str) else r[0]
    try:
        import tkinter
    except ImportError:
        return dialog_ps(kind, name)
    from tkinter import filedialog
    t = tkinter.Tk()
    t.withdraw()
    t.attributes('-topmost', True)
    try:
        if kind == 'folder':
            return filedialog.askdirectory(parent=t) or None
        return filedialog.asksaveasfilename(parent=t, initialfile=name, defaultextension=Path(name).suffix) or None
    finally:
        t.destroy()


def dialog_ps(kind, name):
    """Системне вікно вибору без tkinter: для збірки з вкладеним Python."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms;[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
          "$f=New-Object Windows.Forms.Form -Property @{TopMost=$true;ShowInTaskbar=$false;Opacity=0};$f.Show();$f.Activate();"
          "if($env:ST_KIND -eq 'folder'){$d=New-Object Windows.Forms.FolderBrowserDialog;$d.SelectedPath=$env:ST_DIR}"
          "else{$d=New-Object Windows.Forms.SaveFileDialog;$d.FileName=$env:ST_NAME;$d.InitialDirectory=$env:ST_DIR;"
          "$x=[IO.Path]::GetExtension($env:ST_NAME);$d.Filter='*'+$x+'|*'+$x+'|*.*|*.*'}"
          "if($d.ShowDialog($f) -eq 'OK'){if($env:ST_KIND -eq 'folder'){$d.SelectedPath}else{$d.FileName}};$f.Close()")
    d = str(root()) if kind == 'folder' else (CONF.get('save_dir') or str(documents()))
    env = {**os.environ, 'ST_KIND': kind, 'ST_NAME': name, 'ST_DIR': d if os.path.isdir(d) else ''}
    r = subprocess.run(['powershell', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-Command', ps], env=env, capture_output=True, creationflags=NOWIN)
    if r.returncode:
        log('dialog: ' + r.stderr.decode('utf-8', 'replace'))
        raise RuntimeError('Не вдалося відкрити вікно вибору')
    return r.stdout.decode('utf-8', 'replace').strip().lstrip('\ufeff') or None


# ---------- друк ----------
def powershell(args, timeout=90):
    return subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass'] + args, capture_output=True, timeout=timeout, creationflags=NOWIN)


def printers():
    if not WIN:
        return ['Тестовий принтер']
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Printer | Sort-Object -Property Default -Descending | ForEach-Object { $_.Name }"
    r = powershell(['-Command', cmd], 30)
    return [x.strip() for x in r.stdout.decode('utf-8', 'replace').lstrip('\ufeff').splitlines() if x.strip()]


def print_pages(pages, printer, copies):
    d = Path(tempfile.mkdtemp(prefix='steli-print-'))
    try:
        for i, b in enumerate(pages):
            (d / ('%03d.png' % i)).write_bytes(base64.b64decode(b.split(',')[-1]))
        (d / 'job.json').write_text(json.dumps({'printer': printer, 'copies': max(1, min(50, int(copies)))}), 'utf-8')
        if not WIN:
            return
        r = powershell(['-File', str(APP / 'print.ps1'), str(d)], 180)
        if r.returncode:
            log('print: ' + r.stderr.decode('utf-8', 'replace'))
            raise RuntimeError('Принтер «%s» не прийняв друк' % printer)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------- оновлення ----------
def http_get(url, timeout=20):
    q = urllib.request.Request(url, headers={'User-Agent': 'Steli-PC', 'Cache-Control': 'no-cache'})
    try:
        with urllib.request.urlopen(q, timeout=timeout) as r:
            return r.read()
    except urllib.error.URLError as e:
        # на старих Windows у системі бракує нових кореневих сертифікатів: беремо набір, що йде з pip
        if not isinstance(e.reason, ssl.SSLCertVerificationError):
            raise
        try:
            import certifi
        except ImportError:
            from pip._vendor import certifi
        with urllib.request.urlopen(q, timeout=timeout, context=ssl.create_default_context(cafile=certifi.where())) as r:
            return r.read()


def version():
    m = re.search(rb"const VER='([^']+)'", (APP / 'index.html').read_bytes())
    return m.group(1).decode() if m else ''


def sha(b):
    return hashlib.sha256(b).hexdigest()


def upd_check():
    j = json.loads(http_get(SITE + 'pc/version.json?t=%d' % time.time(), 10))
    return j


def upd_run():
    j = upd_check()
    new = {}
    for rel, f in j['files'].items():
        dst = (BASE / rel).resolve()
        if BASE not in dst.parents or not re.fullmatch(r'[\w./-]+', rel) or '..' in rel:
            raise ValueError('Недопустимий файл оновлення')
        if dst.exists() and sha(dst.read_bytes()) == f['sha']:
            continue
        b = http_get(SITE + f['url'] + '?v=' + f['sha'][:12], 60)
        if sha(b) != f['sha']:
            raise RuntimeError('Оновлення ще викладається на сайт. Спробуй за кілька хвилин')
        if rel.endswith('.pyw'):
            compile(b, rel, 'exec')
        new[dst] = b
    if not new:
        return {'ver': j['ver'], 'count': 0, 'restart': False}
    was = version()
    bak = DATA / 'previous'
    shutil.rmtree(bak, ignore_errors=True)
    done = []
    try:
        for dst, b in new.items():
            old = bak / dst.relative_to(BASE)
            old.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                shutil.copy2(dst, old)
            done.append((dst, old))
            write_atomic(dst, b)
    except OSError:
        for dst, old in done:
            if old.exists():
                shutil.copy2(old, dst)
        raise
    write_atomic(bak / 'ver.json', json.dumps({'ver': was, 'files': [p.relative_to(BASE).as_posix() for p in new]}).encode())
    # поки сторінка не відповість, що запустилась, нова версія вважається неперевіреною
    write_atomic(DATA / 'updated.json', json.dumps({'ver': j['ver'], 'tries': 0}).encode())
    CONF.pop('skip', None)
    conf_save()
    return {'ver': j['ver'], 'count': len(new), 'restart': any(p.suffix == '.pyw' for p in new)}


def prev_ver():
    return read_json(DATA / 'previous' / 'ver.json', {}).get('ver', '')


def upd_back():
    """Повернути файли, що були до останнього оновлення."""
    bak = DATA / 'previous'
    j = read_json(bak / 'ver.json', None)
    if not j:
        raise RuntimeError('Попередньої версії немає')
    skip = version()
    for rel in j['files']:
        dst = (BASE / rel).resolve()
        if BASE in dst.parents and (bak / rel).exists():
            write_atomic(dst, (bak / rel).read_bytes())
    CONF['skip'] = skip
    conf_save()
    shutil.rmtree(bak, ignore_errors=True)
    (DATA / 'updated.json').unlink(missing_ok=True)
    log('Повернуто версію %s замість %s' % (j['ver'], skip))


def upd_guard():
    """Двічі не запустилась після оновлення: повертаємо попередню версію."""
    j = read_json(DATA / 'updated.json', None)
    if not j:
        return False
    if j.get('tries', 0) >= 2 and prev_ver():
        upd_back()
        return True
    j['tries'] = j.get('tries', 0) + 1
    write_atomic(DATA / 'updated.json', json.dumps(j).encode())
    return False


# ---------- сервер для вікна ----------
TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.png': 'image/png', '.ico': 'image/x-icon', '.webmanifest': 'application/manifest+json'}
STATIC = re.compile(r'(lib/)?[\w.-]+\.(js|png|ico|webmanifest)')


def page():
    h = (APP / 'index.html').read_text('utf-8')
    s = secret_load()
    env = {'br': bool(STATE.get('browser')), 'key': KEY, 'kv': kv_all(), 'pin': bool(s.get('key') and s.get('pin')), 'dir': str(root()), 'full': bool(STATE.get('full')), 'printer': CONF.get('printer', ''), 'copies': CONF.get('copies', 1), 'prev': prev_ver()}
    js = json.dumps(env, ensure_ascii=False).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    return h.replace('<title>', '<script>window.STELI=' + js + '</script><title>', 1).encode('utf-8')


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def host_ok(self):
        return self.headers.get('Host') == '127.0.0.1:%d' % STATE['port']

    def send(self, code, body=b'', ctype='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.host_ok():
            return self.send(403)
        p = urllib.parse.urlsplit(self.path).path.lstrip('/')
        try:
            if p in ('', 'index.html'):
                return self.send(200, page(), TYPES['.html'])
            if p == 'cfg.json':
                try:
                    b = http_get(SITE + 'cfg.json?t=%d' % time.time(), 8)
                    json.loads(b)
                    write_atomic(DATA / 'cfg.json', b)
                except (OSError, ValueError):
                    if not (DATA / 'cfg.json').exists():
                        return self.send(502)
                    b = (DATA / 'cfg.json').read_bytes()
                return self.send(200, b)
            if STATIC.fullmatch(p) and (APP / p).is_file():
                return self.send(200, (APP / p).read_bytes(), TYPES[Path(p).suffix])
            return self.send(404)
        except (ConnectionError, BrokenPipeError):
            pass
        except Exception as e:
            log(traceback.format_exc())
            self.send(500, {'error': str(e)})

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not self.host_ok() or n > 300 * 1024 * 1024:
            self.close_connection = True
            return self.send(403)
        body = self.rfile.read(n)
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path == '/api/second':
                # другий запуск програми: ключ лежить у профілі користувача
                j = json.loads(body)
                if not hmac.compare_digest(str(j.get('key', '')), KEY):
                    return self.send(403)
                if j.get('open'):
                    open_file(j['open'])
                focus()
                return self.send(200, {'ok': 1})
            if not hmac.compare_digest(self.headers.get('X-Steli', ''), KEY):
                return self.send(403)
            raw = u.path in ('/api/write', '/api/save')
            j = {} if raw or not body else json.loads(body)
            r = getattr(Api, u.path[5:].replace('-', '_'))(q, body) if raw else getattr(Api, u.path[5:].replace('-', '_'))(j)
            self.send(200, {'ok': 1, **(r or {})})
        except (ConnectionError, BrokenPipeError):
            pass
        except AttributeError:
            log(traceback.format_exc())
            self.send(404, {'error': 'Невідома команда'})
        except Exception as e:
            log(traceback.format_exc())
            self.send(500, {'error': 'Немає зв\'язку' if isinstance(e, urllib.error.URLError) else file_error(e)})


class Api:
    @staticmethod
    def kv(j):
        kv_set(j['k'], j.get('v'))

    @staticmethod
    def dirty(j):
        STATE['dirty'] = bool(j.get('v'))

    # папка
    @staticmethod
    def exists(j):
        return {'v': inside(j['p']).exists()}

    @staticmethod
    def list(j):
        p = inside(j['p'])
        return {'v': sorted(x.name for x in p.iterdir()) if p.is_dir() else []}

    @staticmethod
    def remove(j):
        # видаляються лише старі щоденні копії
        p = inside(j['p'])
        if p.parent.name != 'Копії' or not re.fullmatch(r'Steli-kopiya-[\d-]+\.steli', p.name):
            raise ValueError('Цей файл не можна видалити')
        p.unlink()

    @staticmethod
    def write(q, body):
        write_atomic(inside(q['p']), body)

    @staticmethod
    def dir_pick(j):
        d = dialog('folder')
        if d:
            CONF['dir'] = d
            conf_save()
        return {'dir': str(root()), 'v': bool(d)}

    @staticmethod
    def dir_open(j):
        p = inside(j.get('p', ''))
        while not p.exists() and p != root() and p != p.parent:
            p = p.parent
        p.mkdir(parents=True, exist_ok=True)
        if WIN:
            os.startfile(p)

    # файли
    @staticmethod
    def save(q, body):
        name = BAD.sub('', q['n']).replace('/', '').replace('\\', '')
        d = free_name(root() / 'Збережене', name) if STATE.get('browser') else dialog('save', name)
        if not d:
            return {'v': False}
        if not Path(d).suffix:
            d += Path(name).suffix
        write_atomic(d, body)
        STATE['saved'] = d
        if STATE.get('browser'):
            # запасне вікно браузера: без діалогу, одразу показуємо файл у папці
            show_file(d)
        else:
            CONF['save_dir'] = str(Path(d).parent)
            conf_save()
        return {'v': True, 'name': Path(d).name}

    @staticmethod
    def show_saved(j):
        show_file(STATE.get('saved'))

    @staticmethod
    def opened(j):
        v, STATE['open'] = STATE['open'], None
        return {'v': v}

    # друк
    @staticmethod
    def printers(j):
        return {'v': printers()}

    @staticmethod
    def printer(j):
        CONF['printer'] = str(j.get('name', ''))
        CONF['copies'] = max(1, min(50, int(j.get('copies', 1))))
        conf_save()

    @staticmethod
    def print(j):
        print_pages(j['pages'], CONF['printer'], CONF.get('copies', 1))

    # вікно
    @staticmethod
    def win(j):
        w, a = STATE['win'], j.get('a')
        if w is None:
            raise RuntimeError('Ця кнопка працює лише у вікні програми')
        if a == 'min':
            w.minimize()
        elif a == 'close':
            threading.Thread(target=w.destroy, daemon=True).start()
        elif a == 'full':
            STATE['full'] = CONF['full'] = not STATE.get('full')
            conf_save()
            w.toggle_fullscreen()
            if not STATE['full']:
                if hasattr(w, 'maximize'):
                    w.maximize()
                elif handle():
                    ctypes.windll.user32.ShowWindow(ctypes.c_void_p(handle()), 3)
                look(w)
        return {'full': bool(STATE.get('full'))}

    @staticmethod
    def ping(j):
        STATE['seen'] = time.time()
        STATE['bye'] = bool(j.get('bye'))
        return {}

    # PIN
    @staticmethod
    def pin_set(j):
        s = secret_load()
        if not s.get('key'):
            raise RuntimeError('Спершу увійди з паролем')
        if s.get('pin') and not hmac.compare_digest(pin_hash(j.get('old', ''), s['salt']), s['pin']):
            raise RuntimeError('Старий PIN невірний')
        pin = str(j.get('pin') or '')
        for k in ('pin', 'salt', 'bad'):
            s.pop(k, None)
        if pin:
            if not re.fullmatch(r'\d{4,8}', pin):
                raise RuntimeError('PIN: від 4 до 8 цифр')
            s['salt'] = secrets.token_hex(16)
            s['pin'] = pin_hash(pin, s['salt'])
        secret_save(s)

    @staticmethod
    def pin_check(j):
        with LOCK:
            s = secret_load()
            if not s.get('key') or not s.get('pin'):
                return {'v': None, 'left': 0}
            if hmac.compare_digest(pin_hash(j.get('pin', ''), s['salt']), s['pin']):
                if s.pop('bad', None):
                    secret_save(s)
                return {'v': s['key']}
            s['bad'] = s.get('bad', 0) + 1
            left = 5 - s['bad']
            secret_save({} if left <= 0 else s)
            return {'v': None, 'left': max(0, left)}

    # оновлення
    @staticmethod
    def upd_check(j):
        v = upd_check()
        old = any(not (BASE / r).exists() or sha((BASE / r).read_bytes()) != f['sha'] for r, f in v['files'].items())
        return {'v': v['ver'], 'new': old and v['ver'] >= version() and (bool(j.get('say')) or v['ver'] != CONF.get('skip'))}

    @staticmethod
    def upd_run(j):
        return {'v': upd_run()}

    @staticmethod
    def upd_ok(j):
        (DATA / 'updated.json').unlink(missing_ok=True)

    @staticmethod
    def upd_back(j):
        upd_back()
        threading.Thread(target=restart, daemon=True).start()

    @staticmethod
    def restart(j):
        threading.Thread(target=restart, daemon=True).start()


def open_file(path):
    try:
        p = Path(path)
        if p.suffix.lower() in ('.stelo', '.steli') and p.stat().st_size < 50 * 1024 * 1024:
            STATE['open'] = {'name': p.name, 'text': p.read_text('utf-8')}
    except (OSError, ValueError) as e:
        log(e)


def restart():
    time.sleep(.4)
    STATE['closing'] = True
    (DATA / 'run.json').unlink(missing_ok=True)
    subprocess.Popen([sys.executable, str(BASE / 'steli.pyw'), '--wait'], cwd=str(BASE), creationflags=NOWIN)
    if STATE['win'] is not None:
        STATE['win'].destroy()
    time.sleep(1)
    os._exit(0)


def handle():
    try:
        return int(form().Handle.ToInt64())
    except Exception:
        return 0


def focus():
    if not WIN:
        return
    h = ctypes.c_void_p(handle())
    if h:
        u = ctypes.windll.user32
        if u.IsIconic(h):
            u.ShowWindow(h, 9)
        u.SetForegroundWindow(h)


# ---------- вікно ----------
def look(w):
    """Темна рамка та значок на панелі завдань."""
    if not WIN:
        return
    try:
        u = ctypes.windll.user32
        u.LoadImageW.restype = ctypes.c_void_p
        u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        h = handle()
        if not h:
            return
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(h), 20, ctypes.byref(on), 4)
        for kind, size in ((0, 16), (1, 48)):
            ic = u.LoadImageW(None, str(APP / 'steli.ico'), 1, size, size, 0x10)
            if ic:
                u.SendMessageW(h, 0x80, kind, ic)
    except Exception as e:
        log(e)


def on_closing():
    w = STATE['win']
    if STATE['closing'] or not STATE['dirty']:
        return True

    def later():
        # дочекатися, поки зміни підуть у GitHub; без мережі вони лишаються на диску
        STATE['closing'] = True
        try:
            w.run_js('window.pcFlush&&pcFlush()') if hasattr(w, 'run_js') else w.evaluate_js('window.pcFlush&&pcFlush()')
        except Exception as e:
            log(e)
        t = time.time()
        while STATE['dirty'] and time.time() - t < 8:
            time.sleep(.15)
        w.destroy()
    threading.Thread(target=later, daemon=True).start()
    return False


def edge():
    for v in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        for s in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
            p = Path(os.environ.get(v, '')) / s
            if p.exists():
                return p
    return None


def message(text):
    if WIN:
        ctypes.windll.user32.MessageBoxW(None, text, 'Стелі', 0x30)
    else:
        print(text)


def second_run(path):
    j = read_json(DATA / 'run.json', None)
    if not j:
        return False
    try:
        if WIN:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        q = urllib.request.Request('http://127.0.0.1:%d/api/second' % j['port'], json.dumps({'key': j['key'], 'open': path}).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(q, timeout=2) as r:
            return r.status == 200
    except (OSError, ValueError, KeyError):
        return False


def serve():
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = not WIN
    for p in PORTS + [0]:
        try:
            s = Server(('127.0.0.1', p), Handler)
            break
        except OSError:
            continue
    STATE['port'] = s.server_address[1]
    write_atomic(DATA / 'run.json', json.dumps({'port': STATE['port'], 'key': KEY}).encode())
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return 'http://127.0.0.1:%d/' % STATE['port']


def need():
    """Чого бракує на старій Windows: [(назва, посилання)]."""
    import winreg

    def reg(root, key, name):
        try:
            with winreg.OpenKey(root, key) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None
    L = []
    if int(reg(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full', 'Release') or 0) < 461808:
        L.append(('.NET Framework 4.8', 'https://dotnet.microsoft.com/download/dotnet-framework/net48'))
    c = r'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    if not any(reg(h, k + c, 'pv') for h, k in ((winreg.HKEY_LOCAL_MACHINE, 'SOFTWARE\\WOW6432Node\\'), (winreg.HKEY_LOCAL_MACHINE, 'SOFTWARE\\'), (winreg.HKEY_CURRENT_USER, 'Software\\'))):
        L.append(('Microsoft Edge WebView2 Runtime', 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'))
    return L


def install():
    """Ярлики та відкриття файлів .stelo подвійним кліком."""
    exe = Path(sys.executable)
    if exe.with_name('pythonw.exe').exists():
        exe = exe.with_name('pythonw.exe')
    me = BASE / 'steli.pyw'
    ps = ("$s=New-Object -ComObject WScript.Shell;foreach($d in [Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs')){"
          "$l=$s.CreateShortcut((Join-Path $d ($env:ST_NAME+'.lnk')));$l.TargetPath=$env:ST_EXE;$l.Arguments='\"'+$env:ST_ME+'\"';"
          "$l.WorkingDirectory=$env:ST_DIR;$l.IconLocation=$env:ST_ICO;$l.Save()}")
    env = {**os.environ, 'ST_NAME': 'Стелі', 'ST_EXE': str(exe), 'ST_ME': str(me), 'ST_DIR': str(BASE), 'ST_ICO': str(APP / 'steli.ico')}
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps], env=env, capture_output=True, creationflags=NOWIN)
    if r.returncode or r.stderr:
        log('install: ' + r.stderr.decode('utf-8', 'replace'))
    import winreg
    c = r'Software\Classes'
    for key, val in ((c + r'\.stelo', 'Steli.Object'), (c + r'\Steli.Object', 'Креслення «Стелі»'), (c + r'\Steli.Object\DefaultIcon', str(APP / 'steli.ico')),
                     (c + r'\Steli.Object\shell\open\command', '"%s" "%s" "%%1"' % (exe, me))):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, '', 0, winreg.REG_SZ, val)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    if sys.getwindowsversion().major < 10:
        L = need()
        if L and not edge():
            import webbrowser
            message('На цьому комп\'ютері ще бракує:\n\n' + '\n'.join('• ' + n for n, _ in L) + '\n\nЗараз відкриються сторінки завантаження. Встанови, перезавантаж ПК і запусти install.cmd ще раз.')
            for _, u in L:
                webbrowser.open(u)
            return 3


def main():
    args = sys.argv[1:]
    if '--install' in args:
        return sys.exit(install() or 0)
    if '--wait' in args:
        time.sleep(1.5)
    path = next((a for a in args if not a.startswith('--')), None)
    path = os.path.abspath(path) if path else None
    if second_run(path):
        return
    if upd_guard():
        subprocess.Popen([sys.executable, str(BASE / 'steli.pyw')] + args, cwd=str(BASE), creationflags=NOWIN)
        return
    if path:
        open_file(path)
    url = serve()
    STATE['browser'] = '--browser' in args
    if '--server' in args:
        print(url, flush=True)
        while True:
            time.sleep(3600)
    if WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Steli.PC')
        except Exception as e:
            log(e)
    try:
        if WIN and sys.getwindowsversion().major < 10:
            L = need()
            if L:
                raise RuntimeError('Без ' + ', '.join(n for n, _ in L) + ' відкриваю у вікні браузера')
        import webview
        STATE['full'] = bool(CONF.get('full', True))
        w = webview.create_window('Стелі', url, width=1400, height=880, min_size=(900, 620), fullscreen=STATE['full'], maximized=not STATE['full'], background_color='#0c0d0f', text_select=True)
        STATE['win'] = w
        w.events.closing += on_closing
        w.events.shown += lambda *a: look(w)
        kw = {'gui': 'edgechromium'} if WIN else {}
        webview.start(private_mode=False, storage_path=str(DATA / 'webview'), **kw)
    except Exception:
        # запасний шлях: те саме вікно через Edge
        log(traceback.format_exc())
        STATE['win'] = None
        STATE['full'] = False
        STATE['browser'] = True
        e = edge()
        if not e:
            return message('Не вдалося відкрити вікно. Постав Google Chrome або Microsoft Edge і запусти ще раз.\nПодробиці: %s' % (DATA / 'log.txt'))
        STATE['seen'] = time.time()
        subprocess.run([str(e), '--app=' + url, '--no-first-run', '--start-maximized', '--user-data-dir=' + str(DATA / 'edge')])
        # Chrome міг віддати вікно вже запущеному процесу й одразу завершитися: чекаємо, поки сторінка подає сигнали
        while time.time() - STATE['seen'] < (8 if STATE.get('bye') else 150):
            time.sleep(1)
    (DATA / 'run.json').unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        message('Помилка запуску. Подробиці: %s' % (DATA / 'log.txt'))
