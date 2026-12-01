"""Portable Studio smoke test, including Windows; no controllers or HIDAPI needed."""
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get('CM_STUDIO_BIN', ROOT / 'target' / 'release' /
                         ('controller-music.exe' if os.name == 'nt' else 'controller-music'))).resolve()


class PortableStudio(unittest.TestCase):
    def request(self, method, path, body=None, host=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=2)
        headers = {'Content-Type': 'application/json'}
        if host:
            headers['Host'] = host
        try:
            connection.request(method, path, None if body is None else json.dumps(body), headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_portable_assets_song_library_and_api(self):
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', 0))
            except PermissionError:
                self.skipTest('execution sandbox prohibits localhost listeners')
            self.port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as temp:
            # A Unicode/space path and a foreign working directory catch packaging bugs.
            bundle = Path(temp) / 'Studio 日本語 folder'
            bundle.mkdir()
            exe = bundle / BIN.name
            shutil.copy2(BIN, exe)
            songs = bundle / 'songs'
            songs.mkdir()
            song = {'title': 'Portable library', 'bpm': 120, 'division': 4,
                    'tracks': [{'device': 'L1', 'sequence': 'C4:1 R:1 G4:1'}]}
            (songs / 'portable.json').write_text(json.dumps(song), encoding='utf-8')
            env = os.environ.copy()
            env.pop('CONTROLLER_MUSIC_SONGS', None)
            with tempfile.TemporaryFile() as output:
                process = subprocess.Popen([str(exe), 'studio', str(self.port)],
                                           cwd=temp, env=env, stdout=output, stderr=output)
                try:
                    for _ in range(100):
                        if process.poll() is not None:
                            output.seek(0)
                            self.fail(output.read().decode('utf-8', errors='replace'))
                        try:
                            status, body = self.request('GET', '/api/status')
                            if status == 200:
                                break
                        except OSError:
                            pass
                        time.sleep(.05)
                    else:
                        self.fail('Studio did not start within 5 seconds')
                    for path in ('/', '/app.js', '/model.js', '/controls.js', '/style.css'):
                        self.assertEqual(self.request('GET', path)[0], 200, path)
                    status, body = self.request('GET', '/api/songs')
                    self.assertEqual(status, 200)
                    self.assertEqual(len(json.loads(body)), 1)  # Must use bundled songs.
                    status, body = self.request('GET', '/api/song?id=0')
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(body)['title'], 'Portable library')
                    status, body = self.request('POST', '/api/compile', song)
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(body)['duration'], 1.5)
                    self.assertEqual(self.request('POST', '/api/stop', {})[0], 200)
                    self.assertEqual(self.request('GET', '/', host='evil.test')[0], 400)
                    self.assertEqual(self.request('POST', '/api/compile', {'bpm': 0})[0], 400)
                    conflict = subprocess.run([str(exe), 'studio', str(self.port)], cwd=temp,
                                              capture_output=True, timeout=5)
                    self.assertNotEqual(conflict.returncode, 0)
                finally:
                    # Windows terminate is forceful; this test never opens a controller.
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                        self.fail('Studio did not terminate')


if __name__ == '__main__':
    unittest.main()
