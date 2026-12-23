""" Démon (daemonWithoutCast.py) et faux Jeedom, pour les tests du démarrage et de l'arrêt. """

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_KEY = 'AbCdEf0123456789AbCdEf0123456789'
DAEMON = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'daemonWithoutCast.py')


def freePort() -> int:
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class FakeJeedom:
    """ Clé API des tests acceptée dans l'en-tête X-Api-Key, refusée ailleurs comme jeettscast.php ; messages reçus dans l'ordre, sans la vérification du démarrage ; adresse « moved » redirigée """

    def __init__(self) -> None:
        self.received: list[bytes] = []
        received = self.received

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                if self.path.endswith('/moved'):
                    self.send_response(301)
                    self.send_header('Location', '/')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                if body and json.loads(body) != {'test': 1}:
                    received.append(body)
                accepted = self.headers.get('X-Api-Key') == API_KEY and 'apikey' not in self.path
                self.send_response(403 if not accepted else 200 if self.command == 'POST' else 405)
                self.end_headers()
                self.wfile.write(b'{}')

            do_GET = do_POST = answer

            def log_message(self, format, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self._server.server_port}/'
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def startDaemon(folder: str, port: int, callback: str, apiKey: str = API_KEY) -> subprocess.Popen:
    with open(os.path.join(folder, 'daemon.log'), 'ab') as log:
        return subprocess.Popen([sys.executable, DAEMON, '--socketport', str(port), '--callback', callback, '--apikey', apiKey,
                                 '--loglevel', 'info', '--pid', os.path.join(folder, 'deamon.pid')], stdout=log, stderr=log)


def waitFor(condition, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False
