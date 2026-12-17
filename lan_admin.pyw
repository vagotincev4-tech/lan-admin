# Source Generated with Decompyle++
# File: lan_admin.pyc (Python 3.11)

'''
LAN Admin — программа администрирования локальной сети.

Однофайловое приложение для компьютера-сервера и компьютеров-клиентов.
Роль выбирается при запуске: окно выбора, либо аргументы командной строки.

Запуск в Windows: двойной щелчок по файлу LAN-Admin.exe (или lan_admin.pyw —
нужен установленный Python 3.8+ с сайта python.org, при установке отметьте
«Add python.exe to PATH»). В Linux/macOS: python3 lan_admin.py.

Режимы запуска (командная строка, необязательно):
    python lan_admin.py                 — стартовое окно (выбор роли «Сервер»/«Клиент»)
    python lan_admin.py --server        — консоль администратора (сервер)
    python lan_admin.py --client        — агент на клиентском компьютере
    python lan_admin.py --client --host 192.168.1.10 --port 51337 --password admin
    python lan_admin.py --server --headless   — сервер без графического окна (для тестов)
    python lan_admin.py --client --headless   — агент без графического окна (для тестов)
    python lan_admin.py --set-admin-password НОВЫЙ_ПАРОЛЬ [--login admin]
                                        — создать администратора (если такого логина
                                          ещё нет) или сменить ему пароль, затем выйти

Администраторы и вход:
    Вход в консоль и в мобильную панель выполняется по логину и паролю
    администратора. При первом запуске автоматически создаётся учётная запись
    admin / admin — смените пароль командой --set-admin-password или в консоли
    (страница «Настройки» → «Пароль администратора...»).

Мобильная панель для телефона (iPhone / Android):
    Вместе с сервером работает веб-панель на порту «порт сервера + 1»
    (например http://192.168.1.10:51338/). Откройте адрес в Safari на iPhone,
    войдите под учётной записью администратора — увидите список компьютеров и
    кнопки управления. В Safari нажмите «Поделиться» → «На экран „Домой“» —
    панель станет отдельным приложением. Работает в локальной сети, интернет
    не нужен. Ключ --no-api выключает панель, --api-port задаёт её порт.

Протокол обмена: JSON-сообщения поверх TCP (по одному сообщению на строку).
Хранилище сервера: SQLite (lan_admin_server.db рядом с программой).
'''
import argparse
import base64
import ctypes
import getpass
import hashlib
import io
import json
import os
import platform
import queue
import shutil
import socket
import sqlite3
import string
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
APP_NAME = 'LAN Admin'
APP_VERSION = '1.1'
DEFAULT_CLIENT_HOST = '127.0.0.1'
DEFAULT_PORT = 51337
DEFAULT_PASSWORD = 'admin'
DEFAULT_INTERVAL = 15
HEARTBEAT_INTERVAL = 5
RECV_TIMEOUT = 3
EXEC_TIMEOUT = 60
LOGIN_WINDOW_TITLE = 'LAN Admin — вход в консоль администратора'
if getattr(sys, 'frozen', False):
    for _s in (sys.stdout, sys.stderr):
        if _s is not None and hasattr(_s, 'reconfigure'):
            
            try:
                _s.reconfigure(encoding = 'utf-8', errors = 'replace')
            except Exception:
                pass

    PROGRAM_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    PROGRAM_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(PROGRAM_DIR, 'lan_admin.json')
DB_FILE = os.path.join(PROGRAM_DIR, 'lan_admin_server.db')
SCREENSHOT_DIR = os.path.join(PROGRAM_DIR, 'screenshots')
IS_WINDOWS = platform.system() == 'Windows'
DEFAULT_CONFIG = {
    'host': DEFAULT_CLIENT_HOST,
    'port': DEFAULT_PORT,
    'password': DEFAULT_PASSWORD,
    'interval': DEFAULT_INTERVAL }

def now_str():
    '''Текущие дата и время в едином формате.'''
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _html_escape(text):
    '''Экранирование HTML-спецсимволов (для сводного отчёта по парку).'''
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def sha256_hex(text):
    '''SHA-256 хеш строки (для паролей администратора).'''
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def load_config():
    '''Загрузка файла настроек (создаётся при первом запуске).'''
    cfg = dict(DEFAULT_CONFIG)
    
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, 'r', encoding = 'utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                for key in DEFAULT_CONFIG:
                    if key in data:
                        cfg[key] = data[key]
    except Exception:
        pass

    return cfg


def save_config(cfg):
    '''Сохранение файла настроек рядом с программой.'''
    data = { }
    for key in DEFAULT_CONFIG:
        data[key] = cfg.get(key, DEFAULT_CONFIG[key])
    
    try:
        with open(CONFIG_FILE, 'w', encoding = 'utf-8') as f:
            json.dump(data, f, ensure_ascii = False, indent = 2)
    except Exception:
        return None



def send_json(sock, obj, send_lock = None):
    '''Отправка одного JSON-сообщения (завершается символом новой строки).'''
    data = (json.dumps(obj, ensure_ascii = False) + '\n').encode('utf-8')
    if send_lock is not None:
        with send_lock:
            sock.sendall(data)
    else:
        sock.sendall(data)


class LineReader:
    '''Чтение JSON-сообщений построчно из сокета с внутренним буфером.'''
    
    def __init__(self, sock):
        self.sock = sock
        self.buf = b''

    
    def read_json(self, timeout = None):
        '''Возвращает следующее сообщение. Блокируется не дольше timeout секунд
        (по истечении возбуждает socket.timeout). При разрыве соединения —
        ConnectionError.'''
        if timeout is not None:
            self.sock.settimeout(timeout)
        while True:
            if b'\n' in self.buf:
                (line, self.buf) = self.buf.split(b'\n', 1)
                line = line.strip()
                if not line:
                    continue
                return json.loads(line.decode('utf-8'))
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError('Соединение закрыто удалённой стороной')
            self.buf += chunk



