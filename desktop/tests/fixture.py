"""Serve synthetic media to the native test executable on a random loopback port."""
import base64
import http.server
import subprocess
import sys
import threading

movie = open(sys.argv[2], 'rb').read() if len(sys.argv) > 2 else subprocess.check_output([
    'ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=160x90:r=12',
    '-t', '24', '-c:v', 'libx264', '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', '-'
])
html = b'<video muted playsinline src="data:video/mp4;base64,' + base64.b64encode(movie) + b'"></video>'

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/healthz':
            body, mime = b'{"ok":true,"scanned":null}', 'application/json'
        else:
            body, mime = html, 'text/html'
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    subprocess.run([sys.argv[1], f'http://127.0.0.1:{server.server_port}'], check=True, timeout=50)
