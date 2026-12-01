"""Compatibility and lifecycle checks. Build first with `cargo build`.

Uses a temporary, fake HID shared library; no physical controllers are accessed.
"""
import contextlib
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import music_engine

BIN = ROOT / 'target' / os.environ.get('CM_TEST_PROFILE', 'debug') / ('controller-music.exe' if os.name == 'nt' else 'controller-music')


class Compatibility(unittest.TestCase):
    def test_all_existing_scores_match_python(self):
        for path in sorted((ROOT / 'songs').rglob('*.json')):
            with self.subTest(song=path.name):
                timelines, duration = music_engine.build_timeline(music_engine.load_song(path))
                rust = json.loads(subprocess.check_output([str(BIN), 'check', str(path)]))
                self.assertAlmostEqual(duration, rust['duration'], places=8)
                for timeline in rust['timelines']:
                    name = timeline['device']
                    old = timelines.get(name, timelines.get(name[:1]))
                    self.assertIsNotNone(old)
                    self.assertEqual(len(old), len(timeline['events']))
                    for a, b in zip(old, timeline['events']):
                        for key in ('start', 'end', 'hz', 'amp'):
                            self.assertTrue(math.isclose(a[key], b[key], abs_tol=1e-8), (key, a, b))


@unittest.skipUnless(os.name == 'posix' and shutil.which('cc'), 'mock library test requires a C compiler on macOS/Linux')
class Backend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.library = Path(cls.temp.name) / ('libmock.dylib' if sys.platform == 'darwin' else 'libmock.so')
        subprocess.run(['cc', '-dynamiclib' if sys.platform == 'darwin' else '-shared', '-fPIC', str(ROOT/'tests/fixtures/mock_hidapi.c'), '-o', str(cls.library)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def request(self, method, path, data=None, host=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=4)
        headers = {'Content-Type': 'application/json'}
        if host:
            headers['Host'] = host
        connection.request(method, path, None if data is None else json.dumps(data), headers)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body

    def json(self, method, path, data=None):
        status, body = self.request(method, path, data)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    @contextlib.contextmanager
    def server(self, **extra):
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', 0))
            except PermissionError:
                self.skipTest('this execution sandbox prohibits localhost listeners')
            self.port = sock.getsockname()[1]
        self.log = Path(self.temp.name) / f'log-{self.port}.txt'
        env = dict(os.environ, CONTROLLER_MUSIC_HIDAPI=str(self.library), CM_MOCK_LOG=str(self.log), **extra)
        process = subprocess.Popen([str(BIN), 'studio', str(self.port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    self.fail(process.stderr.read().decode())
                try:
                    self.json('GET', '/api/status')
                    break
                except (OSError, AssertionError):
                    time.sleep(.02)
            else:
                self.fail('server did not start')
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                self.fail('server did not stop')
            process.stderr.close()

    def wait_state(self, states):
        for _ in range(150):
            status = self.json('GET', '/api/status')
            if status['state'] in states:
                return status
            time.sleep(.02)
        self.fail(f'transport did not reach {states}: {status}')

    @staticmethod
    def song(two=False):
        tracks = [{'device': 'L1', 'sequence': 'A4:32'}]
        if two:
            tracks.append({'device': 'R1', 'sequence': 'C4:32'})
        return {'bpm': 120, 'division': 4, 'tracks': tracks}

    def test_studio_assets_library_and_validation(self):
        with self.server():
            for path in ('/', '/app.js', '/model.js', '/controls.js', '/style.css'):
                self.assertEqual(self.request('GET', path)[0], 200)
            self.assertEqual(len(self.json('GET', '/api/songs')), 10)
            self.assertEqual(self.request('GET', '/', host='evil.test')[0], 400)
            self.assertEqual(self.request('GET', '/../../README.md')[0], 404)
            for raw in ({'tracks':[{'device':'L1','sequence_file':'/etc/passwd'}]}, {'bpm':0,'tracks':[{'device':'L1','sequence':'C4:1'}]}):
                self.assertEqual(self.request('POST', '/api/normalize', raw)[0], 400)
            devices = self.json('GET', '/api/devices')
            self.assertEqual({d['name'] for d in devices}, {'L1','R1','P1'})

    def test_play_stop_and_release(self):
        with self.server():
            self.json('POST','/api/play',self.song())
            self.wait_state({'playing'})
            self.assertEqual(self.request('POST','/api/play',self.song())[0],400)
            self.json('POST','/api/stop',{})
            self.wait_state({'stopped'})
            lines = self.log.read_text().splitlines()
            self.assertIn('RUMBLE L', lines)
            self.assertEqual(lines[-2:], ['STOP L','CLOSE L'])

    def test_open_failure_releases_already_opened_devices(self):
        with self.server(CM_MOCK_FAIL_OPEN='1'):
            self.json('POST','/api/play',self.song(two=True))
            self.wait_state({'error'})
            self.assertEqual(self.log.read_text().splitlines()[-2:], ['STOP L','CLOSE L'])

    def test_send_failure_releases_devices(self):
        with self.server(CM_MOCK_FAIL_WRITE='1'):
            self.json('POST','/api/play',self.song())
            status = self.wait_state({'error'})
            self.assertIn('送信', status['error'])
            self.assertEqual(self.log.read_text().splitlines()[-2:], ['STOP L','CLOSE L'])

    def test_shutdown_stops_active_playback(self):
        with self.server():
            self.json('POST','/api/play',self.song())
            self.wait_state({'playing'})
        self.assertEqual(self.log.read_text().splitlines()[-2:], ['STOP L','CLOSE L'])


@unittest.skipUnless(os.name == 'posix' and shutil.which('cc'), 'mock library test requires a C compiler on macOS/Linux')
class NativePlayback(unittest.TestCase):
    @contextlib.contextmanager
    def playback(self, song=None, **extra):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            library = temp / ('mock.dylib' if sys.platform == 'darwin' else 'mock.so')
            subprocess.run(['cc', '-dynamiclib' if sys.platform == 'darwin' else '-shared', '-fPIC', str(ROOT/'tests/fixtures/mock_hidapi.c'), '-o', str(library)], check=True)
            path = temp / 'song.json'
            path.write_text(json.dumps(song or {'bpm':120,'tracks':[{'device':'L1','sequence':'A4:32'}]}))
            log = temp / 'log.txt'
            env = dict(os.environ, CONTROLLER_MUSIC_HIDAPI=str(library), CM_MOCK_LOG=str(log), **extra)
            process = subprocess.Popen([str(BIN), 'play', str(path)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                yield process, log
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    self.fail('playback process did not shut down')
                process.stdout.close()
                process.stderr.close()

    def test_natural_end_releases_device(self):
        with self.playback({'bpm':120,'tracks':[{'device':'L1','sequence':'A4:0.1 R:0.1 A4:0.1'}]}) as (process, log):
            _, error = process.communicate(timeout=4)
            self.assertEqual(process.returncode,0,error)
            self.assertIn('RUMBLE L',log.read_text())
            self.assertEqual(log.read_text().splitlines()[-2:],['STOP L','CLOSE L'])

    def test_cancel_releases_device(self):
        with self.playback() as (process, log):
            for _ in range(150):
                if log.exists() and 'RUMBLE L' in log.read_text():
                    break
                time.sleep(.01)
            else:
                self.fail('playback did not start')
            process.terminate()
            _, error = process.communicate(timeout=4)
            self.assertEqual(process.returncode,0,error)
            self.assertEqual(log.read_text().splitlines()[-2:],['STOP L','CLOSE L'])

    def test_open_failure_releases_previous_device(self):
        song={'bpm':120,'tracks':[{'device':'L1','sequence':'A4:32'},{'device':'R1','sequence':'C4:32'}]}
        with self.playback(song,CM_MOCK_FAIL_OPEN='1') as (process, log):
            process.communicate(timeout=4)
            self.assertEqual(process.returncode,1)
            self.assertEqual(log.read_text().splitlines()[-2:],['STOP L','CLOSE L'])

    def test_write_failure_releases_device(self):
        with self.playback(CM_MOCK_FAIL_WRITE='1') as (process, log):
            _, error=process.communicate(timeout=4)
            self.assertEqual(process.returncode,1)
            self.assertIn('送信',error.decode())
            self.assertEqual(log.read_text().splitlines()[-2:],['STOP L','CLOSE L'])


if __name__ == '__main__':
    unittest.main()