def _memory_windows():
    
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ('dwLength', ctypes.c_ulong),
            ('dwMemoryLoad', ctypes.c_ulong),
            ('ullTotalPhys', ctypes.c_ulonglong),
            ('ullAvailPhys', ctypes.c_ulonglong),
            ('ullTotalPageFile', ctypes.c_ulonglong),
            ('ullAvailPageFile', ctypes.c_ulonglong),
            ('ullTotalVirtual', ctypes.c_ulonglong),
            ('ullAvailVirtual', ctypes.c_ulonglong),
            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    
    try:
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return (int(stat.ullTotalPhys // 1048576), int(stat.ullAvailPhys // 1048576))
    except Exception:
        pass

    return (None, None)


def get_memory():
    '''Объём ОЗУ (всего, свободно) в мегабайтах.'''
    
    try:
        import psutil
        vm = psutil.virtual_memory()
        return (int(vm.total // 1048576), int(vm.available // 1048576))
    except Exception:
        pass

    if IS_WINDOWS:
        return _memory_windows()
    
    try:
        total = free = None
        with open('/proc/meminfo', 'r', encoding = 'utf-8') as f:
            for line in f:
                parts = line.split()
                if parts[0] == 'MemTotal:':
                    total = int(parts[1]) // 1024
                    continue
                if parts[0] == 'MemAvailable:':
                    free = int(parts[1]) // 1024
        return (total, free)
    except Exception:
        return (None, None)



def get_disks():
    '''Список дисков (точка монтирования, объём, свободно).'''
    disks = []
    mounts = []
    if IS_WINDOWS:
        for letter in string.ascii_uppercase:
            path = letter + ':\\'
            if os.path.exists(path):
                mounts.append(path)
    else:
        mounts.append('/')
        
        try:
            with open('/proc/mounts', 'r', encoding = 'utf-8', errors = 'replace') as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 3:
                        continue
                    fstype = parts[2]
                    mnt = parts[1]
                    known = ('ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'vfat', 'ntfs', 'ntfs-3g', 'f2fs')
                    if fstype in known and mnt not in mounts and not mnt.startswith('/snap'):
                        mounts.append(mnt)
        except Exception:
            pass

    for m in mounts[:8]:
        
        try:
            usage = shutil.disk_usage(m)
            disks.append({
                'mount': m,
                'total_gb': round(usage.total / 1073741824, 1),
                'free_gb': round(usage.free / 1073741824, 1) })
        except Exception:
            pass

    return disks


def get_network():
    '''Список сетевых интерфейсов с IPv4-адресами.'''
    result = []
    
    try:
        import psutil
        for name, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address:
                    result.append({
                        'name': name,
                        'ip': addr.address })
                    break
    except Exception:
        pass
    

    if not result:
        
        try:
            result.append({
                'name': 'основной',
                'ip': socket.gethostbyname(socket.gethostname()) })
        except Exception:
            result.append({
                'name': 'основной',
                'ip': 'н/д' })
        

    return result


def get_uptime_hours():
    '''Время работы компьютера в часах.'''
    
    try:
        if IS_WINDOWS:
            fn = ctypes.windll.kernel32.GetTickCount64
            fn.restype = ctypes.c_ulonglong
            return round(fn() / 3600000, 1)
        with open('/proc/uptime', 'r', encoding = 'utf-8') as f:
            seconds = float(f.read().split()[0])
    except Exception:
        return None

    return round(seconds / 3600, 1)


def collect_sysinfo():
    '''Полные сведения об устройстве для ответа на опрос сервера.'''
    info = { }
    info['hostname'] = socket.gethostname()
    
    try:
        info['username'] = getpass.getuser()
    except Exception:
        info['username'] = os.environ.get('USERNAME') or os.environ.get('USER') or 'неизвестно'
    

    info['os_name'] = platform.system()
    info['os_release'] = platform.release()
    info['os_version'] = platform.version()
    info['machine'] = platform.machine()
    info['cpu_model'] = platform.processor() or 'н/д'
    info['cpu_count'] = os.cpu_count() or 0
    (total, free) = get_memory()
    info['ram_total_mb'] = total
    info['ram_free_mb'] = free
    info['uptime_h'] = get_uptime_hours()
    info['python'] = platform.python_version()
    info['disks'] = get_disks()
    info['network'] = get_network()
    return info


def run_shell(command, timeout = EXEC_TIMEOUT):
    '''Запуск команды оболочки с перехватом вывода (с учётом кодировок Windows).'''
    raw = subprocess.run(command, shell = True, capture_output = True, timeout = timeout)
    
    def decode(data):
        for enc in ('utf-8', 'cp866', 'cp1251'):
            
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                pass

        return data.decode('utf-8', errors = 'replace')

    return {
        'code': raw.returncode,
        'stdout': decode(raw.stdout)[:20000],
        'stderr': decode(raw.stderr)[:20000] }


def list_processes():
    '''Список запущенных процессов [{pid, name, cpu, mem_mb}].'''
    
    try:
        import psutil
    except ImportError:
        psutil = None
    

    procs = []
    if psutil is not None:
        for proc in psutil.process_iter([
            'pid',
            'name',
            'cpu_percent',
            'memory_info']):
            
            try:
                mem = proc.info['memory_info']
                procs.append({
                    'pid': proc.info['pid'],
                    'name': proc.info['name'] or '?',
                    'cpu': round(proc.info['cpu_percent'] or 0.0, 1),
                    'mem_mb': round(mem.rss / 1048576 if mem else 0.0, 1) })
            except Exception:
                pass

        procs.sort(key = (lambda p: -(p['cpu'] or 0)))
        return procs[:300]
    if IS_WINDOWS:
        out = run_shell('tasklist /fo CSV /nh', timeout = 30)
        for line in out['stdout'].splitlines():
            parts = [p.strip('"') for p in line.split(',')]
            if len(parts) >= 5 and parts[1].isdigit():
                
                try:
                    mem_mb = round(float(parts[4].replace(',', '').replace(' K', '').strip()) / 1024, 1)
                except ValueError:
                    mem_mb = 0.0
                

                procs.append({
                    'pid': int(parts[1]),
                    'name': parts[0],
                    'cpu': 0.0,
                    'mem_mb': mem_mb })
    else:
        out = run_shell('ps -eo pid,pcpu,pmem,comm --sort=-pcpu', timeout = 30)
        for line in out['stdout'].splitlines()[1:]:
            parts = line.split(None, 3)
            if len(parts) == 4 and parts[0].isdigit():
                procs.append({
                    'pid': int(parts[0]),
                    'name': parts[3],
                    'cpu': float(parts[1].replace(',', '.')),
                    'mem_mb': float(parts[2].replace(',', '.')) })
    return procs[:300]


def kill_process(pid):
    '''Принудительное завершение процесса по PID.'''
    if IS_WINDOWS:
        cmd = [
            'taskkill',
            '/F',
            '/PID',
            str(pid)]
    else:
        cmd = [
            'kill',
            '-9',
            str(pid)]
    raw = subprocess.run(cmd, capture_output = True, text = True, timeout = 30)
    if raw.returncode != 0:
        raise RuntimeError((raw.stderr or 'не удалось завершить процесс').strip())


def lock_workstation():
    '''Блокировка рабочего стола клиента.'''
    if IS_WINDOWS:
        raw = subprocess.run([
            'rundll32.exe',
            'user32.dll,LockWorkStation'], timeout = 15)
        if raw.returncode != 0:
            raise RuntimeError('Windows отклонил запрос блокировки')
        return {
            'locked': True }
    for cmd in ([
        'loginctl',
        'lock-session'], [
        'xdg-screensaver',
        'lock']):
        
        try:
            raw = subprocess.run(cmd, capture_output = True, timeout = 15)
            if raw.returncode == 0:
                return {
                    'locked': True }
        except Exception:
            pass

    raise RuntimeError('Не удалось заблокировать экран (не найдена служба блокировки)')


def power_action(action):
    '''Выключение или перезагрузка клиентского компьютера.'''
    if IS_WINDOWS:
        if action == 'shutdown':
            cmd = [
                'shutdown',
                '/s',
                '/t',
                '10']
        else:
            cmd = [
                'shutdown',
                '/r',
                '/t',
                '10']
        raw = subprocess.run(cmd, capture_output = True, text = True, timeout = 15)
        if raw.returncode != 0:
            raise RuntimeError((raw.stderr or 'команда не выполнена').strip())
        return {
            'note': 'выполнение через 10 секунд (отмена: shutdown /a)' }
    if action == 'shutdown':
        cmd = [
            'shutdown',
            '-h',
            'now']
    else:
        cmd = [
            'shutdown',
            '-r',
            'now']
    raw = subprocess.run(cmd, capture_output = True, text = True, timeout = 15)
    if raw.returncode != 0:
        raise RuntimeError((raw.stderr or 'нужны права администратора на клиенте').strip())
    return {
        'note': 'команда выполнена' }


def take_screenshot():
    '''Снимок экрана клиента (требуется Pillow: pip install pillow).'''
    
    try:
        from PIL import ImageGrab
    except ImportError:
        raise RuntimeError('Модуль Pillow не установлен. Установите его командой: pip install pillow')

    image = ImageGrab.grab()
    buffer = io.BytesIO()
    image.save(buffer, format = 'PNG')
    data = buffer.getvalue()
    return {
        'format': 'png',
        'width': image.size[0],
        'height': image.size[1],
        'size_bytes': len(data),
        'b64': base64.b64encode(data).decode('ascii') }


def save_screenshot(data, client_label):
    '''Сохранение снимка экрана на сервере. Возвращает путь к файлу.'''
    os.makedirs(SCREENSHOT_DIR, exist_ok = True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe = ''.join((ch for ch in client_label if ch.isalnum() or ch in '-_')) or 'client'
    path = os.path.join(SCREENSHOT_DIR, '{}_{}.png'.format(safe, stamp))
    with open(path, 'wb') as f:
        f.write(base64.b64decode(data['b64']))
    return path

COMMANDS_DOC = [
    ('sysinfo', 'Опрос устройства', 'Сервер собирает сведения об ОС, процессоре, ОЗУ, дисках и сети клиента.'),
    ('processes', 'Список процессов', 'Получение списка запущенных процессов (PID, имя, загрузка ЦП и ОЗУ).'),
    ('kill', 'Завершить процесс', 'Принудительное завершение процесса по PID.'),
    ('exec', 'Выполнить команду', 'Запуск команды оболочки на клиенте с возвратом вывода.'),
    ('message', 'Сообщение', 'Показ окна с сообщением на экране клиентского компьютера.'),
    ('screenshot', 'Скриншот', 'Снимок экрана клиента, сохраняется на сервере (нужен Pillow).'),
    ('lock', 'Блокировка', 'Блокировка рабочего стола клиента.'),
    ('reboot', 'Перезагрузка', 'Перезагрузка клиентского компьютера.'),
    ('shutdown', 'Выключение', 'Выключение клиентского компьютера (Windows: задержка 10 с, отмена — shutdown /a).')]
SCHEMA = "\nCREATE TABLE IF NOT EXISTS admins (\n    id            INTEGER PRIMARY KEY AUTOINCREMENT,\n    login         TEXT UNIQUE NOT NULL,\n    password_hash TEXT NOT NULL,\n    display_name  TEXT,\n    created_at    TEXT NOT NULL\n);\nCREATE TABLE IF NOT EXISTS clients (\n    id           INTEGER PRIMARY KEY AUTOINCREMENT,\n    hostname     TEXT NOT NULL,\n    username     TEXT,\n    ip           TEXT,\n    os_name      TEXT,\n    os_release   TEXT,\n    machine      TEXT,\n    cpu_model    TEXT,\n    cpu_count    INTEGER,\n    ram_total_mb INTEGER,\n    status       TEXT NOT NULL DEFAULT 'offline',\n    first_seen   TEXT NOT NULL,\n    last_seen    TEXT NOT NULL\n);\nCREATE UNIQUE INDEX IF NOT EXISTS ux_clients_host_user ON clients(hostname, username);\nCREATE TABLE IF NOT EXISTS snapshots (\n    id           INTEGER PRIMARY KEY AUTOINCREMENT,\n    client_id    INTEGER NOT NULL REFERENCES clients(id),\n    captured_at  TEXT NOT NULL,\n    payload_json TEXT NOT NULL\n);\nCREATE TABLE IF NOT EXISTS commands (\n    id           INTEGER PRIMARY KEY AUTOINCREMENT,\n    client_id    INTEGER NOT NULL REFERENCES clients(id),\n    admin_login  TEXT,\n    action       TEXT NOT NULL,\n    params_json  TEXT,\n    created_at   TEXT NOT NULL,\n    completed_at TEXT,\n    status       TEXT NOT NULL,\n    ok           INTEGER,\n    result_text  TEXT\n);\nCREATE TABLE IF NOT EXISTS events (\n    id      INTEGER PRIMARY KEY AUTOINCREMENT,\n    ts      TEXT NOT NULL,\n    level   TEXT NOT NULL,\n    source  TEXT,\n    message TEXT NOT NULL\n);\n"

class Database:
    '''Хранилище данных консоли: администраторы, клиенты, снимки состояния,
    журнал команд и событий. Потокобезопасно (единый замок на операции).'''
    
    def __init__(self, path = DB_FILE):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread = False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            with self.conn:
                self.conn.executescript(SCHEMA)
                if self.conn.execute('SELECT COUNT(*) FROM admins').fetchone()[0] == 0:
                    self.conn.execute('INSERT INTO admins(login, password_hash, display_name, created_at) VALUES(?, ?, ?, ?)', ('admin', sha256_hex(DEFAULT_PASSWORD), 'Администратор', now_str()))

    
    def verify_admin(self, login, password):
        with self.lock:
            row = self.conn.execute('SELECT password_hash FROM admins WHERE login = ?', (login,)).fetchone()
        return bool(row) and row['password_hash'] == sha256_hex(password)

    
    def set_admin_password(self, login, new_password):
        with self.lock:
            with self.conn:
                cur = self.conn.execute('UPDATE admins SET password_hash = ? WHERE login = ?', (sha256_hex(new_password), login))
        return cur.rowcount > 0

    def admin_exists(self, login):
        with self.lock:
            row = self.conn.execute('SELECT id FROM admins WHERE login = ?', (login,)).fetchone()
        return bool(row)

    def upsert_admin(self, login, password, display_name = None):
        '''Создаёт администратора (если такого логина нет) или обновляет его пароль.'''
        with self.lock:
            with self.conn:
                row = self.conn.execute('SELECT id FROM admins WHERE login = ?', (login,)).fetchone()
                if row:
                    self.conn.execute('UPDATE admins SET password_hash = ? WHERE login = ?', (sha256_hex(password), login))
                    created = False
                else:
                    self.conn.execute('INSERT INTO admins(login, password_hash, display_name, created_at) VALUES(?, ?, ?, ?)',
                                      (login, sha256_hex(password), display_name or 'Администратор', now_str()))
                    created = True
        return created

    
    def upsert_client(self, info, ip):
        '''Регистрация или обновление клиента. Возвращает идентификатор.'''
        hostname = info.get('hostname') or 'неизвестный-ПК'
        username = info.get('username') or '?'
        ts = now_str()
        with self.lock:
            with self.conn:
                self.conn.execute("INSERT INTO clients(hostname, username, ip, os_name, os_release, machine, cpu_model, cpu_count, ram_total_mb, status, first_seen, last_seen) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', ?, ?) ON CONFLICT(hostname, username) DO UPDATE SET  ip = excluded.ip, os_name = excluded.os_name,  os_release = excluded.os_release, machine = excluded.machine,  cpu_model = excluded.cpu_model, cpu_count = excluded.cpu_count,  ram_total_mb = excluded.ram_total_mb, status = 'online',  last_seen = excluded.last_seen", (hostname, username, ip, info.get('os_name'), info.get('os_release'), info.get('machine'), info.get('cpu_model'), info.get('cpu_count'), info.get('ram_total_mb'), ts, ts))
                row = self.conn.execute('SELECT id FROM clients WHERE hostname = ? AND username = ?', (hostname, username)).fetchone()
        return row['id']

    
    def touch_client(self, client_id):
        with self.lock:
            with self.conn:
                self.conn.execute("UPDATE clients SET status = 'online', last_seen = ? WHERE id = ?", (now_str(), client_id))

    
    def set_client_status(self, client_id, status):
        with self.lock:
            with self.conn:
                self.conn.execute('UPDATE clients SET status = ? WHERE id = ?', (status, client_id))

    
    def update_client_info(self, info):
        hostname = info.get('hostname') or ''
        username = info.get('username') or '?'
        with self.lock:
            with self.conn:
                self.conn.execute('UPDATE clients SET os_release = ?, machine = ?, cpu_model = ?, cpu_count = ?, ram_total_mb = ?, last_seen = ? WHERE hostname = ? AND username = ?', (info.get('os_release'), info.get('machine'), info.get('cpu_model'), info.get('cpu_count'), info.get('ram_total_mb'), now_str(), hostname, username))

    
    def list_clients(self):
        with self.lock:
            rows = self.conn.execute('SELECT * FROM clients ORDER BY status DESC, hostname ASC').fetchall()
        return [ dict(r) for r in rows ]

    
    def get_client(self, client_id):
        with self.lock:
            row = self.conn.execute('SELECT * FROM clients WHERE id = ?', (client_id,)).fetchone()
        return dict(row) if row else None

    
    def insert_snapshot(self, client_id, info):
        with self.lock:
            with self.conn:
                self.conn.execute('INSERT INTO snapshots(client_id, captured_at, payload_json) VALUES(?, ?, ?)', (client_id, now_str(), json.dumps(info, ensure_ascii = False)))

    
    def latest_snapshot(self, client_id):
        with self.lock:
            row = self.conn.execute('SELECT captured_at, payload_json FROM snapshots WHERE client_id = ? ORDER BY id DESC LIMIT 1', (client_id,)).fetchone()
        if not row:
            return None
        
        try:
            return {
                'captured_at': row['captured_at'],
                'info': json.loads(row['payload_json']) }
        except Exception:
            return None


    
    def insert_command(self, client_id, admin_login, action, args):
        with self.lock:
            with self.conn:
                cur = self.conn.execute("INSERT INTO commands(client_id, admin_login, action, params_json, created_at, status) VALUES(?, ?, ?, ?, ?, 'отправлена')", (client_id, admin_login, action, json.dumps(args or { }, ensure_ascii = False), now_str()))
        return cur.lastrowid

    
    def finish_command(self, db_id, ok, status, result_text):
        with self.lock:
            with self.conn:
                self.conn.execute('UPDATE commands SET completed_at = ?, status = ?, ok = ?, result_text = ? WHERE id = ?', (now_str(), status, 1 if ok else 0, result_text, db_id))

    
    def list_commands(self, limit = 300):
        with self.lock:
            rows = self.conn.execute('SELECT c.id, c.created_at, c.action, c.admin_login, c.status, c.ok, c.result_text, cl.hostname FROM commands c LEFT JOIN clients cl ON cl.id = c.client_id ORDER BY c.id DESC LIMIT ?', (limit,)).fetchall()
        return [ dict(r) for r in rows ]

    
    def insert_event(self, level, source, message):
        with self.lock:
            with self.conn:
                self.conn.execute('INSERT INTO events(ts, level, source, message) VALUES(?, ?, ?, ?)', (now_str(), level, source, message))

    
    def list_events(self, limit = 300):
        with self.lock:
            rows = self.conn.execute('SELECT ts, level, source, message FROM events ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
        return [ dict(r) for r in rows ]



def format_snapshot(info):
    '''Форматирование снимка состояния в читаемый текст.'''
    if not isinstance(info, dict):
        return str(info)
    titles = [
        ('hostname', 'Имя компьютера'),
        ('username', 'Пользователь'),
        ('os_name', 'Операционная система'),
        ('os_release', 'Версия ОС'),
        ('machine', 'Архитектура'),
        ('cpu_model', 'Процессор'),
        ('cpu_count', 'Ядер ЦП'),
        ('ram_total_mb', 'ОЗУ всего, МБ'),
        ('ram_free_mb', 'ОЗУ свободно, МБ'),
        ('uptime_h', 'Время работы, ч'),
        ('python', 'Python агента')]
    lines = []
    for key, title in titles:
        value = info.get(key)
        if value is not None:
            lines.append('{}: {}'.format(title, value))
    disks = info.get('disks') or []
    if disks:
        lines.append('Диски:')
        for d in disks:
            lines.append('   {}: всего {} ГБ, свободно {} ГБ'.format(d.get('mount'), d.get('total_gb'), d.get('free_gb')))
    network = info.get('network') or []
    if network:
        lines.append('Сетевые интерфейсы:')
        for n in network:
            lines.append('   {}: {}'.format(n.get('name'), n.get('ip')))
    return '\n'.join(lines)


class ClientSession:
    '''Один подключённый компьютер-клиент.'''
    
    def __init__(self, server, sock, addr):
        self.server = server
        self.sock = sock
        self.addr = addr
        self.reader = LineReader(sock)
        self.send_lock = threading.Lock()
        self.client_id = None
        self.info = { }
        self.alive = True

    
    def label(self):
        return self.info.get('hostname') or '{}:{}'.format(*self.addr)

    
    def send(self, obj):
        send_json(self.sock, obj, send_lock = self.send_lock)

    
    def close(self):
        self.alive = False
        
        try:
            self.sock.close()
        except Exception:
            return None


    
    def handshake(self):
        '''Регистрация клиента: проверка пароля агента, запись в БД.'''
        obj = self.reader.read_json(timeout = 10)
        if obj.get('type') != 'register':
            self.send({
                'type': 'denied',
                'reason': 'ожидается сообщение register' })
            return False
        if obj.get('secret') != self.server.agent_password:
            self.send({
                'type': 'denied',
                'reason': 'неверный пароль агента' })
            self.server.log_event('WARN', 'сервер', 'Отклонено подключение с {}: неверный пароль агента'.format(self.addr[0]))
            return False
        self.info = obj.get('info') or { }
        self.client_id = self.server.db.upsert_client(self.info, ip = self.addr[0])
        self.send({
            'type': 'welcome',
            'poll_interval': self.server.poll_interval,
            'server_version': APP_VERSION })
        return True

    
    def read_loop(self):
        '''Цикл приёма сообщений от клиента (выполняется в отдельном потоке).'''
        while self.alive:
            try:
                obj = self.reader.read_json(timeout = RECV_TIMEOUT)
            except socket.timeout:
                continue
            except Exception:
                break
            msg_type = obj.get('type')
            if msg_type == 'heartbeat':
                self.server.touch_client(self)
            elif msg_type == 'result':
                self.server.handle_result(self, obj)
        self.close()
        self.server.on_session_closed(self)





class AdminServer:
    '''Сетевое ядро сервера: приём клиентов, опрос устройств, выдача команд.'''
    
    def __init__(self, host, port, db, agent_password, poll_interval, event_cb = None):
        self.host = host
        self.port = port
        self.db = db
        self.agent_password = agent_password
        self.poll_interval = max(5, int(poll_interval))
        self.event_cb = event_cb or (lambda kind, payload = None: None)
        self.sessions = { }
        self.sessions_lock = threading.Lock()
        self.pending = { }
        self.pending_lock = threading.Lock()
        self.cmd_seq = 0
        self.cmd_seq_lock = threading.Lock()
        self.listen_sock = None
        self.stop_event = threading.Event()

    
    def start(self):
        self.listen_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listen_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listen_sock.bind((self.host, self.port))
        self.listen_sock.listen(16)
        threading.Thread(target = self._accept_loop, daemon = True, name = 'accept-loop').start()
        threading.Thread(target = self._poll_loop, daemon = True, name = 'poll-loop').start()
        self.log_event('INFO', 'сервер', 'Сервер запущен на {}:{}'.format(self.host, self.port))

    
    def stop(self):
        if self.stop_event.is_set():
            return None
        self.stop_event.set()
        with self.sessions_lock:
            sessions = list(self.sessions.values())
        for session in sessions:
            session.close()
        if self.listen_sock:
            
            try:
                self.listen_sock.close()
            except Exception:
                pass
            

        self.log_event('INFO', 'сервер', 'Сервер остановлен')

    
    def _accept_loop(self):
        while not self.stop_event.is_set():
            
            try:
                (sock, addr) = self.listen_sock.accept()
            except OSError:
                return None

            
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass
            

            session = ClientSession(self, sock, addr)
            threading.Thread(target = self._serve_client, args = (session,), daemon = True).start()

    
    def _serve_client(self, session):
        
        try:
            if not session.handshake():
                session.close()
                return None
            with self.sessions_lock:
                self.sessions[session.client_id] = session
            self.log_event('INFO', 'сервер', 'Клиент «{}» подключён ({}: {})'.format(session.label(), session.info.get('os_name', '?'), session.addr[0]))
            self.event_cb('clients_changed')
            session.read_loop()
        except Exception as exc:
            session.close()
            self.on_session_closed(session, str(exc))
            return None


    
    def _poll_loop(self):
        '''Периодический опрос устройств всех подключённых клиентов.'''
        while not self.stop_event.wait(self.poll_interval):
            
            try:
                self.poll_all(admin_login = 'автоопрос')
            except Exception:
                pass
            


    
    def online_sessions(self):
        with self.sessions_lock:
            return list(self.sessions.values())

    
    def poll_all(self, admin_login = 'автоопрос'):
        for session in self.online_sessions():
            self.send_command(session, 'sysinfo', None, admin_login)

    
    def send_to_all(self, action, args = None, admin_login = 'консоль'):
        '''Отправка команды всем подключённым клиентам (например, сообщение всем).'''
        for session in self.online_sessions():
            
            try:
                self.send_command(session, action, args, admin_login)
            except RuntimeError:
                pass


    
    def send_command(self, session, action, args = None, admin_login = 'консоль'):
        '''Отправка команды клиенту с регистрацией в журнале команд.'''
        if not (session.alive) or session.client_id is None:
            raise RuntimeError('клиент не подключён')
        with self.cmd_seq_lock:
            self.cmd_seq += 1
            cmd_id = self.cmd_seq
        db_id = self.db.insert_command(session.client_id, admin_login, action, args)
        with self.pending_lock:
            self.pending[cmd_id] = {
                'db_id': db_id,
                'action': action,
                'client_id': session.client_id,
                'admin_login': admin_login,
                'sent_at': now_str() }
        session.send({
            'type': 'cmd',
            'id': cmd_id,
            'action': action,
            'args': args or { } })
        return cmd_id

    
    def handle_result(self, session, obj):
        cmd_id = obj.get('id')
        ok = bool(obj.get('ok'))
        data = obj.get('data')
        error = obj.get('error')
        with self.pending_lock:
            rec = self.pending.pop(cmd_id, None)
        if not rec:
            return None
        action = rec['action']
        client = self.db.get_client(rec['client_id'])
        client_label = client['hostname'] if client else session.label()
        extra_note = ''
        if action == 'sysinfo' and ok:
            self.db.insert_snapshot(rec['client_id'], data or { })
            self.db.update_client_info(data or { })
        if action == 'screenshot' and ok and isinstance(data, dict) and data.get('b64'):
            
            try:
                path = save_screenshot(data, client_label)
                extra_note = 'Скриншот сохранён: {} ({:.0f} КБ)'.format(path, data.get('size_bytes', 0) / 1024)
            except Exception as exc:
                ok = False
                error = 'Не удалось сохранить скриншот: {}'.format(exc)
            

        if ok:
            if action == 'sysinfo':
                result_text = format_snapshot(data)
            elif action == 'exec' and isinstance(data, dict):
                result_text = 'код возврата: {}\n--- stdout ---\n{}--- stderr ---\n{}'.format(data.get('code'), data.get('stdout') or '', data.get('stderr') or '')
            else:
                result_text = json.dumps(data, ensure_ascii = False)[:4000]
        else:
            result_text = error or 'неизвестная ошибка'
        if extra_note:
            result_text = extra_note + '\n' + result_text
        status = 'выполнена' if ok else 'ошибка'
        self.db.finish_command(rec['db_id'], ok, status, result_text)
        self.db.insert_event('INFO' if ok else 'ERROR', 'команда', '«{}»: {} ({}): {}'.format(client_label, action, rec['admin_login'], status))
        self.event_cb('result', {
            'client': client_label,
            'action': action,
            'ok': ok,
            'text': result_text,
            'admin_login': rec['admin_login'],
            'client_id': rec['client_id'],
            'data': data })
        if action == 'sysinfo':
            self.event_cb('clients_changed')
            return None

    
    def touch_client(self, session):
        if session.client_id is not None:
            self.db.touch_client(session.client_id)
            return None

    
    def on_session_closed(self, session, reason = ''):
        removed = False
        if session.client_id is not None:
            with self.sessions_lock:
                if self.sessions.get(session.client_id) is session:
                    del self.sessions[session.client_id]
                    removed = True
            if removed:
                self.db.set_client_status(session.client_id, 'offline')
                self.log_event('WARN', 'сервер', 'Клиент «{}» отключён {}'.format(session.label(), '(' + reason + ')' if reason else ''.strip()))
                self.event_cb('clients_changed')
                return None

    
    def log_event(self, level, source, message):
        self.db.insert_event(level, source, message)
        self.event_cb('log', {
            'level': level,
            'source': source,
            'message': message,
            'ts': now_str() })


from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
API_ALLOWED_ACTIONS = ('sysinfo', 'processes', 'exec', 'message', 'screenshot', 'kill', 'lock', 'reboot', 'shutdown')
API_CONFIRM_ACTIONS = ('lock', 'reboot', 'shutdown')

WEB_PANEL_HTML = r'''<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="LAN Admin">
<meta name="theme-color" content="#17181C">
<link rel="apple-touch-icon" href="/icon.png">
<link rel="icon" type="image/png" href="/icon.png">
<title>LAN Admin 1.1 — панель администратора</title>
<style>
:root{
  --bg:#17181C; --card:#22242A; --card2:#2A2C33; --line:#33363E;
  --text:#F5F6F7; --muted:#9AA0A9; --accent:#3B82F6; --accent-d:#2563EB;
  --green:#16A34A; --red:#DC2626; --amber:#D97706; --safe-t:env(safe-area-inset-top,0px);
  --safe-b:env(safe-area-inset-bottom,0px);
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{font-family:-apple-system,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--text);
  margin:0;padding:calc(10px + var(--safe-t)) 14px calc(16px + var(--safe-b));font-size:15px}
.wrap{max-width:720px;margin:0 auto}
.hidden{display:none!important}
.head{display:flex;align-items:center;gap:10px;padding:6px 0 14px}
.logo{width:38px;height:38px;border-radius:10px;background:var(--accent);display:flex;align-items:center;justify-content:center;
  font-weight:800;color:#fff;font-size:18px;flex:none}
.ttl{flex:1;min-width:0}
.ttl b{font-size:17px;display:block}
.ttl span{color:var(--muted);font-size:12px;display:block;margin-top:2px}
.btn{border:0;border-radius:10px;background:var(--card2);color:var(--text);padding:10px 14px;font-size:14px;
  font-weight:600;cursor:pointer}
.btn:active{filter:brightness(1.25)}
.btn.acc{background:var(--accent);color:#fff}
.btn.red{background:var(--red);color:#fff}
.btn.wide{width:100%;padding:13px}
.card{background:var(--card);border-radius:14px;padding:14px;margin:0 0 12px}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px}
.sc{background:var(--card);border-radius:14px;padding:12px 14px;text-align:center}
.sc b{font-size:24px;display:block}
.sc span{color:var(--muted);font-size:11.5px;display:block;margin-top:3px}
h2{font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin:16px 2px 8px}
.cl{display:flex;gap:12px;align-items:flex-start}
.dot{width:12px;height:12px;border-radius:50%;background:var(--muted);margin-top:6px;flex:none}
.dot.on{background:var(--green);box-shadow:0 0 0 3px rgba(22,163,74,.18)}
.dot.off{background:#4B4E57}
.cl .inf{flex:1;min-width:0}
.cl .nm{font-weight:700;font-size:15.5px}
.cl .sub{color:var(--muted);font-size:12.5px;margin-top:3px;line-height:1.45}
.cl .st{font-size:12px;font-weight:700;margin-top:4px;display:inline-block}
.cl .st.on{color:var(--green)}.cl .st.off{color:var(--muted)}
.chev{color:var(--muted);font-size:13px;align-self:center;transition:transform .2s}
.open .chev{transform:rotate(90deg)}
.acts{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:12px}
.acts .btn{padding:10px 4px;font-size:12.5px;border-radius:9px;background:var(--card2)}
.acts .btn.danger{background:#7F1D1D;color:#FEE2E2}
.cmd{border-top:1px solid var(--line);padding:10px 2px 2px}
.cmd:first-child{border-top:0}
.cmd .row1{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:13px}
.cmd .tm{color:var(--muted);font-size:11.5px}
.chip{font-size:11px;font-weight:700;border-radius:99px;padding:2.5px 9px}
.chip.ok{background:rgba(22,163,74,.15);color:#4ADE80}
.chip.err{background:rgba(220,38,38,.15);color:#F87171}
.chip.wait{background:rgba(217,119,6,.15);color:#FBBF24}
.cmd details{margin-top:6px}
.cmd summary{color:var(--accent);font-size:12.5px;cursor:pointer;list-style:none}
.cmd summary::-webkit-details-marker{display:none}
.cmd pre{white-space:pre-wrap;word-break:break-word;background:var(--card2);border-radius:10px;padding:10px;
  font:12px/1.5 ui-monospace,Menlo,monospace;color:#D7DAE0;max-height:260px;overflow:auto;margin:8px 0 2px}
.ev{display:flex;gap:8px;padding:7px 2px;border-top:1px solid var(--line);font-size:12.5px}
.ev:first-child{border-top:0}
.ev .tm{color:var(--muted);flex:none;font-size:11.5px;margin-top:1px}
.ev .lv{font-weight:700;flex:none}
.ev .lv.WARN{color:var(--amber)}.ev .lv.ERROR{color:#F87171}.ev .lv.INFO{color:var(--muted)}
.ev .ms{flex:1;color:#C9CDD4}
.mut{color:var(--muted);font-size:12.5px}
/* вход */
.login{max-width:340px;margin:12vh auto 0}
.login .card{padding:22px}
.login h1{font-size:19px;margin:0 0 4px}
.login p{color:var(--muted);font-size:13px;margin:0 0 16px}
.fld{margin-bottom:12px}
.fld label{display:block;color:var(--muted);font-size:12px;margin-bottom:6px}
.fld input{width:100%;background:var(--card2);border:1px solid var(--line);border-radius:10px;color:var(--text);
  padding:12px 13px;font-size:16px;outline:none}
.fld input:focus{border-color:var(--accent)}
.err{color:#F87171;font-size:13px;min-height:18px;margin:2px 0 10px}
.hint{color:var(--muted);font-size:12px;text-align:center;margin-top:12px;line-height:1.5}
#toasts{position:fixed;left:50%;transform:translateX(-50%);bottom:calc(18px + var(--safe-b));z-index:9;
  display:flex;flex-direction:column;gap:8px;width:min(92vw,420px)}
.toast{background:#312E81;color:#E0E7FF;border-radius:12px;padding:11px 14px;font-size:13.5px;
  box-shadow:0 6px 24px rgba(0,0,0,.4)}
.toast.err{background:#7F1D1D;color:#FEE2E2}
.spin{display:inline-block;width:13px;height:13px;border:2px solid var(--line);border-top-color:var(--accent);
  border-radius:50%;animation:sp 1s linear infinite;vertical-align:-2px}
@keyframes sp{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<div id="loginView" class="login hidden">
  <div class="head" style="justify-content:center;padding-bottom:16px">
    <div class="logo">A</div>
  </div>
  <div class="card">
    <h1>LAN Admin</h1>
    <p>Вход в панель администратора</p>
    <div class="fld"><label>Логин</label><input id="lgLogin" autocapitalize="none" autocomplete="username" value="admin"></div>
    <div class="fld"><label>Пароль</label><input id="lgPass" type="password" autocomplete="current-password"></div>
    <div class="err" id="lgErr"></div>
    <button class="btn acc wide" id="lgBtn">Войти</button>
    <div class="hint">Учётная запись задаётся на сервере.<br>По умолчанию: логин admin, пароль admin.</div>
  </div>
</div>

<div id="panelView" class="wrap hidden">
  <div class="head">
    <div class="logo">A</div>
    <div class="ttl"><b>LAN Admin 1.1</b><span id="meLine">панель администратора</span></div>
    <button class="btn" id="refreshBtn">Обновить</button>
    <button class="btn" id="logoutBtn">Выйти</button>
  </div>

  <div class="cards">
    <div class="sc"><b id="stOnline">—</b><span>в сети</span></div>
    <div class="sc"><b id="stTotal">—</b><span>всего в базе</span></div>
    <div class="sc"><b id="stInterval">—</b><span>опрос, сек</span></div>
  </div>

  <div style="display:flex;gap:10px;margin-bottom:6px">
    <button class="btn acc" style="flex:1" id="pollAllBtn">Опросить всех</button>
  </div>

  <h2>Компьютеры-клиенты</h2>
  <div id="clientList"></div>

  <h2>Команды и результаты</h2>
  <div class="card" id="cmdList"><div class="mut">Пока пусто — выполните команду или дождитесь автоопроса.</div></div>

  <h2>События</h2>
  <div class="card" id="evList"><div class="mut">Журнал событий пуст.</div></div>
</div>

<div id="toasts"></div>

<script>
var TOKEN = localStorage.getItem('la_token') || '';
var ME = null;
var TIMER = null;
var currentClients = [];

function $(id){ return document.getElementById(id); }

function toast(msg, isErr){
  var t = document.createElement('div');
  t.className = 'toast' + (isErr ? ' err' : '');
  t.textContent = msg;
  $('toasts').appendChild(t);
  setTimeout(function(){ t.remove(); }, 4200);
}

function showLogin(){
  clearInterval(TIMER); TIMER = null;
  TOKEN = ''; localStorage.removeItem('la_token');
  $('panelView').classList.add('hidden');
  $('loginView').classList.remove('hidden');
}

function showPanel(){
  $('loginView').classList.add('hidden');
  $('panelView').classList.remove('hidden');
  if (!TIMER) TIMER = setInterval(function(){ if (!document.hidden) refresh(); }, 5000);
}

function api(path, opts){
  opts = opts || {};
  opts.headers = Object.assign({'X-Auth-Token': TOKEN, 'Content-Type': 'application/json'}, opts.headers || {});
  return fetch(path, opts).then(function(res){
    if (res.status === 403) { showLogin(); throw new Error('Требуется вход'); }
    return res.json();
  });
}

function doLogin(){
  var login = $('lgLogin').value.trim();
  var pass = $('lgPass').value;
  if (!login || !pass) { $('lgErr').textContent = 'Введите логин и пароль.'; return; }
  $('lgBtn').disabled = true; $('lgErr').textContent = '';
  fetch('/api/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({login: login, password: pass})
  }).then(function(r){ return r.json(); }).then(function(j){
    $('lgBtn').disabled = false;
    if (!j.ok) { $('lgErr').textContent = j.error || 'Ошибка входа'; return; }
    TOKEN = j.token; localStorage.setItem('la_token', TOKEN);
    ME = j.login;
    $('meLine').textContent = 'администратор: ' + ME;
    showPanel(); refresh();
  }).catch(function(e){ $('lgBtn').disabled = false; $('lgErr').textContent = 'Сервер недоступен: ' + e; });
}

function logout(){
  api('/api/logout', {method: 'POST'}).catch(function(){});
  showLogin();
}

function esc(s){
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function refresh(){
  var p1 = api('/api/status').then(renderStatus).catch(function(){});
  var p2 = api('/api/commands').then(renderCommands).catch(function(){});
}

function renderStatus(j){
  if (!j || !j.ok) return;
  $('stOnline').textContent = j.summary.online;
  $('stTotal').textContent = j.summary.total;
  $('stInterval').textContent = j.summary.interval;
  var host = $('clientList');
  var html = '';
  var list = j.clients || [];
  currentClients = list;
  if (!list.length) html = '<div class="card mut">Пока нет ни одного клиента. Подключите компьютеры-агенты или включите демо-клиентов в консоли.</div>';
  for (var i = 0; i < list.length; i++){
    var c = list[i];
    var on = c.status === 'online';
    html += '<div class="card cl-wrap" id="cli' + i + '">' +
      '<div class="cl" onclick="toggleCli(' + i + ')">' +
      '<div class="dot ' + (on ? 'on' : 'off') + '"></div>' +
      '<div class="inf"><div class="nm">' + esc(c.hostname) + '</div>' +
      '<div class="sub">' + esc(c.username || '?') + ' &middot; ' + esc(c.ip || 'н/д') +
      '<br>' + esc(c.os || '') + '</div>' +
      '<span class="st ' + (on ? 'on' : 'off') + '">' + (on ? 'в сети' : 'не в сети') +
      ' &middot; контакт: ' + esc(c.last_seen || '') + '</span></div>' +
      '<div class="chev">&#9656;</div></div>' +
      '<div class="acts hidden" id="acts' + i + '">' +
      '<button class="btn" onclick="act(' + i + ',\'sysinfo\')">Опросить</button>' +
      '<button class="btn" onclick="act(' + i + ',\'processes\')">Процессы</button>' +
      '<button class="btn" onclick="actExec(' + i + ')">Команда</button>' +
      '<button class="btn" onclick="actMsg(' + i + ')">Сообщение</button>' +
      '<button class="btn" onclick="act(' + i + ',\'screenshot\')">Скриншот</button>' +
      '<button class="btn danger" onclick="actDanger(' + i + ',\'lock\',\'Заблокировать экран?\')">Блокировка</button>' +
      '<button class="btn danger" onclick="actDanger(' + i + ',\'reboot\',\'Перезагрузить компьютер?\')">Перезагрузка</button>' +
      '<button class="btn danger" onclick="actDanger(' + i + ',\'shutdown\',\'Выключить компьютер?\')">Выключение</button>' +
      '</div></div>';
  }
  host.innerHTML = html;
  var evs = j.events || [];
  var eh = '';
  for (var k = 0; k < evs.length; k++){
    var e = evs[k];
    eh += '<div class="ev"><span class="tm">' + esc((e.ts || '').split(' ')[1] || e.ts) + '</span>' +
      '<span class="lv ' + esc(e.level) + '">' + esc(e.level) + '</span>' +
      '<span class="ms">' + esc(e.message) + '</span></div>';
  }
  $('evList').innerHTML = eh || '<div class="mut">Журнал событий пуст.</div>';
}

function toggleCli(i){
  $('acts' + i).classList.toggle('hidden');
  $('cli' + i).classList.toggle('open');
}

function findHost(i){
  return (currentClients[i] || {}).hostname;
}

function act(i, action){
  var host = findHost(i);
  if (!host) return;
  sendCmd(host, action, {});
}

function actExec(i){
  var host = findHost(i);
  if (!host) return;
  var cmd = prompt('Команда для «' + host + '» (например: hostname):');
  if (!cmd || !cmd.trim()) return;
  sendCmd(host, 'exec', {command: cmd.trim()});
}

function actMsg(i){
  var host = findHost(i);
  if (!host) return;
  var text = prompt('Текст сообщения на экран «' + host + '»:');
  if (!text || !text.trim()) return;
  sendCmd(host, 'message', {title: 'Сообщение от администратора', text: text.trim()});
}

function actDanger(i, action, question){
  var host = findHost(i);
  if (!host) return;
  if (!confirm(question + '\nКомпьютер: ' + host)) return;
  sendCmd(host, action, {confirm: true});
}

function sendCmd(host, action, args){
  toast('Отправка «' + action + '» на ' + host + '...');
  return api('/api/command', {method: 'POST', body: JSON.stringify({hostname: host, action: action, args: args})})
    .then(function(j){
      if (j.ok) toast('Команда «' + action + '» отправлена — результат появится в журнале через несколько секунд');
      else toast(j.error || 'Ошибка отправки', true);
      setTimeout(refresh, 1200);
    })
    .catch(function(e){ toast('Ошибка: ' + e, true); });
}

function renderCommands(j){
  if (!j || !j.ok) return;
  var rows = j.commands || [];
  if (!rows.length) return;
  var html = '';
  for (var i = 0; i < rows.length; i++){
    var r = rows[i];
    var cls = r.status === 'выполнена' ? 'ok' : (r.status === 'ошибка' ? 'err' : 'wait');
    var res = r.result || '';
    html += '<div class="cmd"><div class="row1"><span class="tm">' + esc(r.time || '') + '</span>' +
      '<b>' + esc(r.hostname || '?') + '</b><span>' + esc(r.action) + '</span>' +
      '<span class="chip ' + cls + '">' + esc(r.status) + '</span>' +
      '<span class="tm">' + esc(r.admin || '') + '</span></div>' +
      (res ? '<details><summary>результат</summary><pre>' + esc(res) + '</pre></details>' : '') +
      '</div>';
  }
  $('cmdList').innerHTML = html;
}

$('lgBtn').addEventListener('click', doLogin);
$('lgPass').addEventListener('keydown', function(e){ if (e.key === 'Enter') doLogin(); });
$('logoutBtn').addEventListener('click', logout);
$('refreshBtn').addEventListener('click', refresh);
$('pollAllBtn').addEventListener('click', function(){
  var list = currentClients.filter(function(c){ return c.status === 'online'; });
  if (!list.length) { toast('Нет клиентов в сети', true); return; }
  var chain = Promise.resolve();
  list.forEach(function(c){ chain = chain.then(function(){ return sendCmd(c.hostname, 'sysinfo', {}); }); });
});

function boot(){
  if (!TOKEN) { showLogin(); return; }
  api('/api/me').then(function(j){
    if (j && j.ok) { ME = j.login; $('meLine').textContent = 'администратор: ' + ME + (j.legacy ? ' (токен-API)' : ''); showPanel(); refresh(); }
    else showLogin();
  }).catch(function(){ /* showLogin уже вызван */ });
}

boot();
</script>
</body>
</html>
'''

class HttpApi:
    '''Веб-панель и HTTP-API для телефона администратора (iPhone / Android).
    Работает в отдельном потоке рядом с AdminServer и пользуется его базой
    данных и методом send_command.

    Открытие корневой страницы в браузере показывает мобильную панель: вход по
    логину и паролю администратора, список компьютеров, кнопки команд и журнал.
    JSON-API сохраняет совместимость с прежними клиентами: /api/status,
    /api/commands и POST /api/command с параметром token (токен = пароль
    агента). Панель использует сессионные токены, выданные через /api/login.
    '''

    SESSION_TTL = 12 * 3600

    def __init__(self, admin_server, port, token):
        self.admin_server = admin_server
        self.db = admin_server.db
        self.port = port
        self.token = token
        self.sessions = {}
        self.sessions_lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def _headers(self, code, content_type, length):
                self.send_response(code)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(length))
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Auth-Token')
                self.end_headers()

            def _send(self, code, payload, content_type = 'application/json; charset=utf-8'):
                data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii = False).encode('utf-8')
                self._headers(code, content_type, len(data))
                try:
                    self.wfile.write(data)
                except Exception:
                    pass

            def do_OPTIONS(self):
                self._headers(204, 'text/plain', 0)

            def _token_from(self, qs):
                tok = self.headers.get('X-Auth-Token') or ''
                if not tok:
                    tok = (qs.get('token', [''])[0] or '')
                return tok

            def _identity(self, qs):
                # Возвращает {'login': ..., 'legacy': ...} или None при отказе.
                tok = self._token_from(qs)
                if not tok:
                    return None
                if tok == outer.token:
                    return {'login': 'токен-API', 'legacy': True}
                with outer.sessions_lock:
                    sess = outer.sessions.get(tok)
                    if sess and sess['expires'] > time.time():
                        sess['expires'] = time.time() + outer.SESSION_TTL
                        return {'login': sess['login'], 'legacy': False}
                    if sess:
                        outer.sessions.pop(tok, None)
                return None

            def do_GET(self):
                url = urlparse(self.path)
                qs = parse_qs(url.query)
                path = url.path
                if path in ('/', '/index.html'):
                    self._send(200, WEB_PANEL_HTML.encode('utf-8'), 'text/html; charset=utf-8')
                    return
                if path == '/icon.png':
                    try:
                        data = base64.b64decode(ICON_PNG_B64)
                    except Exception:
                        data = b''
                    self._send(200, data, 'image/png')
                    return
                ident = self._identity(qs)
                if ident is None:
                    self._send(403, {'ok': False, 'error': 'требуется вход администратора'})
                    return
                if path == '/api/me':
                    self._send(200, {'ok': True, 'login': ident['login'], 'legacy': ident['legacy'],
                                     'app': APP_NAME, 'version': APP_VERSION})
                    return
                if path == '/api/status':
                    self._send(200, outer.status_payload())
                    return
                if path == '/api/commands':
                    self._send(200, outer.commands_payload())
                    return
                self._send(404, {'ok': False, 'error': 'неизвестный путь'})

            def do_POST(self):
                url = urlparse(self.path)
                qs = parse_qs(url.query)
                path = url.path
                if path == '/api/login':
                    try:
                        length = int(self.headers.get('Content-Length') or 0)
                        body = json.loads(self.rfile.read(length).decode('utf-8') or '{}')
                        if not isinstance(body, dict):
                            raise ValueError
                    except Exception:
                        self._send(400, {'ok': False, 'error': 'неверный JSON'})
                        return
                    self._send(200, outer.api_login(body))
                    return
                if path == '/api/logout':
                    tok = self._token_from(qs)
                    with outer.sessions_lock:
                        outer.sessions.pop(tok, None)
                    self._send(200, {'ok': True})
                    return
                ident = self._identity(qs)
                if ident is None:
                    self._send(403, {'ok': False, 'error': 'требуется вход администратора'})
                    return
                if path != '/api/command':
                    self._send(404, {'ok': False, 'error': 'неизвестный путь'})
                    return
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    body = json.loads(self.rfile.read(length).decode('utf-8') or '{}')
                    if not isinstance(body, dict):
                        raise ValueError
                except Exception:
                    self._send(400, {'ok': False, 'error': 'неверный JSON'})
                    return
                self._send(200, outer.do_command(body, admin_login = ident['login']))

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(('0.0.0.0', port), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target = self.httpd.serve_forever, daemon = True, name = 'http-api')

    def start(self):
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    def api_login(self, body):
        # Вход администратора: проверка пароля, выдача сессионного токена.
        login = (body.get('login') or '').strip()
        password = body.get('password') or ''
        if not login or not password:
            return {'ok': False, 'error': 'нужны поля login и password'}
        if not self.db.verify_admin(login, password):
            time.sleep(0.5)
            self.db.insert_event('WARN', 'веб-панель', 'Неудачная попытка входа «{}»'.format(login))
            return {'ok': False, 'error': 'неверный логин или пароль'}
        tok = hashlib.sha256('{}|{}|{}'.format(login, time.time_ns(), self.port).encode('utf-8')).hexdigest()
        with self.sessions_lock:
            self.sessions[tok] = {'login': login, 'expires': time.time() + self.SESSION_TTL}
        self.db.insert_event('INFO', 'веб-панель', 'Вход администратора «{}» через веб-панель'.format(login))
        return {'ok': True, 'token': tok, 'login': login, 'app': APP_NAME, 'version': APP_VERSION}

    def panel_url(self, ip = None):
        # Адрес мобильной панели в локальной сети.
        if ip is None:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.connect(('8.8.8.8', 80))
                ip = sock.getsockname()[0]
                sock.close()
            except Exception:
                ip = '127.0.0.1'
        return 'http://{}:{}/'.format(ip, self.port)

    def status_payload(self):
        clients = self.db.list_clients()
        online = sum((1 for c in clients if c.get('status') == 'online'))
        events = self.db.list_events(limit = 15)
        return {
            'ok': True,
            'app': APP_NAME,
            'version': APP_VERSION,
            'summary': {
                'online': online,
                'total': len(clients),
                'interval': self.admin_server.poll_interval },
            'clients': [ {
                'id': c.get('id'),
                'hostname': c.get('hostname'),
                'username': c.get('username'),
                'ip': c.get('ip'),
                'os': ' '.join((x for x in (c.get('os_name'), c.get('os_release')) if x)),
                'cpu': c.get('cpu_model'),
                'ram_mb': c.get('ram_total_mb'),
                'status': c.get('status'),
                'last_seen': c.get('last_seen') } for c in clients ],
            'events': [ {
                'ts': e.get('ts'),
                'level': e.get('level'),
                'source': e.get('source'),
                'message': e.get('message') } for e in events ] }

    def commands_payload(self):
        rows = self.db.list_commands(limit = 20)
        return {
            'ok': True,
            'commands': [ {
                'id': r.get('id'),
                'time': r.get('created_at'),
                'hostname': r.get('hostname') or '?',
                'action': r.get('action'),
                'admin': r.get('admin_login'),
                'status': r.get('status'),
                'result': (r.get('result_text') or '')[:1500] } for r in rows ] }

    def do_command(self, body, admin_login = 'мобильный'):
        hostname = (body.get('hostname') or '').strip()
        action = (body.get('action') or '').strip()
        args = body.get('args') or {}
        if not hostname or not action:
            return {
                'ok': False,
                'error': 'нужны поля hostname и action' }
        if action not in API_ALLOWED_ACTIONS:
            return {
                'ok': False,
                'error': 'неизвестное действие: {}'.format(action) }
        if action in API_CONFIRM_ACTIONS and args.get('confirm') is not True:
            return {
                'ok': False,
                'error': 'действие «{}» требует подтверждения: передайте {{"confirm": true}}'.format(action) }
        if action == 'exec' and not (args.get('command') or '').strip():
            return {
                'ok': False,
                'error': 'пустая команда' }
        target = None
        for session in self.admin_server.online_sessions():
            client = self.db.get_client(session.client_id)
            if client and client.get('hostname') == hostname:
                target = session
                break
        if target is None:
            return {
                'ok': False,
                'error': 'клиент «{}» не в сети'.format(hostname) }

        try:
            self.admin_server.send_command(target, action, args, admin_login = admin_login)
        except RuntimeError as exc:
            return {
                'ok': False,
                'error': str(exc) }

        self.db.insert_event('INFO', 'веб-панель', 'Команда «{}» → {} ({})'.format(action, hostname, admin_login))
        return {
            'ok': True,
            'queued': True,
            'action': action,
            'hostname': hostname,
            'note': 'результат появится в журнале команд через несколько секунд' }



ICON_PNG_B64 = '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'
ICON_ICO_B64 = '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'
BG_APP = '#E9EAEE'
BG_SIDEBAR = '#F6F7F9'
BG_CARD = '#FFFFFF'
BG_CARD2 = '#F0F1F4'
BG_HOVER = '#E4E6EB'
BG_INPUT = '#F7F8FA'
BORDER = '#D9DCE2'
ACCENT = '#141519'
ACCENT_DIM = '#2C2E35'
ACCENT_SOFT = '#E4E6EB'
ON_ACCENT = '#FFFFFF'
TEXT = '#17181C'
TEXT_MUTED = '#6E747E'
TEXT_DIM = '#9AA0A9'
GREEN = '#16A34A'
GREEN_DIM = '#0E7A37'
RED = '#DC2626'
AMBER = '#B45309'
STATUS_RUS = {
    'online': 'в сети',
    'offline': 'не в сети' }

def app_icon(root):
    '''Устанавливает встроенную иконку окна (иконка в заголовке и на панели задач).'''
    
    try:
        icon = tk.PhotoImage(master = root, data = ICON_PNG_B64)
    except Exception:
        return None

    
    try:
        root.iconphoto(True, icon)
    except Exception:
        pass
    

    root._la_icon = icon
    return icon


def extract_app_ico(path = None):
    '''Выгружает встроенную ICO-иконку рядом с программой (для ярлыка Windows).'''
    if path is None:
        path = os.path.join(PROGRAM_DIR, 'lan_admin.ico')
    
    try:
        with open(path, 'wb') as fh:
            fh.write(base64.b64decode(ICON_ICO_B64))
        return path
    except Exception:
        return None



def draw_icon(canvas, kind, color):
    '''Пиктограммы разделов, нарисованные примитивами Canvas (18x18).'''
    c = canvas
    if kind == 'dashboard':
        for x, y in ((2, 2), (11, 2), (2, 11)):
            c.create_rectangle(x, y, x + 5, y + 5, outline = color, width = 2)
        c.create_rectangle(11, 11, 16, 16, fill = color, outline = color)
        return None
    if kind == 'clients':
        c.create_rectangle(2, 3, 16, 12, outline = color, width = 2)
        c.create_line(9, 12, 9, 15, fill = color, width = 2)
        c.create_line(5, 15, 13, 15, fill = color, width = 2)
        return None
    if kind == 'commands':
        c.create_rectangle(2, 3, 16, 15, outline = color, width = 2)
        c.create_line(5, 7, 8, 9, fill = color, width = 2)
        c.create_line(8, 9, 5, 11, fill = color, width = 2)
        c.create_line(10, 11, 13, 11, fill = color, width = 2)
        return None
    if kind == 'logs':
        for y in (4, 9, 14):
            c.create_oval(2, y - 1, 4, y + 1, fill = color, outline = color)
            c.create_line(7, y, 16, y, fill = color, width = 2)
        return None
    if kind == 'settings':
        for i, y in enumerate((4, 9, 14)):
            c.create_line(2, y, 16, y, fill = color, width = 2)
            cx = (6, 12, 9)[i]
            c.create_oval(cx - 2, y - 2, cx + 2, y + 2, fill = BG_CARD, outline = color, width = 2)
        return None
    if kind == 'server':
        for y in (2, 7, 12):
            c.create_rectangle(2, y, 16, y + 4, outline = color, width = 2)
            c.create_oval(12, y + 1, 14, y + 3, fill = color, outline = color)
        return None
    if kind == 'client':
        c.create_rectangle(2, 3, 16, 13, outline = color, width = 2)
        c.create_line(6, 16, 12, 16, fill = color, width = 2)
        c.create_oval(7, 6, 11, 10, fill = color, outline = color)
        return None


class LoginDialog:
    '''Модальное окно входа в консоль администратора (светлая тема).'''
    
    def __init__(self, root, db):
        self.db = db
        self.result = False
        self.login = None
        self.attempts = 0
        self.top = tk.Toplevel(root)
        self.top.title('LAN Admin — вход')
        self.top.resizable(False, False)
        self.top.configure(bg = BG_APP)
        card = tk.Frame(self.top, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        card.pack(fill = 'both', expand = True, padx = 24, pady = 24)
        head = tk.Frame(card, bg = BG_CARD)
        head.pack(fill = 'x', padx = 28, pady = (28, 4))
        dot = tk.Canvas(head, width = 26, height = 26, bg = BG_CARD, highlightthickness = 0)
        dot.pack(side = 'left')
        dot.create_oval(2, 2, 24, 24, fill = ACCENT, outline = ACCENT)
        dot.create_text(13, 13, text = 'A', fill = ON_ACCENT, font = self._ui_font(11, True))
        tk.Label(head, text = '  Консоль администратора', bg = BG_CARD, fg = TEXT, font = self._ui_font(14, True)).pack(side = 'left')
        tk.Label(head, text = 'LAN Admin', bg = BG_CARD, fg = TEXT_DIM, font = self._ui_font(9)).pack(side = 'right')
        tk.Label(card, text = 'Введите логин и пароль администратора сервера', bg = BG_CARD, fg = TEXT_MUTED, font = self._ui_font(9)).pack(anchor = 'w', padx = 28, pady = (0, 16))
        form = tk.Frame(card, bg = BG_CARD)
        form.pack(fill = 'x', padx = 28)
        tk.Label(form, text = 'Логин', bg = BG_CARD, fg = TEXT_MUTED, font = self._ui_font(9)).pack(anchor = 'w', pady = (0, 6))
        self.login_entry = tk.Entry(form, bg = BG_INPUT, fg = TEXT, insertbackground = TEXT, relief = 'flat', highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, font = self._ui_font(11))
        self.login_entry.insert(0, 'admin')
        self.login_entry.pack(fill = 'x', pady = (0, 12))
        tk.Label(form, text = 'Пароль', bg = BG_CARD, fg = TEXT_MUTED, font = self._ui_font(9)).pack(anchor = 'w', pady = (0, 6))
        self.password_entry = tk.Entry(form, bg = BG_INPUT, fg = TEXT, insertbackground = TEXT, relief = 'flat', show = '•', highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, font = self._ui_font(11))
        self.password_entry.pack(fill = 'x', pady = (0, 4))
        self.error_label = tk.Label(card, text = '', bg = BG_CARD, fg = RED, font = self._ui_font(9), anchor = 'w')
        self.error_label.pack(fill = 'x', padx = 28, pady = (6, 2))
        buttons = tk.Frame(card, bg = BG_CARD)
        buttons.pack(fill = 'x', padx = 28, pady = (6, 24))
        tk.Button(buttons, text = 'Войти', command = self._login, relief = 'flat', bg = ACCENT, fg = ON_ACCENT, activebackground = ACCENT_DIM, activeforeground = ON_ACCENT, cursor = 'hand2', borderwidth = 0, font = self._ui_font(11, True), padx = 22, pady = 7).pack(side = 'left')
        tk.Button(buttons, text = 'Выход', command = self._cancel, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, activebackground = BG_HOVER, cursor = 'hand2', borderwidth = 0, font = self._ui_font(11), padx = 22, pady = 7).pack(side = 'left', padx = (10, 0))
        tk.Label(card, text = 'Учётная запись по умолчанию: admin / admin — смените пароль в разделе «Настройки»', bg = BG_CARD, fg = TEXT_DIM, font = self._ui_font(8)).pack(anchor = 'w', padx = 28, pady = (0, 20))
        self.top.protocol('WM_DELETE_WINDOW', self._cancel)
        self.top.bind('<Return>', (lambda event: self._login()))
        self.password_entry.focus_set()
        self._center(root)
        self.top.grab_set()

    
    @staticmethod
    def _ui_font(size, bold = False):
        from tkinter import font as tkfont
        family = tkfont.nametofont('TkDefaultFont').actual('family')
        return (family, size, 'bold') if bold else (family, size)

    
    def _center(self, root):
        self.top.update_idletasks()
        x = max(0, (root.winfo_screenwidth() - self.top.winfo_width()) // 2)
        y = max(0, (root.winfo_screenheight() - self.top.winfo_height()) // 3)
        self.top.geometry('+{}+{}'.format(x, y))

    
    def _login(self):
        login = self.login_entry.get().strip()
        password = self.password_entry.get()
        if self.db.verify_admin(login, password):
            self.result = True
            self.login = login
            self.top.grab_release()
            self.top.destroy()
            return None
        self.attempts += 1
        self.error_label.config(text = 'Неверный логин или пароль (попытка {} из 3)'.format(self.attempts))
        self.password_entry.delete(0, 'end')
        self.password_entry.focus_set()
        if self.attempts >= 3:
            self._cancel()
            return None

    
    def _cancel(self):
        self.result = False
        self.top.grab_release()
        self.top.destroy()



class MessageDialog:
    '''Диалог отправки сообщения на экран клиентского компьютера (светлая тема).'''
    
    def __init__(self, root, client_label):
        self.result = None
        self.top = tk.Toplevel(root)
        self.top.title('Сообщение клиенту')
        self.top.resizable(False, False)
        self.top.configure(bg = BG_APP)
        card = tk.Frame(self.top, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        card.pack(fill = 'both', expand = True, padx = 20, pady = 20)
        tk.Label(card, text = 'Отправка сообщения на экран «{}»'.format(client_label), bg = BG_CARD, fg = TEXT, font = self._ui_font(11, True), anchor = 'w').pack(fill = 'x', padx = 24, pady = (20, 12))
        form = tk.Frame(card, bg = BG_CARD)
        form.pack(fill = 'x', padx = 24)
        tk.Label(form, text = 'Заголовок', bg = BG_CARD, fg = TEXT_MUTED, font = self._ui_font(9)).pack(anchor = 'w', pady = (0, 6))
        self.title_entry = tk.Entry(form, bg = BG_INPUT, fg = TEXT, relief = 'flat', insertbackground = TEXT, highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, font = self._ui_font(11))
        self.title_entry.insert(0, 'Сообщение от администратора')
        self.title_entry.pack(fill = 'x', pady = (0, 12))
        tk.Label(form, text = 'Текст сообщения', bg = BG_CARD, fg = TEXT_MUTED, font = self._ui_font(9)).pack(anchor = 'w', pady = (0, 6))
        self.text_entry = tk.Text(form, width = 44, height = 6, bg = BG_INPUT, fg = TEXT, insertbackground = TEXT, relief = 'flat', highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, font = self._ui_font(11), padx = 8, pady = 6)
        self.text_entry.pack(fill = 'x', pady = (0, 4))
        buttons = tk.Frame(card, bg = BG_CARD)
        buttons.pack(fill = 'x', padx = 24, pady = (8, 22))
        tk.Button(buttons, text = 'Отправить', command = self._send, relief = 'flat', bg = ACCENT, fg = ON_ACCENT, activebackground = ACCENT_DIM, cursor = 'hand2', borderwidth = 0, font = self._ui_font(11, True), padx = 22, pady = 7).pack(side = 'left')
        tk.Button(buttons, text = 'Отмена', command = self.top.destroy, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, activebackground = BG_HOVER, cursor = 'hand2', borderwidth = 0, font = self._ui_font(11), padx = 22, pady = 7).pack(side = 'left', padx = (10, 0))
        self.top.bind('<Return>', (lambda event: self._send()))
        self.text_entry.focus_set()
        self._center(root)
        self.top.grab_set()

    
    @staticmethod
    def _ui_font(size, bold = False):
        from tkinter import font as tkfont
        family = tkfont.nametofont('TkDefaultFont').actual('family')
        return (family, size, 'bold') if bold else (family, size)

    
    def _center(self, root):
        self.top.update_idletasks()
        x = max(0, (root.winfo_screenwidth() - self.top.winfo_width()) // 2)
        y = max(0, (root.winfo_screenheight() - self.top.winfo_height()) // 3)
        self.top.geometry('+{}+{}'.format(x, y))

    
    def _send(self):
        text = self.text_entry.get('1.0', 'end').strip()
        if not text:
            messagebox.showwarning('Сообщение', 'Введите текст сообщения.', parent = self.top)
            return None
        self.result = {
            'title': self.title_entry.get().strip() or 'Сообщение',
            'text': text }
        self.top.grab_release()
        self.top.destroy()


import tkinter.font as tkfont
from collections import deque

class ServerApp:
    '''Главное окно консоли администратора (светлая тема, панель управления).'''
    NAV_TITLES = {
        'overview': 'Обзор',
        'clients': 'Компьютеры-клиенты',
        'commands': 'Управление и результаты',
        'logs': 'Журналы',
        'settings': 'Настройки' }
    
    def __init__(self, root, port, password, interval, admin_login = None, api_port = None):
        self.root = root
        app_icon(root)
        self.db = Database(DB_FILE)
        self.admin_login = admin_login or 'admin'
        self.q = queue.Queue()
        self.server = AdminServer(host = '0.0.0.0', port = port, db = self.db, agent_password = password, poll_interval = interval, event_cb = self._on_server_event)
        self.api = None
        if api_port:
            self.api = HttpApi(self.server, api_port, password)
            self.api.start()
            self.server.log_event('INFO', 'веб-панель', 'Мобильная панель запущена: {}'.format(self.api.panel_url()))
        self._lan_ip = self._server_lan_ip()
        self.family = tkfont.nametofont('TkDefaultFont').actual('family')
        self.nav_buttons = { }
        self.pages = { }
        self.page_title = None
        self.sort_state = { }
        self.search_text = ''
        self.client_rows = []
        self.online_history = deque(maxlen = 60)
        self.result_counter = 0
        self.exec_history = []
        self.demo_agents = []
        self.current_page = 'overview'
        self._setup_style()
        self._build_ui()
        self.root.title('LAN Admin {} — консоль администратора'.format(APP_VERSION))
        self.root.geometry('1280x760')
        self.root.minsize(1040, 640)
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)
        self.server.start()
        self.root.after(120, self._process_queue)
        self.root.after(600, self._refresh_clients)
        self.root.after(1000, self._tick_history)
        self.root.after(2000, self._update_statusbar)
        if os.environ.get('LAN_ADMIN_SELFTEST'):
            self.root.after(2200, self._selftest)
            return None

    
    def _f(self, size, bold = False):
        return (self.family, size, 'bold') if bold else (self.family, size)

    
    def _setup_style(self):
        style = ttk.Style(self.root)
        style.configure('.', background = BG_APP, foreground = TEXT, bordercolor = BORDER, focuscolor = ACCENT, font = self._f(10))
        style.configure('TButton', background = BG_CARD2, foreground = TEXT, borderwidth = 0, focusthickness = 0, padding = (12, 7), font = self._f(10))
        style.map('TButton', background = [
            ('active', BG_HOVER),
            ('pressed', BORDER)], foreground = [
            ('disabled', TEXT_DIM)])
        style.configure('Accent.TButton', background = ACCENT, foreground = ON_ACCENT, font = self._f(10, True))
        style.map('Accent.TButton', background = [
            ('active', ACCENT_DIM),
            ('pressed', BORDER)], foreground = [
            ('active', ON_ACCENT)])
        style.configure('TEntry', fieldbackground = BG_INPUT, foreground = TEXT, insertcolor = TEXT, bordercolor = BORDER, lightcolor = BORDER, darkcolor = BORDER, padding = 6)
        style.configure('TCombobox', fieldbackground = BG_INPUT, foreground = TEXT, bordercolor = BORDER, lightcolor = BORDER, darkcolor = BORDER, arrowcolor = TEXT_MUTED, padding = 4)
        style.map('TCombobox', fieldbackground = [
            ('readonly', BG_INPUT)], foreground = [
            ('readonly', TEXT)], selectbackground = [
            ('readonly', BG_CARD2)], selectforeground = [
            ('readonly', TEXT)])
        style.configure('TSpinbox', fieldbackground = BG_INPUT, foreground = TEXT, background = BG_CARD2, bordercolor = BORDER, lightcolor = BORDER, darkcolor = BORDER, arrowcolor = TEXT_MUTED, padding = 4)
        style.configure('Treeview', background = BG_CARD, fieldbackground = BG_CARD, foreground = TEXT, rowheight = 34, borderwidth = 0, font = self._f(10))
        style.map('Treeview', background = [
            ('selected', ACCENT)], foreground = [
            ('selected', ON_ACCENT)])
        style.configure('Treeview.Heading', background = BG_CARD2, foreground = TEXT_MUTED, relief = 'flat', padding = (10, 9), font = self._f(9, True))
        style.map('Treeview.Heading', background = [
            ('active', BG_HOVER)], foreground = [
            ('active', ACCENT)])
        style.configure('Vertical.TScrollbar', background = BG_CARD2, troughcolor = BG_APP, bordercolor = BG_APP, arrowcolor = TEXT_DIM, relief = 'flat')
        style.configure('Horizontal.TScrollbar', background = BG_CARD2, troughcolor = BG_APP, bordercolor = BG_APP, arrowcolor = TEXT_DIM, relief = 'flat')
        style.map('TScrollbar', background = [
            ('active', BG_HOVER)])

    
    def _card(self, parent, title = None, buttons = None):
        '''Карточка в стиле референса: светлая панель с мягкой рамкой и заголовком.'''
        card = tk.Frame(parent, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        if title:
            head = tk.Frame(card, bg = BG_CARD)
            head.pack(fill = 'x', padx = 14, pady = (12, 0))
            tk.Label(head, text = title, bg = BG_CARD, fg = TEXT, font = self._f(12, True)).pack(side = 'left')
            if buttons:
                for text, cmd in reversed(buttons):
                    tk.Button(head, text = text, command = cmd, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, cursor = 'hand2', activebackground = BG_HOVER, activeforeground = ACCENT, borderwidth = 0, font = self._f(9), padx = 10, pady = 3).pack(side = 'right', padx = (6, 0))
        inner = tk.Frame(card, bg = BG_CARD)
        inner.pack(fill = 'both', expand = True, padx = 14, pady = (10 if title else 12, 12))
        return (card, inner)

    
    def _build_ui(self):
        self._build_menu()
        top = tk.Frame(self.root, bg = BG_APP)
        top.pack(fill = 'x', padx = 18, pady = (14, 10))
        tk.Label(top, text = 'Панель управления', bg = BG_APP, fg = TEXT, font = self._f(16, True)).pack(side = 'left')
        self.page_title = tk.Label(top, text = 'Обзор', bg = BG_APP, fg = TEXT_DIM, font = self._f(11))
        self.page_title.pack(side = 'left', padx = (14, 0), pady = (4, 0))
        chip = tk.Frame(top, bg = BG_APP)
        chip.pack(side = 'right')
        avatar = tk.Canvas(chip, width = 30, height = 30, bg = BG_APP, highlightthickness = 0)
        avatar.pack(side = 'left')
        avatar.create_oval(2, 2, 28, 28, fill = ACCENT, outline = ACCENT)
        avatar.create_text(15, 15, text = 'A', fill = ON_ACCENT, font = self._f(12, True))
        info = tk.Frame(chip, bg = BG_APP)
        info.pack(side = 'left', padx = (10, 0))
        tk.Label(info, text = self.admin_login, bg = BG_APP, fg = TEXT, font = self._f(10, True), anchor = 'e').pack(anchor = 'e')
        tk.Label(info, text = 'вход выполнен', bg = BG_APP, fg = TEXT_DIM, font = self._f(8), anchor = 'e').pack(anchor = 'e')
        self.statusbar = tk.Label(self.root, bg = BG_APP, fg = TEXT_DIM, font = self._f(9), anchor = 'w', padx = 18, pady = 6)
        self.statusbar.pack(fill = 'x', side = 'bottom')
        body = tk.Frame(self.root, bg = BG_APP)
        body.pack(fill = 'both', expand = True, padx = 18, pady = (0, 8))
        self._build_sidebar(body)
        content = tk.Frame(body, bg = BG_APP)
        content.pack(side = 'left', fill = 'both', expand = True, padx = (14, 0))
        for key in self.NAV_TITLES:
            page = tk.Frame(content, bg = BG_APP)
            page.place(x = 0, y = 0, relwidth = 1, relheight = 1)
            self.pages[key] = page
        self._build_page_overview(self.pages['overview'])
        self._build_page_clients(self.pages['clients'])
        self._build_page_commands(self.pages['commands'])
        self._build_page_logs(self.pages['logs'])
        self._build_page_settings(self.pages['settings'])
        self._show_page('overview')

    
    def _build_sidebar(self, parent):
        sidebar = tk.Frame(parent, bg = BG_SIDEBAR, width = 232, highlightthickness = 1, highlightbackground = BORDER)
        sidebar.pack(side = 'left', fill = 'y')
        sidebar.pack_propagate(False)
        logo = tk.Frame(sidebar, bg = BG_SIDEBAR)
        logo.pack(fill = 'x', padx = 16, pady = (16, 18))
        logo_icon = tk.Canvas(logo, width = 30, height = 30, bg = BG_SIDEBAR, highlightthickness = 0)
        logo_icon.pack(side = 'left')
        draw_icon(logo_icon, 'server', ACCENT)
        logo_text = tk.Frame(logo, bg = BG_SIDEBAR)
        logo_text.pack(side = 'left', padx = (10, 0))
        tk.Label(logo_text, text = 'LAN Admin', bg = BG_SIDEBAR, fg = TEXT, font = self._f(14, True)).pack(anchor = 'w')
        tk.Label(logo_text, text = 'версия {}'.format(APP_VERSION), bg = BG_SIDEBAR, fg = TEXT_DIM, font = self._f(8)).pack(anchor = 'w')
        nav = tk.Frame(sidebar, bg = BG_SIDEBAR)
        nav.pack(fill = 'x', padx = 8)
        for key, icon, title in (('overview', 'dashboard', 'Обзор'), ('clients', 'clients', 'Клиенты'), ('commands', 'commands', 'Управление'), ('logs', 'logs', 'Журналы'), ('settings', 'settings', 'Настройки')):
            self._nav_item(nav, key, icon, title)
        self.nav_badge = tk.Label(sidebar, text = '', bg = BG_SIDEBAR, fg = TEXT_DIM, font = self._f(9), anchor = 'w')
        self.nav_badge.pack(side = 'bottom', fill = 'x', padx = 18, pady = 12)

    
    def _nav_item(self, parent, key, icon, title):
        row = tk.Frame(parent, bg = BG_SIDEBAR, cursor = 'hand2')
        row.pack(fill = 'x', pady = 2)
        icon_c = tk.Canvas(row, width = 18, height = 18, bg = BG_SIDEBAR, highlightthickness = 0)
        icon_c.pack(side = 'left', padx = (10, 10), pady = 9)
        draw_icon(icon_c, icon, TEXT_MUTED)
        lbl = tk.Label(row, text = title, bg = BG_SIDEBAR, fg = TEXT_MUTED, font = self._f(11), cursor = 'hand2')
        lbl.pack(side = 'left', pady = 9)
        badge = tk.Label(row, text = '', bg = BG_SIDEBAR, fg = ON_ACCENT, font = self._f(9, True), padx = 6, pady = 1)
        badge.pack(side = 'right', padx = (0, 10), pady = 9)
        for widget in (row, icon_c, lbl, badge):
            widget.bind('<Button-1>', (lambda event, k = key: self._show_page(k)))
        self.nav_buttons[key] = {
            'row': row,
            'icon': icon_c,
            'label': lbl,
            'badge': badge,
            'icon_kind': icon }

    
    def _show_page(self, key):
        self.current_page = key
        self.pages[key].lift()
        self.page_title.config(text = self.NAV_TITLES[key])
        for k, item in self.nav_buttons.items():
            selected = k == key
            bg = ACCENT if selected else BG_SIDEBAR
            fg = ON_ACCENT if selected else TEXT_MUTED
            item['row'].config(bg = bg)
            item['icon'].config(bg = bg)
            item['label'].config(bg = bg, fg = fg, font = self._f(11, selected))
            item['badge'].config(bg = bg, fg = fg)
            draw_icon(item['icon'], item['icon_kind'], ON_ACCENT if selected else TEXT_MUTED)
        if key == 'overview':
            self._update_overview()
            return None

    
    def _stat_card(self, parent, key, title):
        card = tk.Frame(parent, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        card.pack(side = 'left', fill = 'both', expand = True, padx = (0, 12))
        inner = tk.Frame(card, bg = BG_CARD)
        inner.pack(fill = 'both', expand = True, padx = 16, pady = 14)
        tk.Label(inner, text = title, bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9)).pack(anchor = 'w')
        value = tk.Label(inner, text = '—', bg = BG_CARD, fg = TEXT, font = self._f(21, True))
        value.pack(anchor = 'w', pady = (4, 2))
        sub = tk.Label(inner, text = '', bg = BG_CARD, fg = TEXT_DIM, font = self._f(9))
        sub.pack(anchor = 'w')
        self.stat_cards[key] = {
            'value': value,
            'sub': sub }

    
    def _set_stat(self, key, value, sub = '', sub_color = None):
        card = self.stat_cards[key]
        card['value'].config(text = value)
        card['sub'].config(text = sub, fg = sub_color or TEXT_DIM)

    
    def _build_page_overview(self, page):
        self.stat_cards = { }
        stats = tk.Frame(page, bg = BG_APP)
        stats.pack(fill = 'x')
        for key, title in (('online', 'Клиентов в сети'), ('total', 'Всего в базе'), ('cmds', 'Команд за сеанс'), ('interval', 'Интервал опроса, с')):
            self._stat_card(stats, key, title)
        row2 = tk.Frame(page, bg = BG_APP)
        row2.pack(fill = 'both', expand = True, pady = (14, 0))
        (act_card, act_inner) = self._card(row2, 'Активность сети')
        act_card.pack(side = 'left', fill = 'both', expand = True)
        self.activity_hint = tk.Label(act_inner, text = 'Клиентов в сети за последние 10 минут', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w')
        self.activity_hint.pack(fill = 'x', pady = (2, 4))
        self.spark_canvas = tk.Canvas(act_inner, bg = BG_CARD, height = 120, highlightthickness = 0)
        self.spark_canvas.pack(fill = 'both', expand = True)
        self.spark_canvas.bind('<Configure>', (lambda event: self._draw_sparkline()))
        (gauge_card, gauge_inner) = self._card(row2, 'Доступность клиентов')
        gauge_card.pack(side = 'left', fill = 'y', padx = (12, 0))
        self.gauge_canvas = tk.Canvas(gauge_inner, width = 190, height = 190, bg = BG_CARD, highlightthickness = 0)
        self.gauge_canvas.pack(pady = (2, 4))
        self.gauge_label = tk.Label(gauge_inner, text = '—', bg = BG_CARD, fg = TEXT, font = self._f(10), justify = 'center')
        self.gauge_label.pack(pady = (0, 8))
        (ev_card, ev_inner) = self._card(page, 'Последние события', buttons = [
            ('Все события', (lambda : self._show_page('logs')))])
        ev_card.pack(fill = 'both', expand = True, pady = (14, 0))
        self.overview_log = self._make_log_text(ev_inner, height = 7)
        self.overview_log.pack(fill = 'both', expand = True)

    
    def _draw_sparkline(self):
        canvas = self.spark_canvas
        canvas.delete('all')
        width = max(canvas.winfo_width(), 200)
        height = max(canvas.winfo_height(), 80)
        data = list(self.online_history)
        pad = 8
        canvas.create_line(pad, height - pad, width - pad, height - pad, fill = BORDER, width = 1)
        for i in range(1, 4):
            x = pad + (width - 2 * pad) * i / 4
            canvas.create_line(x, pad, x, height - pad, fill = BORDER)
        if len(data) >= 2:
            max_val = max(max(data), 1)
            points = []
            for i, val in enumerate(data):
                x = pad + (width - 2 * pad) * i / (len(data) - 1)
                y = height - pad - (height - 2 * pad) * (val / max_val)
                points.append((x, y))
            flat = [ coord for point in points for coord in point ]
            canvas.create_polygon(points[0][0], height - pad, *flat, points[-1][0], height - pad, fill = '#EFF1F6', outline = '')
            canvas.create_line(*flat, fill = ACCENT, width = 2, smooth = True)
            (last_x, last_y) = points[-1]
            canvas.create_oval(last_x - 3, last_y - 3, last_x + 3, last_y + 3, fill = ACCENT, outline = BG_CARD)
            return None
        canvas.create_text(width // 2, height // 2, text = 'Сбор статистики...', fill = TEXT_DIM, font = self._f(9))

    
    def _draw_gauge(self, online, total):
        canvas = self.gauge_canvas
        canvas.delete('all')
        share = online / total if total else 0.0
        (cx, cy, r) = (95, 95, 68)
        canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start = 0, extent = 359.9, style = 'arc', outline = BORDER, width = 12)
        if share > 0:
            canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start = 90, extent = -359.9 * share, style = 'arc', outline = ACCENT, width = 12)
        canvas.create_text(cx, cy, text = '{:.0f}%'.format(share * 100), fill = TEXT, font = self._f(22, True))
        canvas.create_text(cx, cy + 30, text = 'в сети', fill = TEXT_DIM, font = self._f(9))

    
    def _tick_history(self):
        if not self.root.winfo_exists():
            return None
        online = len(self.server.online_sessions())
        self.online_history.append(online)
        self._draw_sparkline()
        self._update_overview()
        self.root.after(10000, self._tick_history)

    
    def _update_overview(self):
        online = len(self.server.online_sessions())
        total = len(self.db.list_clients())
        self._set_stat('online', str(online), 'подключено сейчас', ACCENT if online else TEXT_DIM)
        self._set_stat('total', str(total), 'история подключений')
        self._set_stat('cmds', str(self.result_counter), 'выполнено с запуска')
        self._set_stat('interval', str(self.server.poll_interval), 'секунд между опросами')
        self._draw_gauge(online, total)
        if total:
            self.gauge_label.config(text = '{} из {} клиентов в сети'.format(online, total))
        else:
            self.gauge_label.config(text = 'Клиенты ещё не подключались')
        if self.nav_badge is not None:
            self.nav_badge.config(text = 'В сети: {}  •  В базе: {}'.format(online, total))
            return None

    
    def _make_log_text(self, parent, height = 8):
        text = tk.Text(parent, height = height, wrap = 'word', state = 'disabled', bg = BG_INPUT, fg = TEXT, relief = 'flat', padx = 10, pady = 8, font = self._f(9), selectbackground = BG_HOVER, selectforeground = TEXT)
        text.tag_configure('INFO', foreground = '#5F6570')
        text.tag_configure('WARN', foreground = AMBER)
        text.tag_configure('ERROR', foreground = RED)
        return text

    
    def _on_server_event(self, kind, payload = None):
        self.q.put((kind, payload))

    
    def _process_queue(self):
        if not self.root.winfo_exists():
            return None
        
        try:
            while True:
                (kind, payload) = self.q.get_nowait()
                if kind == 'clients_changed':
                    self._refresh_clients()
                elif kind == 'log':
                    self._log_append(payload)
                elif kind == 'result':
                    self._show_result(payload)
        except queue.Empty:
            pass

        self.root.after(120, self._process_queue)

    
    def _selftest(self):
        online = len(self.server.online_sessions())
        print('SELFTEST-OK server clients_in_db={} online={} title={}'.format(len(self.db.list_clients()), online, self.root.title()))
        self.root.destroy()

    
    def _on_close(self):
        if messagebox.askyesno('Выход', 'Остановить сервер и закрыть консоль?', parent = self.root):
            self.server.stop()
            self.root.destroy()
            return None

    CLIENT_COLUMNS = [
        ('host', 'Компьютер', 150),
        ('user', 'Пользователь', 100),
        ('ip', 'IP-адрес', 100),
        ('os', 'ОС', 170),
        ('status', 'Состояние', 95),
        ('last', 'Последний контакт', 140)]
    
    def _build_page_clients(self, page):
        head = tk.Frame(page, bg = BG_APP)
        head.pack(fill = 'x')
        tk.Label(head, text = 'Компьютеры-клиенты', bg = BG_APP, fg = TEXT, font = self._f(13, True)).pack(side = 'left')
        self.found_label = tk.Label(head, text = '', bg = BG_APP, fg = TEXT_DIM, font = self._f(9))
        self.found_label.pack(side = 'right', pady = (4, 0))
        search_row = tk.Frame(page, bg = BG_APP)
        search_row.pack(fill = 'x', pady = (10, 0))
        self.search_entry = tk.Entry(search_row, bg = BG_INPUT, fg = TEXT, insertbackground = TEXT, relief = 'flat', highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, font = self._f(10))
        self.search_entry.pack(side = 'left', fill = 'x', expand = True, ipady = 5)
        self._set_search_placeholder()
        self.search_entry.bind('<KeyRelease>', (lambda event: self._apply_filter()))
        self.search_entry.bind('<FocusIn>', self._search_focus_in)
        self.search_entry.bind('<FocusOut>', self._search_focus_out)
        tk.Button(search_row, text = 'Очистить', command = self._clear_search, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, cursor = 'hand2', activebackground = BG_HOVER, activeforeground = ACCENT, borderwidth = 0, font = self._f(9), padx = 12, pady = 7).pack(side = 'left', padx = (10, 0))
        main = tk.Frame(page, bg = BG_APP)
        main.pack(fill = 'both', expand = True, pady = (12, 0))
        (right_card, right_inner) = self._card(main, 'Сведения о клиенте', buttons = [
            ('Обновить', (lambda : self.poll_selected()))])
        right_card.config(width = 370)
        right_card.pack(side = 'right', fill = 'y', padx = (12, 0))
        right_card.pack_propagate(False)
        self.details_title = tk.Label(right_inner, text = 'Клиент не выбран', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w')
        self.details_title.pack(fill = 'x', pady = (2, 6))
        self.details_text = tk.Text(right_inner, wrap = 'word', state = 'disabled', bg = BG_INPUT, fg = TEXT, relief = 'flat', padx = 10, pady = 8, font = self._f(9), selectbackground = BG_HOVER)
        self.details_text.pack(fill = 'both', expand = True)
        left_card = tk.Frame(main, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        left_card.pack(side = 'left', fill = 'both', expand = True)
        tree_wrap = tk.Frame(left_card, bg = BG_CARD)
        tree_wrap.pack(fill = 'both', expand = True, padx = 6, pady = 6)
        self.clients_tree = ttk.Treeview(tree_wrap, columns = [ col for col, _, _ in self.CLIENT_COLUMNS ], show = 'headings', selectmode = 'browse')
        for col, text, width in self.CLIENT_COLUMNS:
            self.clients_tree.heading(col, text = text, command = (lambda c = col: self._sort_clients(c)))
            self.clients_tree.column(col, width = width, anchor = 'w')
        self.clients_tree.column('status', anchor = 'center')
        vsb = ttk.Scrollbar(tree_wrap, orient = 'vertical', command = self.clients_tree.yview)
        hsb = ttk.Scrollbar(tree_wrap, orient = 'horizontal', command = self.clients_tree.xview)
        self.clients_tree.configure(yscrollcommand = vsb.set, xscrollcommand = hsb.set)
        self.clients_tree.grid(row = 0, column = 0, sticky = 'nsew')
        vsb.grid(row = 0, column = 1, sticky = 'ns')
        hsb.grid(row = 1, column = 0, sticky = 'ew')
        tree_wrap.rowconfigure(0, weight = 1)
        tree_wrap.columnconfigure(0, weight = 1)
        self.clients_tree.tag_configure('online', foreground = GREEN)
        self.clients_tree.tag_configure('offline', foreground = TEXT_MUTED)
        self.clients_tree.bind('<<TreeviewSelect>>', (lambda event: self._show_client_details()))
        self.clients_tree.bind('<Double-1>', (lambda event: self.poll_selected()))
        self.clients_tree.bind('<Button-3>', self._client_context_menu)
        actions = tk.Frame(page, bg = BG_APP)
        actions.pack(fill = 'x', pady = (12, 0))
        row1 = tk.Frame(actions, bg = BG_APP)
        row1.pack(fill = 'x')
        row2 = tk.Frame(actions, bg = BG_APP)
        row2.pack(fill = 'x', pady = (8, 0))
        row1_buttons = [
            ('Опросить выбранного', self.poll_selected, 'Accent.TButton'),
            ('Опросить всех', self.poll_all, 'TButton'),
            ('Информация о системе', self.show_sysinfo, 'TButton'),
            ('Список процессов', self.show_processes, 'TButton'),
            ('Выполнить команду...', self.exec_command, 'TButton'),
            ('Сообщение...', self.send_message, 'TButton'),
            ('Скриншот', self.take_screenshot, 'TButton')]
        row2_buttons = [
            ('Блокировка', self.lock_client, 'TButton'),
            ('Перезагрузка', self.reboot_client, 'TButton'),
            ('Выключение', self.shutdown_client, 'TButton'),
            ('Завершить процесс...', self.kill_process_dialog, 'TButton'),
            ('Сообщение всем...', self.send_message_all, 'TButton'),
            ('Экспорт в CSV', self.export_clients_csv, 'TButton')]
        for text, cmd, style_name in row1_buttons:
            ttk.Button(row1, text = text, command = cmd, style = style_name).pack(side = 'left', padx = (0, 8))
        for text, cmd, style_name in row2_buttons:
            ttk.Button(row2, text = text, command = cmd, style = style_name).pack(side = 'left', padx = (0, 8))
        self.client_menu = tk.Menu(self.root, tearoff = 0, bg = BG_CARD2, fg = TEXT, bd = 0, relief = 'flat', activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        for text, cmd in (('Опросить', self.poll_selected), ('Информация о системе', self.show_sysinfo), ('Список процессов', self.show_processes), ('Выполнить команду...', self.exec_command), ('Сообщение...', self.send_message), ('Скриншот', self.take_screenshot)):
            self.client_menu.add_command(label = text, command = cmd)
        self.client_menu.add_separator()
        for text, cmd in (('Блокировка', self.lock_client), ('Перезагрузка', self.reboot_client), ('Выключение', self.shutdown_client), ('Завершить процесс...', self.kill_process_dialog)):
            self.client_menu.add_command(label = text, command = cmd)

    
    def _set_search_placeholder(self):
        placeholder = 'Поиск по имени компьютера, пользователю, IP или ОС'
        self.search_entry.insert(0, placeholder)
        self.search_entry.config(fg = TEXT_DIM)

    
    def _search_focus_in(self, event = None):
        placeholder = 'Поиск по имени компьютера, пользователю, IP или ОС'
        if self.search_entry.get() == placeholder:
            self.search_entry.delete(0, 'end')
            self.search_entry.config(fg = TEXT)
            return None

    
    def _search_focus_out(self, event = None):
        if not self.search_entry.get().strip():
            self._set_search_placeholder()
            return None

    
    def _clear_search(self):
        self.search_entry.delete(0, 'end')
        self._set_search_placeholder()
        self.search_text = ''
        self._render_clients()

    
    def _apply_filter(self):
        placeholder = 'Поиск по имени компьютера, пользователю, IP или ОС'
        text = self.search_entry.get().strip()
        if text == placeholder:
            text = ''
        self.search_text = text.lower()
        self._render_clients()

    
    def _sort_clients(self, col):
        key = {
            'host': 'hostname',
            'user': 'username',
            'ip': 'ip',
            'os': 'os_name',
            'status': 'status',
            'last': 'last_seen' }[col]
        self.sort_state[key] = not self.sort_state.get(key, False)
        self._render_clients()

    
    def _refresh_clients(self):
        if not self.root.winfo_exists():
            return None
        self.client_rows = self.db.list_clients()
        self._render_clients()
        self._update_overview()

    
    def _render_clients(self):
        rows = self.client_rows
        if self.search_text:
            rows = [r for r in rows if any((self.search_text in str(r.get(k, '') or '')) for k in ('hostname', 'username', 'ip', 'os_name', 'os_release', 'status'))]
        for key, reverse in self.sort_state.items():
            
            def sort_key(row, key = key):
                value = row.get(key) or ''
                if key == 'status':
                    value = 0 if value == 'online' else 1
                if isinstance(value, str):
                    return value.lower()
                return value

            rows = sorted(rows, key = sort_key, reverse = reverse)
        selection = self.clients_tree.focus()
        self.clients_tree.delete(*self.clients_tree.get_children())
        for row in rows:
            online = row['status'] == 'online'
            values = (row['hostname'], row['username'] or '?', row['ip'] or '—', '{} {}'.format(row['os_name'] or '?', row['os_release'] or ''), STATUS_RUS[row['status']], row['last_seen'])
            self.clients_tree.insert('', 'end', iid = str(row['id']), values = values, tags = ('online' if online else 'offline',))
        self.found_label.config(text = 'Показано: {} из {}'.format(len(rows), len(self.client_rows)))
        online_total = sum(( 1 for r in self.client_rows if r['status'] == 'online' ))
        badge = self.nav_buttons['clients']['badge']
        if online_total:
            badge.config(text = str(online_total), bg = ACCENT, fg = ON_ACCENT)
        else:
            badge.config(text = '', bg = BG_SIDEBAR, fg = TEXT_DIM)
        if selection:
            
            try:
                self.clients_tree.selection_set(selection)
                self.clients_tree.focus(selection)
            except tk.TclError:
                pass
            

        self._show_client_details()

    
    def _selected_client_id(self, required = True):
        focus = self.clients_tree.focus()
        if not focus:
            if required:
                messagebox.showinfo('Клиент не выбран', 'Выберите компьютер-клиент в списке.', parent = self.root)
            return None
        return int(focus)

    
    def _selected_session(self, required = True):
        client_id = self._selected_client_id(required = required)
        if client_id is None:
            return None
        for session in self.server.online_sessions():
            if session.client_id == client_id:
                return session
        if required:
            client = self.db.get_client(client_id)
            messagebox.showwarning('Клиент не в сети', 'Компьютер «{}» сейчас не в сети.\nОпрос и управление доступны только для подключённых клиентов.'.format(client['hostname'] if client else '?'), parent = self.root)

    
    def _client_context_menu(self, event):
        iid = self.clients_tree.identify_row(event.y)
        if not iid:
            return None
        self.clients_tree.selection_set(iid)
        self.clients_tree.focus(iid)
        self.client_menu.tk_popup(event.x_root, event.y_root)

    
    def _show_client_details(self):
        focus = self.clients_tree.focus()
        if not focus:
            self.details_title.config(text = 'Клиент не выбран')
            self._set_text(self.details_text, 'Выберите компьютер в списке, чтобы увидеть сведения последнего опроса устройства.')
            return None
        client_id = int(focus)
        client = self.db.get_client(client_id)
        snapshot = self.db.latest_snapshot(client_id)
        if not client:
            return None
        status = STATUS_RUS.get(client['status'], client['status'])
        self.details_title.config(text = '{} • {} • {}'.format(client['hostname'], client['ip'] or '—', status))
        if snapshot:
            text = 'Данные опроса ({})\n\n'.format(snapshot['captured_at']) + format_snapshot(snapshot['info'])
        else:
            text = 'Клиент зарегистрирован ({}), но ещё не опрашивался.\nНажмите «Опросить выбранного» или дождитесь автоопроса.'.format(client['last_seen'])
        self._set_text(self.details_text, text)

    
    @staticmethod
    def _set_text(widget, text):
        widget.config(state = 'normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', text)
        widget.config(state = 'disabled')

    
    def _build_page_commands(self, page):
        panes = tk.Frame(page, bg = BG_APP)
        panes.pack(fill = 'both', expand = True)
        (left_card, left_inner) = self._card(panes, 'Результаты команд', buttons = [
            ('Копировать', self._copy_results)])
        left_card.pack(side = 'left', fill = 'both', expand = True)
        self.results_text = self._make_log_text(left_inner, height = 10)
        self.results_text.tag_configure('ok', foreground = GREEN)
        self.results_text.tag_configure('err', foreground = RED)
        self.results_text.pack(fill = 'both', expand = True)
        (right_card, right_inner) = self._card(panes, 'Процессы клиента')
        right_card.pack(side = 'left', fill = 'both', expand = True, padx = (12, 0))
        self.processes_label = tk.Label(right_inner, text = 'Список процессов не получен', bg = BG_CARD, fg = TEXT_DIM, font = self._f(9), anchor = 'w')
        self.processes_label.pack(fill = 'x', pady = (0, 6))
        proc_buttons = tk.Frame(right_inner, bg = BG_CARD)
        proc_buttons.pack(fill = 'x', pady = (0, 8))
        ttk.Button(proc_buttons, text = 'Получить список процессов', command = self.show_processes).pack(side = 'left')
        ttk.Button(proc_buttons, text = 'Завершить выбранный', command = self.kill_selected_process).pack(side = 'left', padx = (8, 0))
        proc_wrap = tk.Frame(right_inner, bg = BG_CARD)
        proc_wrap.pack(fill = 'both', expand = True)
        self.processes_tree = ttk.Treeview(proc_wrap, columns = ('pid', 'name', 'cpu', 'mem'), show = 'headings')
        for col, text, width, anchor in (('pid', 'PID', 70, 'e'), ('name', 'Процесс', 240, 'w'), ('cpu', 'ЦП, %', 80, 'e'), ('mem', 'ОЗУ, МБ', 95, 'e')):
            self.processes_tree.heading(col, text = text)
            self.processes_tree.column(col, width = width, anchor = anchor)
        proc_vsb = ttk.Scrollbar(proc_wrap, orient = 'vertical', command = self.processes_tree.yview)
        self.processes_tree.configure(yscrollcommand = proc_vsb.set)
        self.processes_tree.pack(side = 'left', fill = 'both', expand = True)
        proc_vsb.pack(side = 'right', fill = 'y')

    
    def _copy_results(self):
        text = self.results_text.get('1.0', 'end').strip()
        if not text:
            messagebox.showinfo('Копирование', 'Результаты пусты.', parent = self.root)
            return None
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        messagebox.showinfo('Копирование', 'Результаты скопированы в буфер обмена.', parent = self.root)

    
    def _build_page_logs(self, page):
        panes = tk.Frame(page, bg = BG_APP)
        panes.pack(fill = 'both', expand = True)
        (left_card, left_inner) = self._card(panes, 'Журнал событий', buttons = [
            ('Экспорт в CSV', self.export_log_csv),
            ('Очистить экран', self._clear_events_view)])
        left_card.pack(side = 'left', fill = 'both', expand = True)
        self.events_text = self._make_log_text(left_inner, height = 10)
        self.events_text.pack(fill = 'both', expand = True)
        (right_card, right_inner) = self._card(panes, 'История команд', buttons = [
            ('Обновить', self._refresh_history)])
        right_card.pack(side = 'left', fill = 'both', expand = True, padx = (12, 0))
        hist_wrap = tk.Frame(right_inner, bg = BG_CARD)
        hist_wrap.pack(fill = 'both', expand = True)
        self.history_tree = ttk.Treeview(hist_wrap, columns = ('time', 'client', 'action', 'admin', 'status'), show = 'headings')
        for col, text, width in (('time', 'Время', 130), ('client', 'Клиент', 130), ('action', 'Действие', 105), ('admin', 'Кто отправил', 110), ('status', 'Статус', 90)):
            self.history_tree.heading(col, text = text)
            self.history_tree.column(col, width = width, anchor = 'w')
        hist_vsb = ttk.Scrollbar(hist_wrap, orient = 'vertical', command = self.history_tree.yview)
        self.history_tree.configure(yscrollcommand = hist_vsb.set)
        self.history_tree.pack(side = 'left', fill = 'both', expand = True)
        hist_vsb.pack(side = 'right', fill = 'y')
        self._refresh_history()

    
    def _clear_events_view(self):
        self._set_text(self.events_text, '')

    
    def _log_append(self, payload):
        line = '[{}] [{}] {}\n'.format(payload.get('ts', now_str()), payload.get('level', 'INFO'), payload.get('message', ''))
        for widget in (self.events_text, self.overview_log):
            widget.config(state = 'normal')
            widget.insert('end', line, (payload.get('level', 'INFO'),))
            widget.see('end')
            widget.config(state = 'disabled')

    
    def _show_result(self, payload):
        action = payload.get('action')
        header = '[{}] {} — {} ({})\n'.format(now_str(), payload.get('client', '?'), self._action_title(action), payload.get('admin_login', ''))
        body = (payload.get('text') or '') + '\n\n'
        tag = 'ok' if payload.get('ok') else 'err'
        self.results_text.config(state = 'normal')
        self.results_text.insert('end', header, (tag,))
        self.results_text.insert('end', body)
        self.results_text.see('end')
        self.results_text.config(state = 'disabled')
        self.result_counter += 1
        if action == 'processes' and payload.get('ok'):
            data = payload.get('data') or { }
            self._fill_processes(payload.get('client', '?'), data.get('processes') or [])
        self._refresh_history()
        if self.current_page == 'overview':
            self._update_overview()
            return None

    
    @staticmethod
    def _action_title(action):
        for name, title, _ in COMMANDS_DOC:
            if name == action:
                return title
        return action

    
    def _fill_processes(self, client_label, processes):
        self.processes_label.config(text = 'Клиент «{}»: получено процессов — {}'.format(client_label, len(processes)))
        self.processes_tree.delete(*self.processes_tree.get_children())
        for proc in processes:
            self.processes_tree.insert('', 'end', values = (proc.get('pid'), proc.get('name'), proc.get('cpu'), proc.get('mem_mb')))

    
    def _refresh_history(self):
        self.history_tree.delete(*self.history_tree.get_children())
        for row in self.db.list_commands():
            self.history_tree.insert('', 'end', values = (row['created_at'], row['hostname'] or '?', row['action'], row['admin_login'] or '', row['status']))

    
    def _build_page_settings(self, page):
        canvas_wrap = tk.Frame(page, bg = BG_APP)
        canvas_wrap.pack(fill = 'both', expand = True)
        inner = tk.Frame(canvas_wrap, bg = BG_APP)
        inner.pack(fill = 'x')
        (poll_card, poll_inner) = self._card(inner, 'Опрос устройств')
        poll_card.pack(fill = 'x')
        tk.Label(poll_inner, text = 'Период автоматического опроса устройств всех подключённых клиентов (от 5 до 3600 секунд).', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w', wraplength = 760, justify = 'left').pack(fill = 'x', pady = (0, 8))
        poll_row = tk.Frame(poll_inner, bg = BG_CARD)
        poll_row.pack(fill = 'x')
        ttk.Label(poll_row, text = 'Интервал, с:', style = 'TLabel').pack(side = 'left')
        self.interval_spin = ttk.Spinbox(poll_row, from_ = 5, to = 3600, width = 7, font = self._f(10))
        self.interval_spin.set(self.server.poll_interval)
        self.interval_spin.pack(side = 'left', padx = (8, 8), ipady = 3)
        ttk.Button(poll_row, text = 'Применить', style = 'Accent.TButton', command = self._apply_interval).pack(side = 'left')
        (sec_card, sec_inner) = self._card(inner, 'Безопасность')
        sec_card.pack(fill = 'x', pady = (14, 0))
        tk.Label(sec_inner, text = 'Пароль агента используется клиентами при подключении к серверу; пароль администратора — для входа в консоль.', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w', wraplength = 760, justify = 'left').pack(fill = 'x', pady = (0, 8))
        sec_row = tk.Frame(sec_inner, bg = BG_CARD)
        sec_row.pack(fill = 'x')
        ttk.Button(sec_row, text = 'Пароль агента...', command = self.change_agent_password).pack(side = 'left')
        ttk.Button(sec_row, text = 'Пароль администратора...', command = self.change_admin_password).pack(side = 'left', padx = (8, 0))
        (srv_card, srv_inner) = self._card(inner, 'Сервер')
        srv_card.pack(fill = 'x', pady = (14, 0))
        info_rows = [
            ('Адрес прослушивания', '0.0.0.0:{}'.format(self.server.port)),
            ('База данных', DB_FILE),
            ('Каталог скриншотов', SCREENSHOT_DIR),
            ('Файл настроек', CONFIG_FILE)]
        for i, (name, value) in enumerate(info_rows):
            tk.Label(srv_inner, text = name, bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9)).grid(row = i, column = 0, sticky = 'w', pady = 2)
            tk.Label(srv_inner, text = value, bg = BG_CARD, fg = TEXT, font = self._f(9)).grid(row = i, column = 1, sticky = 'w', padx = (16, 0), pady = 2)
        srv_inner.columnconfigure(1, weight = 1)
        (demo_card, demo_inner) = self._card(inner, 'Демонстрация и отчёты')
        demo_card.pack(fill = 'x', pady = (14, 0))
        tk.Label(demo_inner, text = 'Демо-клиенты показывают работу консоли без реальной сети: четыре виртуальных компьютера офиса видны в списке, отвечают на опросы и команды (данные вымышленные, опасные действия имитируются). HTML-отчёт — сводка по всему парку компьютеров. Ярлык размещает значок программы с фирменной иконкой на рабочем столе (Windows).', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w', wraplength = 760, justify = 'left').pack(fill = 'x', pady = (0, 8))
        demo_row = tk.Frame(demo_inner, bg = BG_CARD)
        demo_row.pack(fill = 'x')
        ttk.Button(demo_row, text = 'Подключить демо-клиентов', style = 'Accent.TButton', command = self._start_demo_clients).pack(side = 'left')
        ttk.Button(demo_row, text = 'Отключить', command = self._stop_demo_clients).pack(side = 'left', padx = (8, 0))
        ttk.Button(demo_row, text = 'Отчёт по парку (HTML)...', command = self._build_park_report).pack(side = 'left', padx = (8, 0))
        ttk.Button(demo_row, text = 'Ярлык на рабочем столе', command = self._create_desktop_shortcut).pack(side = 'left', padx = (8, 0))
        (mob_card, mob_inner) = self._card(inner, 'Мобильная панель (iPhone / Android)')
        mob_card.pack(fill = 'x', pady = (14, 0))
        if self.api:
            mob_url = self.api.panel_url(self._lan_ip)
            mob_text = ('Управление компьютерами с телефона: откройте адрес в браузере (Safari) и войдите '
                        'под логином и паролем администратора. На iPhone: кнопка «Поделиться» → «На экран „Домой“» — '
                        'панель станет отдельным приложением. Работает в локальной сети, интернет не нужен.')
        else:
            mob_url = None
            mob_text = ('Мобильная панель выключена (сервер запущен с ключом --no-api). '
                        'Перезапустите сервер без этого ключа, чтобы включить панель.')
        tk.Label(mob_inner, text = mob_text, bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w', wraplength = 760, justify = 'left').pack(fill = 'x', pady = (0, 8))
        mob_row = tk.Frame(mob_inner, bg = BG_CARD)
        mob_row.pack(fill = 'x')
        if self.api:
            tk.Label(mob_row, text = mob_url, bg = BG_INPUT, fg = ACCENT, font = self._f(10, True), padx = 10, pady = 7).pack(side = 'left')
            ttk.Button(mob_row, text = 'Копировать адрес', command = (lambda : self._copy_text(mob_url, 'Адрес мобильной панели'))).pack(side = 'left', padx = (8, 0))
            ttk.Button(mob_row, text = 'Открыть в браузере', command = (lambda : self._open_url(mob_url))).pack(side = 'left', padx = (8, 0))
        (help_card, help_inner) = self._card(inner, 'Справка')
        help_card.pack(fill = 'x', pady = (14, 0))
        help_row = tk.Frame(help_inner, bg = BG_CARD)
        help_row.pack(fill = 'x')
        ttk.Button(help_row, text = 'Подключение клиента...', command = self.show_client_help).pack(side = 'left')
        ttk.Button(help_row, text = 'О программе...', command = self.show_about).pack(side = 'left', padx = (8, 0))

    
    def _apply_interval(self):
        
        try:
            value = int(self.interval_spin.get())
        except ValueError:
            messagebox.showwarning('Настройки', 'Введите целое число секунд.', parent = self.root)
            return None

        if not 5 <= value <= 3600:
            messagebox.showwarning('Настройки', 'Интервал должен быть от 5 до 3600 секунд.', parent = self.root)
            return None
        self.server.poll_interval = value
        cfg = load_config()
        cfg['interval'] = value
        save_config(cfg)
        self.log_event('INFO', 'настройки', 'Интервал автоопроса изменён на {} с'.format(value))
        self._update_overview()

    
    def _build_menu(self):
        menubar = tk.Menu(self.root, bg = BG_SIDEBAR, fg = TEXT, bd = 0, relief = 'flat', activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        settings_menu = tk.Menu(menubar, tearoff = 0, bg = BG_CARD2, fg = TEXT, activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        settings_menu.add_command(label = 'Настройки (страница)', command = (lambda : self._show_page('settings')))
        settings_menu.add_command(label = 'Мобильная панель в браузере...', command = self.open_web_panel)
        settings_menu.add_separator()
        settings_menu.add_command(label = 'Выход', command = self._on_close)
        menubar.add_cascade(label = 'Файл', menu = settings_menu)
        actions_menu = tk.Menu(menubar, tearoff = 0, bg = BG_CARD2, fg = TEXT, activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        actions_menu.add_command(label = 'Опросить всех', command = self.poll_all)
        actions_menu.add_command(label = 'Опросить выбранного', command = self.poll_selected)
        actions_menu.add_separator()
        actions_menu.add_command(label = 'Информация о системе', command = self.show_sysinfo)
        actions_menu.add_command(label = 'Список процессов', command = self.show_processes)
        actions_menu.add_command(label = 'Выполнить команду...', command = self.exec_command)
        actions_menu.add_command(label = 'Сообщение...', command = self.send_message)
        actions_menu.add_command(label = 'Сообщение всем...', command = self.send_message_all)
        actions_menu.add_command(label = 'Скриншот', command = self.take_screenshot)
        actions_menu.add_separator()
        actions_menu.add_command(label = 'Блокировка', command = self.lock_client)
        actions_menu.add_command(label = 'Перезагрузка', command = self.reboot_client)
        actions_menu.add_command(label = 'Выключение', command = self.shutdown_client)
        actions_menu.add_command(label = 'Завершить процесс...', command = self.kill_process_dialog)
        menubar.add_cascade(label = 'Управление', menu = actions_menu)
        help_menu = tk.Menu(menubar, tearoff = 0, bg = BG_CARD2, fg = TEXT, activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        help_menu.add_command(label = 'Подключение клиента...', command = self.show_client_help)
        help_menu.add_command(label = 'О программе...', command = self.show_about)
        menubar.add_cascade(label = 'Справка', menu = help_menu)
        self.root.config(menu = menubar)

    
    def _run(self, action, args = None, confirm_title = None, confirm_text = None):
        session = self._selected_session()
        if session is None:
            return None
        if confirm_title and not messagebox.askyesno(confirm_title, confirm_text, parent = self.root):
            return None
        
        try:
            self.server.send_command(session, action, args, admin_login = 'консоль')
        except Exception as exc:
            messagebox.showerror('Ошибка', 'Не удалось отправить команду: {}'.format(exc), parent = self.root)
            return None


    
    def poll_all(self):
        
        try:
            self.server.poll_all(admin_login = 'консоль')
        except Exception as exc:
            messagebox.showerror('Ошибка', str(exc), parent = self.root)
            return None


    
    def poll_selected(self):
        self._run('sysinfo')

    
    def show_sysinfo(self):
        self._run('sysinfo')

    
    def show_processes(self):
        self._run('processes')

    
    def _ask_command(self, client_label):
        dialog = tk.Toplevel(self.root)
        dialog.title('Выполнить команду')
        dialog.resizable(False, False)
        dialog.configure(bg = BG_APP)
        card = tk.Frame(dialog, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        card.pack(fill = 'both', expand = True, padx = 18, pady = 18)
        tk.Label(card, text = 'Команда для «{}»'.format(client_label), bg = BG_CARD, fg = TEXT, font = self._f(11, True), anchor = 'w').pack(fill = 'x', padx = 22, pady = (18, 4))
        tk.Label(card, text = 'Будет выполнена в оболочке клиента; вывод команды вернётся в раздел «Управление».', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w').pack(fill = 'x', padx = 22, pady = (0, 10))
        combo = ttk.Combobox(card, values = list(reversed(self.exec_history[-10:])), font = self._f(11))
        combo.pack(fill = 'x', padx = 22, ipady = 4)
        combo.focus_set()
        result = {
            'value': None }
        
        def confirm():
            value = combo.get().strip()
            if not value:
                return None
            result['value'] = value
            self.exec_history.append(value)
            dialog.destroy()

        buttons = tk.Frame(card, bg = BG_CARD)
        buttons.pack(fill = 'x', padx = 22, pady = (12, 20))
        tk.Button(buttons, text = 'Выполнить', command = confirm, relief = 'flat', bg = ACCENT, fg = ON_ACCENT, activebackground = ACCENT_DIM, cursor = 'hand2', borderwidth = 0, font = self._f(11, True), padx = 20, pady = 7).pack(side = 'left')
        tk.Button(buttons, text = 'Отмена', command = dialog.destroy, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, activebackground = BG_HOVER, cursor = 'hand2', borderwidth = 0, font = self._f(11), padx = 20, pady = 7).pack(side = 'left', padx = (10, 0))
        dialog.bind('<Return>', (lambda event: confirm()))
        dialog.grab_set()
        self.root.wait_window(dialog)
        return result['value']

    
    def exec_command(self):
        session = self._selected_session()
        if session is None:
            return None
        command = self._ask_command(session.label())
        if command:
            self._run('exec', {
                'command': command })
            return None

    
    def send_message(self):
        session = self._selected_session()
        if session is None:
            return None
        dialog = MessageDialog(self.root, session.label())
        self.root.wait_window(dialog.top)
        if dialog.result:
            self._run('message', dialog.result)
            return None

    
    def send_message_all(self):
        sessions = self.server.online_sessions()
        if not sessions:
            messagebox.showinfo('Сообщение всем', 'Нет подключённых клиентов.', parent = self.root)
            return None
        dialog = MessageDialog(self.root, 'всех клиентов ({} шт.)'.format(len(sessions)))
        self.root.wait_window(dialog.top)
        if dialog.result:
            self.server.send_to_all('message', dialog.result, admin_login = 'консоль')
            self.log_event('INFO', 'команда', 'Сообщение отправлено {} клиентам'.format(len(sessions)))
            return None

    
    def take_screenshot(self):
        self._run('screenshot')

    
    def lock_client(self):
        self._run('lock', confirm_title = 'Блокировка', confirm_text = 'Заблокировать рабочий стол выбранного компьютера?')

    
    def reboot_client(self):
        self._run('reboot', confirm_title = 'Перезагрузка', confirm_text = 'Вы действительно хотите перезагрузить выбранный компьютер?')

    
    def shutdown_client(self):
        self._run('shutdown', confirm_title = 'Выключение', confirm_text = 'Вы действительно хотите ВЫКЛЮЧИТЬ выбранный компьютер?')

    
    def kill_process_dialog(self):
        pid = simpledialog.askinteger('Завершить процесс', 'Введите PID процесса, который нужно завершить\n(список PID — в разделе «Управление»):', parent = self.root, minvalue = 1)
        if pid:
            self._run('kill', {
                'pid': pid }, confirm_title = 'Завершение процесса', confirm_text = 'Принудительно завершить процесс с PID {}?'.format(pid))
            return None

    
    def kill_selected_process(self):
        focus = self.processes_tree.focus()
        if not focus:
            messagebox.showinfo('Процесс не выбран', 'Получите список процессов и выберите строку.', parent = self.root)
            return None
        values = self.processes_tree.item(focus, 'values')
        pid = int(values[0])
        self._run('kill', {
            'pid': pid }, confirm_title = 'Завершение процесса', confirm_text = 'Принудительно завершить процесс «{}» (PID {})?'.format(values[1], pid))

    
    def change_agent_password(self):
        value = simpledialog.askstring('Пароль агента', 'Новый пароль агента (клиенты используют его при подключении):', parent = self.root, show = '*')
        if value:
            self.server.agent_password = value
            cfg = load_config()
            cfg['password'] = value
            save_config(cfg)
            self.log_event('INFO', 'настройки', 'Пароль агента изменён')
            messagebox.showinfo('Пароль агента', 'Пароль сохранён. Действует для новых подключений клиентов.', parent = self.root)
            return None

    
    def change_admin_password(self):
        old = simpledialog.askstring('Смена пароля администратора', 'Текущий пароль:', parent = self.root, show = '*')
        if old is None:
            return None
        if not self.db.verify_admin(self.admin_login, old):
            messagebox.showerror('Смена пароля', 'Текущий пароль указан неверно.', parent = self.root)
            return None
        new = simpledialog.askstring('Смена пароля администратора', 'Новый пароль (не менее 4 символов):', parent = self.root, show = '*')
        if not new or len(new) < 4:
            messagebox.showwarning('Смена пароля', 'Пароль не изменён: слишком короткий.', parent = self.root)
            return None
        self.db.set_admin_password(self.admin_login, new)
        self.log_event('INFO', 'настройки', 'Пароль администратора изменён')
        messagebox.showinfo('Смена пароля', 'Пароль администратора обновлён.', parent = self.root)

    
    def export_clients_csv(self):
        rows = self.db.list_clients()
        if not rows:
            messagebox.showinfo('Экспорт', 'Список клиентов пуст.', parent = self.root)
            return None
        path = filedialog.asksaveasfilename(title = 'Сохранить список клиентов', defaultextension = '.csv', filetypes = [
            ('CSV файлы', '*.csv')], initialfile = 'clients.csv', parent = self.root)
        if not path:
            return None
        self._export_rows_csv(path, [
            ('hostname', 'Компьютер'),
            ('username', 'Пользователь'),
            ('ip', 'IP'),
            ('os_name', 'ОС'),
            ('os_release', 'Версия ОС'),
            ('machine', 'Архитектура'),
            ('cpu_model', 'Процессор'),
            ('cpu_count', 'Ядер'),
            ('ram_total_mb', 'ОЗУ МБ'),
            ('status', 'Состояние'),
            ('first_seen', 'Первое подключение'),
            ('last_seen', 'Последний контакт')], rows)
        self.log_event('INFO', 'экспорт', 'Список клиентов сохранён: {}'.format(path))

    
    def export_log_csv(self):
        rows = self.db.list_events()
        if not rows:
            messagebox.showinfo('Экспорт', 'Журнал пуст.', parent = self.root)
            return None
        path = filedialog.asksaveasfilename(title = 'Сохранить журнал событий', defaultextension = '.csv', filetypes = [
            ('CSV файлы', '*.csv')], initialfile = 'events.csv', parent = self.root)
        if not path:
            return None
        self._export_rows_csv(path, [
            ('ts', 'Время'),
            ('level', 'Уровень'),
            ('source', 'Источник'),
            ('message', 'Сообщение')], rows)
        self.log_event('INFO', 'экспорт', 'Журнал событий сохранён: {}'.format(path))

    
    @staticmethod
    def _export_rows_csv(path, columns, rows):
        import csv
        with open(path, 'w', newline = '', encoding = 'utf-8-sig') as f:
            writer = csv.writer(f, delimiter = ';')
            writer.writerow([title for _, title in columns])
            for row in rows:
                writer.writerow([('' if row.get(key) is None else str(row.get(key))) for key, _ in columns])

    
    def show_client_help(self):
        messagebox.showinfo('Подключение компьютера-клиента', '1. Скопируйте файл lan_admin.py на клиентский компьютер.\n2. Установите Python 3.8+ (при установке отметьте Add to PATH).\n3. Запустите на клиенте команду:\n\n   python lan_admin.py --client --host <IP этого сервера>\n        --port {} --password <пароль агента>\n\n4. Клиент появится в списке и начнёт отвечать на опрос.\n\nАдрес этого сервера в локальной сети: {}'.format(self.server.port, self._server_lan_ip()), parent = self.root)

    
    def _server_lan_ip(self):
        
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(('8.8.8.8', 80))
            ip = sock.getsockname()[0]
            sock.close()
            return ip
        except Exception:
            return socket.gethostbyname(socket.gethostname())


    
    def show_about(self):
        '''Окно «О программе» с фирменной иконкой.'''
        win = tk.Toplevel(self.root)
        win.title('О программе')
        win.configure(bg = BG_CARD)
        win.resizable(False, False)
        win.transient(self.root)
        body = tk.Frame(win, bg = BG_CARD, padx = 30, pady = 22)
        body.pack(fill = 'both', expand = True)
        
        try:
            logo = tk.PhotoImage(master = win, data = ICON_PNG_B64)
            win._la_logo = logo
            tk.Label(body, image = logo, bg = BG_CARD).pack()
        except Exception:
            pass
        

        tk.Label(body, text = '{} {}'.format(APP_NAME, APP_VERSION), bg = BG_CARD, fg = TEXT, font = self._f(16, True)).pack(pady = (10, 4))
        tk.Label(body, text = 'Программа администрирования локальной сети: опрос устройств компьютеров-клиентов и управление ими с компьютера-сервера.', wraplength = 340, justify = 'center', bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9)).pack()
        tk.Label(body, text = 'Один файл для сервера и клиентов: Python 3 + Tkinter + SQLite.\nВ версии 1.1: исправлены сетевые циклы агента и сервера,\nдобавлена мобильная веб-панель для телефона (iPhone/Android).', wraplength = 340, justify = 'center', bg = BG_CARD, fg = TEXT_DIM, font = self._f(8)).pack(pady = (6, 0))
        ttk.Button(body, text = 'Закрыть', command = win.destroy).pack(pady = (16, 0))
        win.grab_set()
        win.update_idletasks()
        win.geometry('+{}+{}'.format(self.root.winfo_rootx() + 180, self.root.winfo_rooty() + 120))

    
    def _start_demo_clients(self):
        '''Подключение четырёх демонстрационных клиентов (без реальной сети).'''
        if self.demo_agents:
            messagebox.showinfo('Демо-режим', 'Демо-клиенты уже подключены ({} шт.).'.format(len(self.demo_agents)), parent = self.root)
            return None
        made = []
        for persona in DEMO_PERSONAS:
            agent = DemoAgent('127.0.0.1', self.server.port, self.server.agent_password, persona, log_cb = (lambda m: None), message_cb = (lambda t, x: None), status_cb = (lambda s: None))
            agent.start()
            made.append(agent)
        self.demo_agents = made
        self.log_event('INFO', 'демо', 'Подключены демонстрационные клиенты: {}'.format(', '.join(( p['hostname'] for p in DEMO_PERSONAS ))))
        self._refresh_clients()
        messagebox.showinfo('Демо-режим', 'Подключено демо-клиентов: {}.\n\nОни появились на страницах «Обзор» и «Клиенты», отвечают на опросы и команды как настоящие компьютеры (данные вымышленные).'.format(len(made)), parent = self.root)

    
    def _stop_demo_clients(self):
        if not self.demo_agents:
            messagebox.showinfo('Демо-режим', 'Демо-клиенты не подключены.', parent = self.root)
            return None
        for agent in self.demo_agents:
            
            try:
                agent.stop()
            except Exception:
                pass

        self.demo_agents = []
        self.log_event('INFO', 'демо', 'Демонстрационные клиенты отключены.')
        self._refresh_clients()
        messagebox.showinfo('Демо-режим', 'Демо-клиенты отключены.', parent = self.root)

    
    def _build_park_report(self):
        '''Сводный HTML-отчёт по всем компьютерам парка; открывается в браузере.'''
        clients = self.db.list_clients()
        online = sum(( 1 for c in clients if c['status'] == 'online' ))
        rows_html = []
        for i, c in enumerate(clients, start = 1):
            snap = self.db.latest_snapshot(c['id']) or { }
            info = snap.get('info') or { }
            os_txt = ' '.join((x for x in (c.get('os_name'), c.get('os_release')) if x)) or 'н/д'
            cpu_txt = c.get('cpu_model') or 'н/д'
            cores = c.get('cpu_count')
            if cores:
                cpu_txt += ' ({} ядер/потоков)'.format(cores)
            ram_total = info.get('ram_total_mb') or c.get('ram_total_mb')
            ram_free = info.get('ram_free_mb')
            ram_txt = '{:.1f} ГБ'.format(ram_total / 1024) if ram_total else 'н/д'
            if ram_total and ram_free:
                ram_txt += ', свободно {:.1f} ГБ'.format(ram_free / 1024)
            disks = info.get('disks') or []
            disk_txt = '; '.join(( '{} — свободно {} из {} ГБ'.format(str(d.get('mount', '')).rstrip('\\/') or '?', d.get('free_gb'), d.get('total_gb')) for d in disks[:3] )) or 'н/д'
            uptime = info.get('uptime_h')
            uptime_txt = '{:.1f} ч'.format(uptime) if uptime else 'н/д'
            ip = c.get('ip') or 'н/д'
            status = c.get('status') or 'offline'
            status_txt = STATUS_RUS.get(status, status)
            status_color = GREEN if status == 'online' else '#9AA0A9'
            snap_time = snap.get('captured_at') or c.get('last_seen') or ''
            rows_html.append("<tr><td>{}</td><td><b>{}</b></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td><span class='st' style='color:{}'>● {}</span></td><td class='dim'>{}</td></tr>".format(i, _html_escape(c.get('hostname') or '?'), _html_escape(c.get('username') or '?'), _html_escape(str(ip)), _html_escape(os_txt), _html_escape(cpu_txt), _html_escape(ram_txt), _html_escape(disk_txt), uptime_txt, status_color, status_txt, _html_escape(str(snap_time))))
        now = datetime.now()
        counters = "<div class='cards'><div class='card'><div class='num'>{}</div><div class='cap'>Компьютеров в парке</div></div><div class='card'><div class='num' style='color:#16A34A'>{}</div><div class='cap'>В сети</div></div><div class='card'><div class='num' style='color:#9AA0A9'>{}</div><div class='cap'>Не в сети</div></div><div class='card'><div class='num'>{}</div><div class='cap'>Опрошено со снимками</div></div></div>".format(len(clients), online, len(clients) - online, sum(( 1 for c in clients if self.db.latest_snapshot(c['id']) )))
        logo_uri = 'data:image/png;base64,' + ICON_PNG_B64
        css = "body{font-family:'Segoe UI',Verdana,sans-serif;background:#E9EAEE;color:#17181C;margin:0;padding:32px 18px}.wrap{max-width:1080px;margin:0 auto}.head{background:#FFFFFF;border-radius:18px;padding:26px 30px;display:flex;align-items:center;gap:18px;box-shadow:0 1px 3px rgba(20,21,25,.08)}.head img{width:56px;height:56px}h1{font-size:22px;margin:0}.sub{color:#6E747E;font-size:13px;margin-top:4px}.cards{display:flex;gap:14px;margin:18px 0}.card{flex:1;background:#FFFFFF;border-radius:14px;padding:16px 18px;box-shadow:0 1px 3px rgba(20,21,25,.08)}.num{font-size:26px;font-weight:700}.cap{color:#6E747E;font-size:12px;margin-top:4px}.tblwrap{background:#FFFFFF;border-radius:14px;padding:10px 14px;box-shadow:0 1px 3px rgba(20,21,25,.08);overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:12.5px}th{text-align:left;color:#6E747E;font-weight:600;padding:10px 8px;border-bottom:1px solid #E3E5EA;white-space:nowrap}td{padding:9px 8px;border-bottom:1px solid #F0F1F4;vertical-align:top}tr:hover td{background:#F7F8FA}.st{font-weight:600;white-space:nowrap}.dim{color:#9AA0A9;white-space:nowrap}.foot{color:#9AA0A9;font-size:11.5px;text-align:center;margin:16px 0 6px}"
        head = "<h1>LAN Admin {} — сводный отчёт по парку компьютеров</h1><div class='sub'>Сформирован {} · сервер 0.0.0.0:{} · интервал опроса {} с</div>".format(APP_VERSION, now.strftime('%d.%m.%Y %H:%M'), self.server.port, self.server.poll_interval)
        body_rows = ''.join(rows_html) or "<tr><td colspan='11' style='color:#9AA0A9'>Пока нет ни одного клиента — подключите компьютеры или используйте демо-клиентов.</td></tr>"
        footer = "<div class='foot'>LAN Admin {} · отчёт сформирован автоматически, страница не содержит внешних ссылок и зависимостей</div>".format(APP_VERSION)
        html = "<!DOCTYPE html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>LAN Admin — сводный отчёт по парку</title><style>" + css + "</style></head><body><div class='wrap'><div class='head'><img src='" + logo_uri + "' alt='LAN Admin'><div>" + head + '</div></div>' + counters + "<div class='tblwrap'><table><thead><tr><th>№</th><th>Компьютер</th><th>Пользователь</th><th>IP</th><th>ОС</th><th>Процессор</th><th>ОЗУ</th><th>Диски</th><th>Аптайм</th><th>Статус</th><th>Снимок от</th></tr></thead><tbody>" + body_rows + '</tbody></table></div>' + footer + '</div></body></html>'
        reports_dir = os.path.join(PROGRAM_DIR, 'reports')
        os.makedirs(reports_dir, exist_ok = True)
        path = os.path.join(reports_dir, 'LAN_Admin_отчёт_{}.html'.format(now.strftime('%Y%m%d_%H%M')))
        with open(path, 'w', encoding = 'utf-8') as fh:
            fh.write(html)
        self.log_event('INFO', 'отчёт', 'Сформирован сводный отчёт: {}'.format(path))
        opened = False
        
        try:
            if IS_WINDOWS:
                os.startfile(path)
                opened = True
            elif platform.system() == 'Darwin':
                subprocess.run([
                    'open',
                    path], check = False)
                opened = True
            else:
                subprocess.run([
                    'xdg-open',
                    path], check = False)
                opened = True
        except Exception:
            opened = False
        

        messagebox.showinfo('Отчёт по парку', 'Отчёт сохранён:\n{}\n\n{}'.format(path, 'Открыт в браузере.' if opened else 'Откройте файл в браузере вручную.'), parent = self.root)

    
    def _create_desktop_shortcut(self):
        '''Создание ярлыка «LAN Admin» на рабочем столе Windows с фирменной иконкой.'''
        if not IS_WINDOWS:
            messagebox.showinfo('Ярлык', 'Автосоздание ярлыка работает в Windows. В Linux/macOS создайте ярлык средствами системы на файл lan_admin.pyw.', parent = self.root)
            return None
        ico = extract_app_ico()
        target = os.path.abspath(sys.executable) if getattr(sys, 'frozen', False) else os.path.abspath(__file__)
        desktop = os.path.join(os.environ.get('USERPROFILE', ''), 'Desktop')
        if not os.path.isdir(desktop):
            desktop = os.path.join(os.environ.get('USERPROFILE', ''), 'Рабочий стол')
        lnk = os.path.join(desktop, 'LAN Admin.lnk')
        script = "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut('{lnk}'); $lnk.TargetPath = '{target}'; $lnk.WorkingDirectory = '{workdir}'; $lnk.IconLocation = '{ico}'; $lnk.Description = 'LAN Admin — администрирование локальной сети'; $lnk.Save()".format(lnk = lnk, target = target, workdir = os.path.dirname(target), ico = ico or '')
        
        try:
            proc = subprocess.run([
                'powershell',
                '-NoProfile',
                '-ExecutionPolicy',
                'Bypass',
                '-Command',
                script], capture_output = True, timeout = 40)
            ok = proc.returncode == 0 and os.path.exists(lnk)
        except Exception:
            ok = False
        

        if ok:
            self.log_event('INFO', 'ярлык', 'Создан ярлык: {}'.format(lnk))
            messagebox.showinfo('Ярлык', 'Ярлык «LAN Admin» создан на рабочем столе:\n{}\n\nЗначок ярлыка — фирменная иконка программы.'.format(lnk), parent = self.root)
            return None
        messagebox.showwarning('Ярлык', 'Не удалось создать ярлык автоматически.\nСоздайте его вручную: правый клик по рабочему столу → «Создать ярлык» → объект: lan_admin.pyw → значок: lan_admin.ico (файл создан рядом с программой).', parent = self.root)

    
    def log_event(self, level, source, message):
        self.server.log_event(level, source, message)

    
    def _open_url(self, url):
        '''Открытие адреса в браузере по умолчанию.'''
        try:
            if IS_WINDOWS:
                os.startfile(url)
            else:
                webbrowser.open(url)
        except Exception:
            messagebox.showinfo('Мобильная панель', 'Откройте в браузере: {}'.format(url), parent = self.root)

    def _copy_text(self, value, caption):
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        messagebox.showinfo(caption, 'Скопировано в буфер обмена:\n{}'.format(value), parent = self.root)

    def open_web_panel(self):
        '''Открыть мобильную панель в браузере на этом компьютере.'''
        if not self.api:
            messagebox.showinfo('Мобильная панель', 'Мобильная панель выключена (сервер запущен с ключом --no-api).\nПерезапустите сервер без этого ключа, чтобы включить панель.', parent = self.root)
            return
        self._open_url(self.api.panel_url(self._lan_ip))

    def _update_statusbar(self):
        if not self.root.winfo_exists():
            return None
        online = len(self.server.online_sessions())
        total = len(self.db.list_clients())
        extra = ''
        if self.api:
            extra = '   •   панель: {}'.format(self.api.panel_url(self._lan_ip))
        self.statusbar.config(text = 'Сервер 0.0.0.0:{}   •   в сети {} из {}   •   интервал опроса {} с{}   •   LAN Admin {}'.format(self.server.port, online, total, self.server.poll_interval, extra, APP_VERSION))
        self.root.after(2000, self._update_statusbar)


import tkinter.font as tkfont

class Agent:
    '''Сетевая часть агента: подключение к серверу, регистрация, выполнение команд.'''
    
    def __init__(self, host, port, password, log_cb = None, message_cb = None, status_cb = None):
        self.host = host
        self.port = port
        self.password = password
        self.log_cb = log_cb or (lambda msg: None)
        self.message_cb = message_cb or (lambda title, text: print('[сообщение с сервера] {}: {}'.format(title, text)))
        self.status_cb = status_cb or (lambda state: None)
        self.stop_event = threading.Event()
        self.sock = None
        self.send_lock = threading.Lock()
        self.connected = False

    
    def send(self, obj):
        send_json(self.sock, obj, send_lock = self.send_lock)

    
    def start(self):
        threading.Thread(target = self.run_forever, daemon = True, name = 'agent-main').start()

    
    def stop(self):
        self.stop_event.set()
        
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass


    
    def ping(self):
        '''Проверка связи с сервером (контрольный сигнал). При неудаче
        соединение закрывается — основной цикл переподключится.'''
        
        try:
            self.send({
                'type': 'heartbeat',
                'ts': now_str() })
        except Exception:
            self.connected = False
            
            try:
                if self.sock:
                    self.sock.close()
            except Exception:
                pass
            

            return False

        return True

    
    def run_forever(self):
        '''Цикл: подключение → регистрация → приём команд. При обрыве —
        автоматическое переподключение каждые 5 секунд.'''
        while not self.stop_event.is_set():
            self.connected = False
            self.status_cb('connecting')
            
            try:
                self.sock = socket.create_connection((self.host, self.port), timeout = 8)
                self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock.settimeout(RECV_TIMEOUT)
                reader = LineReader(self.sock)
                self.send({
                    'type': 'register',
                    'secret': self.password,
                    'info': self.register_info() })
                resp = reader.read_json(timeout = 10)
                if resp.get('type') != 'welcome':
                    self.log_cb('Сервер отклонил подключение: {}'.format(resp.get('reason', 'причина не указана')))
                    self.sock.close()
                    self.status_cb('denied')
                    if self.stop_event.wait(20):
                        break
                    continue
                self.connected = True
                self.status_cb('online')
                self.log_cb('Подключён к серверу {}:{}'.format(self.host, self.port))
                threading.Thread(target = self._heartbeat_loop, args = (reader,), daemon = True, name = 'agent-heartbeat').start()
                self._command_loop(reader)
            except Exception as exc:
                self.connected = False
                self.status_cb('offline')
                self.log_cb('Нет связи с сервером {}: {}. Повторная попытка через 5 с...'.format(self.host, exc))
            
            if self.stop_event.wait(5):
                break

    
    def _heartbeat_loop(self, reader_unused):
        '''Контрольные сигналы «живого» соединения каждые 5 секунд.'''
        while not self.stop_event.is_set():
            try:
                self.send({
                    'type': 'heartbeat',
                    'ts': now_str() })
            except Exception:
                self.connected = False
                return
            if self.stop_event.wait(HEARTBEAT_INTERVAL):
                return

    
    def _command_loop(self, reader):
        while not self.stop_event.is_set():
            try:
                obj = reader.read_json(timeout = RECV_TIMEOUT)
            except socket.timeout:
                continue
            except Exception:
                self.connected = False
                self.status_cb('offline')
                self.log_cb('Соединение с сервером разорвано')
                return
            if obj.get('type') == 'cmd':
                threading.Thread(target = self._execute_command, args = (obj,), daemon = True).start()

    
    def _execute_command(self, obj):
        action = obj.get('action', '?')
        args = obj.get('args') or { }
        cmd_id = obj.get('id')
        self.log_cb('Получена команда: {}'.format(self._action_title(action)))
        
        try:
            data = self._dispatch(action, args)
            self.send({
                'type': 'result',
                'id': cmd_id,
                'ok': True,
                'data': data })
            self.log_cb('Команда «{}» выполнена'.format(self._action_title(action)))
        except Exception as exc:
            self.send({
                'type': 'result',
                'id': cmd_id,
                'ok': False,
                'error': str(exc) or exc.__class__.__name__ })
            self.log_cb('Ошибка выполнения «{}»: {}'.format(action, exc))
            return None


    
    @staticmethod
    def _action_title(action):
        for name, title, _ in COMMANDS_DOC:
            if name == action:
                return title
        return action

    
    def register_info(self):
        '''Сведения, отправляемые при регистрации (переопределяется в демо-агенте).'''
        return collect_sysinfo()

    
    def _dispatch(self, action, args):
        if action == 'sysinfo':
            return collect_sysinfo()
        if action == 'processes':
            return {
                'processes': list_processes() }
        if action == 'kill':
            kill_process(int(args.get('pid')))
            return {
                'killed': args.get('pid') }
        if action == 'exec':
            command = (args.get('command') or '').strip()
            if not command:
                raise RuntimeError('пустая команда')
            return run_shell(command)
        if action == 'message':
            self.message_cb(args.get('title') or 'Сообщение', args.get('text') or '')
            return {
                'shown': True }
        if action == 'screenshot':
            return take_screenshot()
        if action == 'lock':
            return lock_workstation()
        if action == 'reboot':
            return power_action('reboot')
        if action == 'shutdown':
            return power_action('shutdown')
        raise RuntimeError('неизвестная команда: {}'.format(action))


DEMO_PERSONAS = [
    {
        'hostname': 'BUH-01',
        'username': 'anna.s',
        'os_name': 'Windows',
        'os_release': '11 Pro 23H2',
        'os_version': '10.0.22631',
        'machine': 'AMD64',
        'cpu_model': 'Intel Core i5-12400',
        'cpu_count': 12,
        'ram_total_mb': 16384,
        'ram_free_mb': 9240,
        'uptime_h': 26.5,
        'python': '3.12.4',
        'disks': [
            {
                'mount': 'C:\\',
                'total_gb': 476.0,
                'free_gb': 312.0 },
            {
                'mount': 'D:\\',
                'total_gb': 931.0,
                'free_gb': 878.0 }],
        'network': [
            {
                'name': 'Ethernet',
                'ip': '192.168.1.101' }] },
    {
        'hostname': 'SKLAD-02',
        'username': 'pavel.k',
        'os_name': 'Windows',
        'os_release': '10 Pro 22H2',
        'os_version': '10.0.19045',
        'machine': 'AMD64',
        'cpu_model': 'Intel Core i3-9100',
        'cpu_count': 8,
        'ram_total_mb': 8192,
        'ram_free_mb': 3120,
        'uptime_h': 58.2,
        'python': '3.12.4',
        'disks': [
            {
                'mount': 'C:\\',
                'total_gb': 236.0,
                'free_gb': 151.0 }],
        'network': [
            {
                'name': 'Ethernet',
                'ip': '192.168.1.102' }] },
    {
        'hostname': 'DIRECTOR-PC',
        'username': 'irina.v',
        'os_name': 'Windows',
        'os_release': '11 Pro 24H2',
        'os_version': '10.0.26100',
        'machine': 'AMD64',
        'cpu_model': 'AMD Ryzen 5 5600',
        'cpu_count': 12,
        'ram_total_mb': 32768,
        'ram_free_mb': 21800,
        'uptime_h': 8.4,
        'python': '3.12.4',
        'disks': [
            {
                'mount': 'C:\\',
                'total_gb': 953.0,
                'free_gb': 704.0 },
            {
                'mount': 'D:\\',
                'total_gb': 1863.0,
                'free_gb': 1450.0 }],
        'network': [
            {
                'name': 'Ethernet',
                'ip': '192.168.1.103' }] },
    {
        'hostname': 'IT-DEPT-05',
        'username': 'oleg.m',
        'os_name': 'Linux',
        'os_release': 'Ubuntu 24.04 LTS',
        'os_version': '#1 SMP',
        'machine': 'x86_64',
        'cpu_model': 'AMD Ryzen 7 5800H',
        'cpu_count': 16,
        'ram_total_mb': 32768,
        'ram_free_mb': 12900,
        'uptime_h': 121.7,
        'python': '3.12.3',
        'disks': [
            {
                'mount': '/',
                'total_gb': 982.0,
                'free_gb': 540.0 },
            {
                'mount': '/data',
                'total_gb': 3845.0,
                'free_gb': 2975.0 }],
        'network': [
            {
                'name': 'eth0',
                'ip': '192.168.1.105' }] }]
DEMO_PROCESSES = [
    {
        'pid': 412,
        'name': 'explorer.exe',
        'cpu': 1.2,
        'mem_mb': 148.0 },
    {
        'pid': 892,
        'name': 'chrome.exe',
        'cpu': 6.8,
        'mem_mb': 512.0 },
    {
        'pid': 1044,
        'name': '1cv8.exe',
        'cpu': 4.1,
        'mem_mb': 384.0 },
    {
        'pid': 1188,
        'name': 'EXCEL.EXE',
        'cpu': 2.6,
        'mem_mb': 266.0 },
    {
        'pid': 1332,
        'name': 'OUTLOOK.EXE',
        'cpu': 0.9,
        'mem_mb': 194.0 },
    {
        'pid': 1580,
        'name': 'Teams.exe',
        'cpu': 3.3,
        'mem_mb': 428.0 },
    {
        'pid': 1712,
        'name': 'svchost.exe',
        'cpu': 0.4,
        'mem_mb': 66.0 },
    {
        'pid': 2044,
        'name': 'python.exe',
        'cpu': 0.7,
        'mem_mb': 42.0 },
    {
        'pid': 2216,
        'name': '1cv8c.exe',
        'cpu': 2.2,
        'mem_mb': 310.0 },
    {
        'pid': 2388,
        'name': 'notepad.exe',
        'cpu': 0.1,
        'mem_mb': 18.0 },
    {
        'pid': 2500,
        'name': 'System',
        'cpu': 0.6,
        'mem_mb': 92.0 },
    {
        'pid': 2604,
        'name': 'winlogon.exe',
        'cpu': 0.2,
        'mem_mb': 24.0 }]

def demo_desktop_png():
    '''PNG-картинка «рабочего стола» демо-клиента, рисуется без Pillow
    (чистый Python: сборка PNG из прямоугольников и zlib).'''
    import struct
    import zlib
    (width, height) = (800, 500)
    desktop = (43, 52, 64)
    taskbar = (20, 21, 25)
    win_bg = (242, 244, 247)
    win_title = (31, 39, 51)
    dark = (20, 21, 25)
    line = (223, 227, 233)
    rects = [
        (0, 0, width, height, desktop),
        (60, 70, 460, 300, win_bg),
        (60, 70, 460, 96, win_title),
        (80, 116, 320, 124, line),
        (80, 132, 300, 140, line),
        (80, 148, 430, 156, line),
        (500, 120, 760, 380, win_bg),
        (500, 120, 760, 146, win_title),
        (510, 160, 750, 168, line),
        (510, 176, 740, 184, line),
        (510, 192, 745, 200, line),
        (0, height - 44, width, height, taskbar),
        (10, height - 36, 46, height - 8, dark)]
    screen = [ list(desktop) for _ in range(width) ]
    rows = []
    for y in range(height):
        row = [
            desktop] * width
        for x0, y0, x1, y1, color in rects:
            if y0 <= y < y1:
                for x in range(max(0, x0), min(width, x1)):
                    row[x] = color
        rows.append(row)
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for px in row:
            raw += bytes(px)
    
    def chunk(tag, data):
        piece = struct.pack('>I', len(data)) + tag + data
        piece += struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
        return piece

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b'')


class DemoAgent(Agent):
    '''Демонстрационный агент: подключается к серверу как настоящий клиент,
    но отвечает заранее подготовленными (правдоподобными) данными. Нужен для
    показа и проверки программы без реальной сети; опасные действия (блокировка,
    перезагрузка, выключение) только имитируются.'''
    
    def __init__(self, host, port, password, persona, log_cb = None, message_cb = None, status_cb = None):
        super().__init__(host, port, password, log_cb = log_cb, message_cb = message_cb, status_cb = status_cb)
        self.persona = persona

    
    def register_info(self):
        return dict(self.persona)

    
    def _dispatch(self, action, args):
        import random
        p = self.persona
        if action == 'sysinfo':
            info = dict(p)
            info['ram_free_mb'] = max(512, p['ram_free_mb'] + random.randint(-240, 240))
            info['uptime_h'] = round(p['uptime_h'] + 0.1, 1)
            return info
        if action == 'processes':
            procs = [ dict(x) for x in DEMO_PROCESSES ]
            for x in procs:
                x['cpu'] = round(max(0.0, x['cpu'] + random.uniform(-1.5, 1.5)), 1)
                x['mem_mb'] = round(max(12.0, x['mem_mb'] + random.uniform(-20, 20)), 1)
            return {
                'processes': procs }
        if action == 'kill':
            return {
                'killed': int(args.get('pid', 0)),
                'demo': True }
        if action == 'exec':
            command = (args.get('command') or '').strip()
            if not command:
                raise RuntimeError('пустая команда')
            low = command.lower()
            if low == 'hostname':
                out = p['hostname']
            elif low.startswith(('dir', 'ls')):
                out = 'Содержимое папки C:\\Users\\{}\n\n07.12.2026  10:15    <DIR>          Documents\n07.12.2026  09:48    <DIR>          Downloads\n07.12.2026  09:10    <DIR>          Desktop\n07.12.2026  08:32             4 096 report.xlsx\n06.12.2026  17:20             2 048 инструкция.txt\n[демо-вывод клиента {}]'.format(p['username'], p['hostname'])
            elif low.startswith(('ipconfig', 'ifconfig', 'ip ')):
                out = '\n'.join(( 'Адаптер {}: IPv4-адрес {}. Маска 255.255.255.0'.format(i['name'], i['ip']) for i in p['network'] ))
            elif low.startswith(('tasklist', 'ps ')):
                out = '\n'.join(( '{:>6}  {:<18} {:>6.1f}%  {:>8.1f} МБ'.format(x['pid'], x['name'], x['cpu'], x['mem_mb']) for x in DEMO_PROCESSES ))
            elif low in ('ver', 'uname', 'uname -a'):
                out = '{} {} ({})'.format(p['os_name'], p['os_release'], p['machine'])
            elif low.startswith('echo'):
                out = command[4:].strip() or ''
            else:
                out = '[демо-клиент {}] команда принята: {}'.format(p['hostname'], command)
            return {
                'code': 0,
                'stdout': out,
                'stderr': '' }
        if action == 'message':
            self.log_cb('Сообщение от сервера: {} — {}'.format(args.get('title') or 'Сообщение', args.get('text') or ''))
            return {
                'shown': True,
                'demo': True }
        if action == 'screenshot':
            png = demo_desktop_png()
            return {
                'format': 'png',
                'width': 800,
                'height': 500,
                'size_bytes': len(png),
                'b64': base64.b64encode(png).decode('ascii') }
        if action in ('lock', 'reboot', 'shutdown'):
            return {
                'done': True,
                'demo': True }
        raise RuntimeError('неизвестная команда: {}'.format(action))



class AgentApp:
    '''Окно агента на клиентском компьютере (светлая тема, пульс статуса).'''
    STATUS = {
        'online': ('В сети — подключён к серверу', GREEN),
        'connecting': ('Подключение к серверу...', AMBER),
        'offline': ('Нет связи — переподключение каждые 5 с', RED),
        'denied': ('Сервер отклонил подключение (неверный пароль агента)', RED) }
    
    def __init__(self, root, host, port, password):
        self.root = root
        app_icon(root)
        self.q = queue.Queue()
        self.state = 'connecting'
        self._pulse = 0
        self.family = tkfont.nametofont('TkDefaultFont').actual('family')
        root.title('LAN Admin {} — агент'.format(APP_VERSION))
        root.geometry('560x420')
        root.minsize(500, 360)
        root.configure(bg = BG_APP)
        card = tk.Frame(root, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        card.pack(fill = 'x', padx = 16, pady = (16, 0))
        row = tk.Frame(card, bg = BG_CARD)
        row.pack(fill = 'x', padx = 20, pady = (18, 6))
        self.status_dot = tk.Canvas(row, width = 40, height = 40, bg = BG_CARD, highlightthickness = 0)
        self.status_dot.pack(side = 'left')
        hostname = socket.gethostname()
        if len(hostname) > 44:
            hostname = hostname[:41] + '...'
        info = tk.Frame(row, bg = BG_CARD)
        info.pack(side = 'left', padx = (14, 0))
        tk.Label(info, text = 'LAN Admin — агент', bg = BG_CARD, fg = TEXT, font = self._f(14, True), anchor = 'w').pack(anchor = 'w')
        tk.Label(info, text = 'Этот компьютер: {}'.format(hostname), bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w').pack(anchor = 'w')
        tk.Label(info, text = 'Сервер: {}:{}'.format(host, port), bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), anchor = 'w').pack(anchor = 'w')
        self.status_label = tk.Label(card, text = 'Подключение к серверу...', bg = BG_CARD, fg = AMBER, font = self._f(11, True), anchor = 'w')
        self.status_label.pack(fill = 'x', padx = 20, pady = (4, 2))
        buttons = tk.Frame(card, bg = BG_CARD)
        buttons.pack(fill = 'x', padx = 20, pady = (6, 4))
        self.check_btn = tk.Button(buttons, text = 'Проверить связь', command = self._ping, relief = 'flat', bg = ACCENT, fg = ON_ACCENT, activebackground = ACCENT_DIM, activeforeground = ON_ACCENT, cursor = 'hand2', borderwidth = 0, font = self._f(10, True), padx = 14, pady = 7)
        self.check_btn.pack(side = 'left')
        tk.Button(buttons, text = 'Свернуть', command = self.root.iconify, relief = 'flat', bg = BG_CARD2, fg = TEXT_MUTED, activebackground = BG_HOVER, cursor = 'hand2', borderwidth = 0, font = self._f(10), padx = 14, pady = 7).pack(side = 'left', padx = (8, 0))
        tk.Label(card, text = 'Закрытие окна не останавливает агента — окно сворачивается на панель задач. Полный выход: меню «Файл → Выход».', bg = BG_CARD, fg = TEXT_DIM, font = self._f(8), anchor = 'w', wraplength = 500, justify = 'left').pack(fill = 'x', padx = 20, pady = (2, 16))
        log_card = tk.Frame(root, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        log_card.pack(fill = 'both', expand = True, padx = 16, pady = (14, 16))
        tk.Label(log_card, text = 'Журнал работы агента', bg = BG_CARD, fg = TEXT, font = self._f(12, True), anchor = 'w').pack(fill = 'x', padx = 16, pady = (12, 6))
        log_inner = tk.Frame(log_card, bg = BG_CARD)
        log_inner.pack(fill = 'both', expand = True, padx = 12, pady = (0, 12))
        self.log_text = tk.Text(log_inner, height = 9, wrap = 'word', state = 'disabled', bg = BG_INPUT, fg = TEXT, relief = 'flat', padx = 10, pady = 8, font = self._f(9), selectbackground = BG_HOVER, selectforeground = TEXT)
        log_scroll = ttk.Scrollbar(log_inner, orient = 'vertical', command = self.log_text.yview)
        self.log_text.configure(yscrollcommand = log_scroll.set)
        self.log_text.pack(side = 'left', fill = 'both', expand = True)
        log_scroll.pack(side = 'right', fill = 'y')
        menubar = tk.Menu(root, bg = BG_SIDEBAR, fg = TEXT, bd = 0, relief = 'flat', activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        file_menu = tk.Menu(menubar, tearoff = 0, bg = BG_CARD2, fg = TEXT, activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        file_menu.add_command(label = 'Свернуть окно', command = self.root.iconify)
        file_menu.add_command(label = 'Выход', command = self._exit)
        menubar.add_cascade(label = 'Файл', menu = file_menu)
        help_menu = tk.Menu(menubar, tearoff = 0, bg = BG_CARD2, fg = TEXT, activebackground = BG_HOVER, activeforeground = ACCENT, font = self._f(10))
        help_menu.add_command(label = 'О программе...', command = self._about)
        menubar.add_cascade(label = 'Справка', menu = help_menu)
        root.config(menu = menubar)
        self.root.protocol('WM_DELETE_WINDOW', self.root.iconify)
        self.root.after(100, self._process_queue)
        self._draw_dot(AMBER)
        self.agent = Agent(host, port, password, log_cb = (lambda msg: self.q.put(('log', msg))), message_cb = (lambda t, x: self.q.put(('message', (t, x)))), status_cb = (lambda s: self.q.put(('status', s))))
        self.agent.start()
        if os.environ.get('LAN_ADMIN_SELFTEST'):
            self.root.after(2000, self._selftest)
            return None

    
    def _f(self, size, bold = False):
        return (self.family, size, 'bold') if bold else (self.family, size)

    
    def _draw_dot(self, color, radius = 12):
        canvas = self.status_dot
        canvas.delete('all')
        (cx, cy) = (20, 20)
        halo = canvas.create_oval(cx - radius - 5, cy - radius - 5, cx + radius + 5, cy + radius + 5, outline = color, width = 2)
        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill = color, outline = color)
        canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill = BG_CARD, outline = BG_CARD)

    
    def _animate_pulse(self):
        if not self.root.winfo_exists():
            return None
        if self.state == 'online':
            self._pulse = (self._pulse + 1) % 6
            colors = [
                GREEN_DIM,
                GREEN,
                GREEN_DIM,
                GREEN_DIM,
                GREEN_DIM,
                GREEN_DIM]
            self._draw_dot(colors[self._pulse], 12 - 1 if self._pulse % 2 else 0)
            self.root.after(180, self._animate_pulse)
            return None

    
    def _process_queue(self):
        if not self.root.winfo_exists():
            return None
        
        try:
            while True:
                (kind, payload) = self.q.get_nowait()
                if kind == 'log':
                    self._log_append(payload)
                elif kind == 'message':
                    (title, text) = payload
                    messagebox.showinfo(title, text, parent = self.root)
                    self._log_append('Показано сообщение от администратора')
                elif kind == 'status':
                    self._set_status(payload)
        except queue.Empty:
            pass

        self.root.after(100, self._process_queue)

    
    def _set_status(self, state):
        self.state = state
        (text, color) = self.STATUS.get(state, ('Состояние: {}'.format(state), TEXT_MUTED))
        self.status_label.config(text = text, fg = color)
        self._draw_dot(color)
        if state == 'online':
            self._pulse = 0
            self._animate_pulse()
            return None

    
    def _ping(self):
        ok = self.agent.ping()
        self._log_append('Проверка связи: {}'.format('успешно — сервер отвечает' if ok else 'нет ответа, агент переподключится автоматически'))

    
    def _log_append(self, message):
        self.log_text.config(state = 'normal')
        self.log_text.insert('end', '[{}] {}\n'.format(now_str(), message))
        self.log_text.see('end')
        self.log_text.config(state = 'disabled')

    
    def _about(self):
        messagebox.showinfo('О программе', '{} {} (агент)\n\nАгент принимает команды администратора: опрос устройства, список процессов, выполнение команд, сообщения, скриншот, блокировка, перезагрузка и выключение.'.format(APP_NAME, APP_VERSION), parent = self.root)

    
    def _exit(self):
        if messagebox.askyesno('Выход', 'Остановить агента и выйти?', parent = self.root):
            self.agent.stop()
            self.root.destroy()
            return None

    
    def _selftest(self):
        state = self.agent.connected
        print('SELFTEST-OK client connected={} title={}'.format(state, self.root.title()))
        self.agent.stop()
        self.root.destroy()



class RoleWindow:
    '''Стартовое окно: запуск одной и той же программы в роли сервера или клиента.'''
    
    def __init__(self, root):
        self.root = root
        app_icon(root)
        self.chosen = None
        cfg = load_config()
        self.cfg = cfg
        self.family = tkfont.nametofont('TkDefaultFont').actual('family')
        root.title('LAN Admin {} — выбор режима запуска'.format(APP_VERSION))
        root.resizable(False, False)
        root.configure(bg = BG_APP)
        main = tk.Frame(root, bg = BG_APP)
        main.pack(fill = 'both', expand = True, padx = 26, pady = (24, 18))
        tk.Label(main, text = 'LAN Admin', bg = BG_APP, fg = TEXT, font = self._f(18, True), anchor = 'w').pack(fill = 'x')
        tk.Label(main, text = 'Администрирование локальной сети', bg = BG_APP, fg = TEXT_MUTED, font = self._f(10), anchor = 'w').pack(fill = 'x', pady = (2, 16))
        tk.Label(main, text = 'Выберите роль этого компьютера', bg = BG_APP, fg = TEXT, font = self._f(12, True), anchor = 'w').pack(fill = 'x', pady = (0, 10))
        cards = tk.Frame(main, bg = BG_APP)
        cards.pack(fill = 'x')
        cards.columnconfigure(0, weight = 1)
        cards.columnconfigure(1, weight = 1)
        self._role_card(cards, 0, 'server', 'СЕРВЕР', 'Консоль администратора: опрос устройств,\nуправление компьютерами-клиентами')
        self._role_card(cards, 1, 'client', 'КЛИЕНТ', 'Агент на этом компьютере: подключается\nк серверу и выполняет команды')
        params = tk.Frame(main, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER)
        params.pack(fill = 'x', pady = (14, 0))
        params_in = tk.Frame(params, bg = BG_CARD)
        params_in.pack(fill = 'x', padx = 20, pady = 14)
        tk.Label(params_in, text = 'Параметры подключения', bg = BG_CARD, fg = TEXT, font = self._f(12, True), anchor = 'w').pack(fill = 'x', pady = (0, 10))
        grid = tk.Frame(params_in, bg = BG_CARD)
        grid.pack(fill = 'x')
        grid.columnconfigure(1, weight = 1)
        
        def field(row, col, label):
            tk.Label(grid, text = label, bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9)).grid(row = row, column = col * 2, sticky = 'w', pady = (0, 8), padx = (0, 6))
            entry = tk.Entry(grid, bg = BG_INPUT, fg = TEXT, insertbackground = TEXT, relief = 'flat', highlightthickness = 1, highlightcolor = ACCENT_DIM, highlightbackground = BORDER, width = 16, font = self._f(11))
            entry.grid(row = row + 1, column = col * 2, sticky = 'ew', padx = (0, 18))
            return entry

        self.host_entry = field(0, 0, 'Адрес сервера (для клиента)')
        self.host_entry.insert(0, cfg['host'])
        self.port_entry = field(0, 1, 'Порт')
        self.port_entry.insert(0, str(cfg['port']))
        self.password_entry = field(2, 0, 'Пароль агента')
        self.password_entry.insert(0, cfg['password'])
        self.interval_entry = field(2, 1, 'Интервал опроса, с')
        self.interval_entry.insert(0, str(cfg['interval']))
        self.remember_var = tk.BooleanVar(value = True)
        tk.Checkbutton(params_in, text = 'Запомнить параметры', variable = self.remember_var, bg = BG_CARD, fg = TEXT_MUTED, activebackground = BG_CARD, activeforeground = ACCENT, selectcolor = BG_INPUT, relief = 'flat', highlightthickness = 0, cursor = 'hand2', font = self._f(9)).pack(anchor = 'w', pady = (2, 0))
        tk.Label(main, text = 'Серверу укажите порт и пароль агента — они понадобятся клиентам.\nКлиенту укажите адрес компьютера-сервера, порт и тот же пароль агента.', bg = BG_APP, fg = TEXT_DIM, font = self._f(9), justify = 'left', anchor = 'w').pack(fill = 'x', pady = (12, 0))
        self._center()
        if os.environ.get('LAN_ADMIN_SELFTEST'):
            root.after(1200, self._selftest)
            return None

    
    def _f(self, size, bold = False):
        return (self.family, size, 'bold') if bold else (self.family, size)

    
    def _role_card(self, parent, column, icon, title, subtitle):
        card = tk.Frame(parent, bg = BG_CARD, highlightthickness = 1, highlightbackground = BORDER, cursor = 'hand2')
        card.grid(row = 0, column = column, sticky = 'ew', padx = (0, 12) if column == 0 else (0, 0))
        inner = tk.Frame(card, bg = BG_CARD)
        inner.pack(fill = 'both', expand = True, padx = 20, pady = 16)
        icon_c = tk.Canvas(inner, width = 44, height = 44, bg = BG_CARD, highlightthickness = 0)
        icon_c.pack(anchor = 'w')
        draw_icon(icon_c, icon, ACCENT)
        tk.Label(inner, text = title, bg = BG_CARD, fg = TEXT, font = self._f(14, True), anchor = 'w').pack(anchor = 'w', pady = (10, 4))
        tk.Label(inner, text = subtitle, bg = BG_CARD, fg = TEXT_MUTED, font = self._f(9), justify = 'left', anchor = 'w').pack(anchor = 'w')
        for widget in (card, inner, icon_c):
            widget.bind('<Button-1>', (lambda event: self._choose(icon)))
            widget.bind('<Enter>', (lambda event: card.config(bg = BG_HOVER, highlightbackground = ACCENT_DIM)))
            widget.bind('<Leave>', (lambda event: card.config(bg = BG_CARD, highlightbackground = BORDER)))
        for child in inner.winfo_children():
            child.bind('<Button-1>', (lambda event: self._choose(icon)))
            child.configure(bg = BG_CARD, cursor = 'hand2')
            child.bind('<Enter>', (lambda event: card.config(bg = BG_HOVER, highlightbackground = ACCENT_DIM)), add = '+')
            child.bind('<Leave>', (lambda event: card.config(bg = BG_CARD, highlightbackground = BORDER)), add = '+')

    
    def _center(self):
        self.root.update_idletasks()
        (width, height) = (700, 560)
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 3)
        self.root.geometry('{}x{}+{}+{}'.format(width, height, x, y))

    
    def _read_params(self):
        cfg = dict(self.cfg)
        cfg['host'] = self.host_entry.get().strip() or DEFAULT_CLIENT_HOST
        
        try:
            cfg['port'] = int(self.port_entry.get().strip())
        except ValueError:
            cfg['port'] = DEFAULT_PORT
        

        cfg['password'] = self.password_entry.get()
        
        try:
            cfg['interval'] = max(5, int(self.interval_entry.get().strip()))
        except ValueError:
            cfg['interval'] = DEFAULT_INTERVAL
        

        if self.remember_var.get():
            save_config(cfg)
        return cfg

    
    def _choose(self, role):
        self.chosen = (role, self._read_params())
        self.root.destroy()

    
    def _selftest(self):
        print('SELFTEST-OK role title={}'.format(self.root.title()))
        self.root.destroy()



def run_headless_server(port, password, interval, api_port = None):
    db = Database(DB_FILE)
    server = AdminServer(host = '0.0.0.0', port = port, db = db, agent_password = password, poll_interval = interval, event_cb = (lambda kind, payload = None: _headless_event(kind, payload)))
    server.start()
    api = None
    if api_port:
        api = HttpApi(server, api_port, password)
        api.start()
    print('LAN Admin {} — сервер запущен: порт {}, интервал опроса {} с'.format(APP_VERSION, port, interval))
    print('База данных: {}'.format(DB_FILE))
    if api:
        print('HTTP-API: http://0.0.0.0:{}/api/status (токен = пароль агента)'.format(api_port))
        print('Мобильная панель для телефона: {} (вход по логину и паролю администратора)'.format(api.panel_url()))
    print('Остановка: Ctrl+C')
    if os.environ.get('LAN_ADMIN_SELFTEST'):
        threading.Timer(2.5, server.stop).start()
        if api:
            threading.Timer(2.5, api.stop).start()
    
    try:
        while not server.stop_event.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        if api:
            api.stop()
        if os.environ.get('LAN_ADMIN_SELFTEST'):
            print('SELFTEST-OK headless-server port={} clients={}'.format(port, len(db.list_clients())))
    print('Сервер остановлен.')




def _headless_event(kind, payload):
    if kind == 'log':
        print('[{}] [{}] {}'.format(payload.get('ts'), payload.get('level'), payload.get('message')))
        return None
    if kind == 'result':
        print('[{}] клиент «{}»: {} — {}'.format(payload.get('client'), payload.get('action'), 'выполнена' if payload.get('ok') else 'ошибка', (payload.get('text') or '').replace('\n', ' | ')[:200]))
        return None


def run_headless_client(host, port, password):
    agent = Agent(host, port, password, log_cb = print)
    agent.start()
    print('LAN Admin {} — агент запущен (сервер {}:{}), остановка: Ctrl+C'.format(APP_VERSION, host, port))
    if os.environ.get('LAN_ADMIN_SELFTEST'):
        threading.Timer(3.0, agent.stop).start()
    
    try:
        while not agent.stop_event.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        agent.stop()
    

    print('Агент остановлен.')


def parse_args(argv = None):
    parser = argparse.ArgumentParser(prog = 'lan_admin.pyw', description = 'LAN Admin {} — администрирование локальной сети: опрос устройств и управление компьютерами-клиентами.'.format(APP_VERSION))
    parser.add_argument('--server', action = 'store_true', help = 'запустить в роли сервера (консоль администратора)')
    parser.add_argument('--client', action = 'store_true', help = 'запустить в роли клиента (агент)')
    parser.add_argument('--host', default = None, help = 'IP-адрес сервера для клиента (по умолчанию 127.0.0.1)')
    parser.add_argument('--port', type = int, default = None, help = 'порт сервера (по умолчанию {} или из настроек)'.format(DEFAULT_PORT))
    parser.add_argument('--password', default = None, help = 'пароль агента (по умолчанию {} или из настроек)'.format(DEFAULT_PASSWORD))
    parser.add_argument('--interval', type = int, default = None, help = 'интервал автоопроса устройств в секундах (по умолчанию {})'.format(DEFAULT_INTERVAL))
    parser.add_argument('--headless', action = 'store_true', help = 'без графического интерфейса (консольный режим)')
    parser.add_argument('--api', action = 'store_true', help = '(совместимость) мобильная панель и HTTP-API включены по умолчанию')
    parser.add_argument('--no-api', action = 'store_true', help = 'выключить мобильную веб-панель и HTTP-API')
    parser.add_argument('--api-port', type = int, default = None, help = 'порт мобильной панели (по умолчанию порт сервера + 1)')
    parser.add_argument('--set-admin-password', metavar = 'NEW_PASSWORD', default = None, help = 'создать администратора или задать ему новый пароль, затем выйти')
    parser.add_argument('--login', default = 'admin', help = 'логин администратора для --set-admin-password (новый логин будет создан)')
    return parser.parse_args(argv)


def _init_style(root):
    '''Единая тема оформления и подбор шрифта с поддержкой кириллицы.

    На Windows/macOS системные шрифты Tk по умолчанию полны, а на
    минималистичных Linux-сборках TkDefaultFont может выбрать шрифт без
    кириллических глифов (текст «исчезает»). Подбираем первый шрифт,
    у которого кириллица реально отрисовывается.'''
    style = ttk.Style(root)
    for theme in ('clam', 'default'):
        
        try:
            style.theme_use(theme)
            break
        except tk.TclError:
            pass

    if platform.system() == 'Linux':
        from tkinter import font as tkfont
        chosen = None
        for candidate in ('DejaVu Sans', 'Noto Sans', 'Liberation Sans', 'Ubuntu'):
            
            try:
                probe = tkfont.Font(family = candidate, size = 10, root = root)
                if probe.measure('тест') > 20:
                    chosen = candidate
                    break
            except Exception:
                pass

        if chosen:
            for name in ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont', 'TkHeadingFont', 'TkCaptionFont', 'TkSmallCaptionFont', 'TkTooltipFont'):
                
                try:
                    tkfont.nametofont(name).configure(family = chosen)
                except Exception:
                    pass

    return None


def main(argv = None):
    args = parse_args(argv)
    cfg = load_config()
    if args.set_admin_password:
        # Создание администратора или смена пароля без графического окна.
        if len(args.set_admin_password) < 4:
            print('Пароль должен быть не короче 4 символов.')
            return 1
        db = Database(DB_FILE)
        created = db.upsert_admin(args.login, args.set_admin_password)
        if created:
            print('Создан администратор «{}» с заданным паролем.'.format(args.login))
            print('Теперь этот логин и пароль подходят и в консоль, и в мобильную панель.')
        else:
            print('Пароль администратора «{}» обновлён.'.format(args.login))
        return 0
    port = args.port or cfg['port']
    password = args.password or cfg['password']
    interval = args.interval or cfg['interval']
    api_port = None
    if not args.no_api:
        api_port = args.api_port or (port + 1)
    if args.server:
        if args.headless:
            run_headless_server(port, password, interval, api_port = api_port)
        else:
            root = tk.Tk()
            _init_style(root)
            root.withdraw()
            dialog = LoginDialog(root, Database(DB_FILE))
            root.wait_window(dialog.top)
            if not dialog.result:
                root.destroy()
                return 0
            app = ServerApp(root, port, password, interval, admin_login = dialog.login, api_port = api_port)
            root.deiconify()
            root.mainloop()
    elif args.client:
        host = args.host or cfg['host']
        if args.headless:
            run_headless_client(host, port, password)
        else:
            root = tk.Tk()
            _init_style(root)
            AgentApp(root, host, port, password)
            root.mainloop()
    else:
        root = tk.Tk()
        _init_style(root)
        window = RoleWindow(root)
        root.mainloop()
        if window.chosen:
            (role, params) = window.chosen
            if role == 'server':
                sub_root = tk.Tk()
                _init_style(sub_root)
                sub_root.withdraw()
                dialog = LoginDialog(sub_root, Database(DB_FILE))
                sub_root.wait_window(dialog.top)
                if not dialog.result:
                    sub_root.destroy()
                    return 0
                app = ServerApp(sub_root, params['port'], params['password'], params['interval'], admin_login = dialog.login, api_port = api_port)
                sub_root.deiconify()
                sub_root.mainloop()
            else:
                sub_root = tk.Tk()
                _init_style(sub_root)
                AgentApp(sub_root, params['host'], params['port'], params['password'])
                sub_root.mainloop()
    return 0



def _bootstrap():
    '''Запуск с дружелюбной обработкой ошибок: без консоли (.pyw) любое
    исключение показывается в системном окне и пишется в lan_admin_error.log.'''
    
    try:
        return main()
    except SystemExit as code:
        return code
    except Exception:
        text = traceback.format_exc()
        
        try:
            log_path = os.path.join(PROGRAM_DIR, 'lan_admin_error.log')
            with open(log_path, 'w', encoding = 'utf-8') as fh:
                fh.write(text)
        except Exception:
            log_path = None

        if os.name == 'nt':
            try:
                import ctypes
                msg = 'Не удалось запустить LAN Admin.\n' + (('Подробности: ' + log_path + '\n\n') if log_path else '') + text[-900:]
                ctypes.windll.user32.MessageBoxW(None, msg, 'LAN Admin — ошибка запуска', 16)
            except Exception:
                sys.stderr.write(text)

        return 1


if __name__ == '__main__':
    sys.exit(_bootstrap())
