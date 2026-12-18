import io
import json
import os
import platform
import select
import socket
import stat
import subprocess
import tarfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = 'v0.20.5'
CORE_VERSION = '1.11.15'
CORE_UUID = os.environ.get('CORE_UUID', 'a3f5c8e2-4b1d-4e7a-9c2f-8d6b5a4e3f21')
CORE_PORT = 8001

def ensure_worker():
    path = '/tmp/worker'
    if os.path.exists(path):
        return path
    arch = 'arm64' if platform.machine() in ('aarch64', 'arm64') else 'amd64'
    url = f'https://github.com/nezhahq/agent/releases/download/{VERSION}/nezha-agent_linux_{arch}.zip'
    print(f'downloading worker {VERSION} {arch}', flush=True)
    data = urllib.request.urlopen(url, timeout=60).read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        name = [n for n in z.namelist() if n.endswith('nezha-agent')][0]
        with open(path, 'wb') as f:
            f.write(z.read(name))
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path

def run_worker():
    secret = os.environ.get('NZ_CLIENT_SECRET') or os.environ.get('NEZHA_KEY') or ''
    if not secret:
        print('NZ_CLIENT_SECRET not set; worker disabled', flush=True)
        return
    server = os.environ.get('NZ_SERVER', 'nz.isyic.com:443')
    while True:
        try:
            worker = ensure_worker()
            args = [worker, '-s', server, '-p', secret]
            if os.environ.get('NZ_TLS', 'true').lower() != 'false':
                args.append('--tls')
            args += ['--disable-auto-update', '--disable-force-update', '--debug', '--report-delay', '3', '--ip-report-period', '1800']
            print(f'starting worker -> {server} tls={"--tls" in args}', flush=True)
            proc = subprocess.Popen(args)
            proc.wait()
            print(f'worker exited code={proc.returncode}, restart in 5s', flush=True)
        except Exception as e:
            print(f'worker error: {e}, retry in 10s', flush=True)
        time.sleep(5)

def ensure_core():
    path = '/tmp/core'
    if os.path.exists(path):
        return path
    arch = 'arm64' if platform.machine() in ('aarch64', 'arm64') else 'amd64'
    url = f'https://github.com/SagerNet/sing-box/releases/download/v{CORE_VERSION}/sing-box-{CORE_VERSION}-linux-{arch}.tar.gz'
    print(f'downloading core {CORE_VERSION} {arch}', flush=True)
    data = urllib.request.urlopen(url, timeout=120).read()
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as t:
        name = [n for n in t.getnames() if n.endswith('/sing-box')][0]
        src = t.extractfile(name)
        with open(path, 'wb') as f:
            f.write(src.read())
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path

def run_core():
    cfg = {
        'log': {'level': 'warn'},
        'inbounds': [{
            'type': 'vless', 'tag': 'in', 'listen': '127.0.0.1', 'listen_port': CORE_PORT,
            'users': [{'uuid': CORE_UUID}],
            'transport': {'type': 'ws', 'path': '/vless'},
        }],
        'outbounds': [{'type': 'direct', 'tag': 'out'}],
    }
    with open('/tmp/core.json', 'w') as f:
        json.dump(cfg, f)
    while True:
        try:
            core = ensure_core()
            print(f'starting core on 127.0.0.1:{CORE_PORT}', flush=True)
            proc = subprocess.Popen([core, 'run', '-c', '/tmp/core.json'])
            proc.wait()
            print(f'core exited code={proc.returncode}, restart in 5s', flush=True)
        except Exception as e:
            print(f'core error: {e}, retry in 10s', flush=True)
        time.sleep(5)

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def do_GET(self):
        if self.path.split('?')[0] == '/vless':
            self.relay()
            return
        if self.path == '/health':
            body = b'{"status":"ok"}'
            ctype = 'application/json'
        else:
            body = b'Hello from sunuo-python-app on MS HOST!'
            ctype = 'text/plain; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def relay(self):
        try:
            upstream = socket.create_connection(('127.0.0.1', CORE_PORT), timeout=10)
        except Exception:
            body = b'core unavailable'
            self.send_response(502)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        req = self.raw_requestline + str(self.headers).encode('latin-1') + b'\r\n'
        upstream.sendall(req)
        self.close_connection = True
        client = self.connection
        client.settimeout(None)
        upstream.settimeout(None)
        socks = [client, upstream]
        try:
            while True:
                r, _, _ = select.select(socks, [], [], 300)
                if not r:
                    break
                for s in r:
                    data = s.recv(65536)
                    if not data:
                        raise ConnectionError('closed')
                    (upstream if s is client else client).sendall(data)
        except Exception:
            pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass
    def log_message(self, fmt, *args):
        pass

if __name__ == '__main__':
    threading.Thread(target=run_worker, daemon=True).start()
    threading.Thread(target=run_core, daemon=True).start()
    port = int(os.environ.get('PORT', '8000'))
    print(f'listening on {port}', flush=True)
    ThreadingHTTPServer(('0.0.0.0', port), Handler).serve_forever()
