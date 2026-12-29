""" Vraie page appelée par le démon (core/php/jee….php), servie par PHP avec un faux Core : appel refusé, méthode refusée, contenu illisible, vérification du démarrage. """

import glob
import http.client
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
PAGE = glob.glob(os.path.join(ROOT, 'core', 'php', 'jee*.php'))[0]
PLUGIN = os.path.basename(PAGE)[len('jee'):-len('.php')]
API_KEY = 'AbCdEf0123456789AbCdEf0123456789'
FAKE_CORE = """<?php
class log {
    public static function add($plugin, $level, $message, $logicalId = '') { file_put_contents(__DIR__ . '/log', "$plugin|$level|$message\\n", FILE_APPEND); }
}
class PLUGIN {
    public static function checkCallbackApiKey() { return ($_SERVER['HTTP_X_API_KEY'] ?? '') === 'GIVEN_KEY'; }
}
function init($name, $default = '') { return $_GET[$name] ?? $default; }
""".replace('PLUGIN', PLUGIN).replace('GIVEN_KEY', API_KEY)


@unittest.skipUnless(shutil.which('php') and os.name != 'nt', 'php non installé')
class CallbackPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.mkdtemp(prefix='callback-page-')
        cls.addClassCleanup(shutil.rmtree, folder)
        cls.logFile = os.path.join(folder, 'core', 'php', 'log')
        cls.url = f'/plugins/{PLUGIN}/core/php/{os.path.basename(PAGE)}'
        os.makedirs(os.path.dirname(cls.logFile))
        os.makedirs(os.path.dirname(folder + cls.url))
        shutil.copy(PAGE, folder + cls.url)
        with open(os.path.join(folder, 'core', 'php', 'core.inc.php'), 'w', encoding='utf-8') as file:
            file.write(FAKE_CORE)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            cls.port = probe.getsockname()[1]
        server = subprocess.Popen(['php', '-S', f'127.0.0.1:{cls.port}', '-t', folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.addClassCleanup(server.wait)
        cls.addClassCleanup(server.kill)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                socket.create_connection(('127.0.0.1', cls.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise TimeoutError('serveur PHP non démarré')

    def call(self, method: str, query: str = '', apiKey: str | None = API_KEY, content: str = '{"test": 1}'):
        """ Code HTTP, réponse, en-têtes, et avertissements ou erreurs écrits dans le log """
        if os.path.exists(self.logFile):
            os.remove(self.logFile)
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, self.url + query, content if method == 'POST' else None, {'X-Api-Key': apiKey} if apiKey else {})
        response = connection.getresponse()
        body = json.loads(response.read())
        self.assertEqual('application/json', response.headers['Content-Type'])
        lines = []
        if os.path.exists(self.logFile):
            with open(self.logFile, encoding='utf-8') as file:
                lines = [line for line in file.read().splitlines() if '|debug|' not in line]
        return response.status, body, response.headers, lines

    def testCallWithoutTheKeyInTheHeaderIsRefused(self):
        for method in ('POST', 'GET'):
            for query, apiKey in (('', None), ('', 'AutreCle0000000000000000'), (f'?apikey={API_KEY}', None)):
                with self.subTest(method=method, query=query, apiKey=apiKey):
                    status, body, _, lines = self.call(method, query, apiKey)
                    self.assertEqual((403, {'status': 'error', 'message': 'Access denied'}), (status, body))
                    self.assertEqual([f'{PLUGIN}|warning|[CALLBACK] Access denied (API key or address not allowed)'], lines)

    def testGetIsRefused(self):
        """ Un message redirigé arrive en GET, sans son contenu """
        status, body, headers, lines = self.call('GET')
        self.assertEqual((405, 'POST', {'status': 'error', 'message': 'Method not allowed'}), (status, headers['Allow'], body))
        self.assertEqual([f'{PLUGIN}|warning|[CALLBACK] POST expected (HTTP redirection?)'], lines)

    def testUnreadableContentIsRefused(self):
        """ Motif et taille dans le log, jamais le contenu """
        for content in ('', '{"token": "motdepasse"', '"motdepasse"', '1'):
            with self.subTest(content=content):
                status, body, _, lines = self.call('POST', content=content)
                self.assertEqual((400, {'status': 'error', 'message': 'Invalid JSON'}), (status, body))
                self.assertEqual(1, len(lines))
                self.assertRegex(lines[0], rf'^{PLUGIN}\|error\|\[CALLBACK\] Invalid JSON \(.+, {len(content)} bytes\)$')
                with open(self.logFile, encoding='utf-8') as file:
                    self.assertNotIn('motdepasse', file.read())

    def testStartCheckIsAccepted(self):
        status, body, _, lines = self.call('POST')
        self.assertEqual((200, {'status': 'ok'}, []), (status, body, lines))
