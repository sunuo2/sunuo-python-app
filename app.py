import io
import os
import platform
import stat
import subprocess
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

VERSION = 'v0.20.5'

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

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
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
    def log_message(self, fmt, *args):
        pass

if __name__ == '__main__':
    threading.Thread(target=run_worker, daemon=True).start()
    port = int(os.environ.get('PORT', '8000'))
    print(f'listening on {port}', flush=True)
    HTTPServer(('0.0.0.0', port), Handler).serve_forever()
