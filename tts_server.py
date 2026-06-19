#!/usr/bin/env python3
"""Simple proxy server: bypass CORS + serve TTS web UI"""

import http.server
import json
import os
import subprocess
import socketserver
import urllib.request
from pathlib import Path

PORT = 8080
TTS_TARGET = "http://192.168.110.100:9880/"


class Handler(http.server.BaseHTTPRequestHandler):
    HTML_FILE = str(Path(__file__).parent / "tts_web.html")
    
    def do_GET(self):
        if self.path == '/' or self.path == '/index.html':
            with open(self.HTML_FILE, encoding='utf-8') as f:
                html = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(html.encode('utf-8'))
        elif self.path == '/list_audios':
            AUDIO_DIR = Path(__file__).parent / "audio_reference"
            files = []
            if AUDIO_DIR.exists():
                for f in AUDIO_DIR.iterdir():
                    if f.suffix.lower() in ['.mp3', '.wav', '.flac', '.ogg']:
                        files.append(f.stem)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(files).encode())
        else:
            self.send_response(404)
            self.end_headers()
    
    def do_POST(self):
        if self.path == '/tts':
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length)
            req = urllib.request.Request(TTS_TARGET, data=body, headers={'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    self.send_response(200)
                    self.send_header('Content-Type', 'audio/wav')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self.wfile.write(resp.read())
            except Exception as e:
                self.send_response(500)
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(str(e).encode())
        elif self.path == '/save_audio':
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length)
            import re, base64, tempfile, subprocess, os
            data = {}
            try:
                for match in re.finditer(rb'"([^"]+)":"([^"]*)"', body):
                    k, v = match.groups()
                    data[k.decode()] = v.decode()
            except: pass
            
            if 'data' in data:
                audio_data = base64.b64decode(data['data'])
                name = data.get('name', 'recording')
                AUDIO_DIR = Path(__file__).parent / "audio_reference"
                AUDIO_DIR.mkdir(exist_ok=True)
                webm_path = AUDIO_DIR / (name + '.webm')
                mp3_path = AUDIO_DIR / (name + '.mp3')
                with open(str(webm_path), 'wb') as f:
                    f.write(audio_data)
                try:
                    subprocess.run(['ffmpeg', '-y', '-i', str(webm_path), str(mp3_path)], 
                                capture_output=True, check=True)
                    os.remove(str(webm_path))
                    out_path = mp3_path
                except Exception as e:
                    out_path = webm_path
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(('Saved: ' + str(out_path)).encode())
            else:
                self.send_response(400)
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(b'No data')
        else:
            self.send_response(404)
            self.end_headers()

print(f"启动服务: http://localhost:{PORT}")
print(f"TTS后端: {TTS_TARGET}")
print("打开浏览器访问 http://localhost:{PORT} 即可使用".format(PORT=PORT))
socketserver.TCPServer.allow_reuse_address = True
socketserver.TCPServer(('0.0.0.0', PORT), Handler).serve_forever()
