""" Démarrage et arrêt du démon, avec un faux Jeedom et sans découverte d'appareils : port ouvert et Jeedom vérifié avant le fichier PID, un
démon qui ne démarre pas s'arrête sans toucher à celui d'un autre. Partie PHP (deamon_start, deamon_stop) : php/check_daemon_lifecycle.php.
Lancement depuis resources/ttscastd :  python -m unittest discover -s tests -t . """

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from tests.daemonLauncher import API_KEY, DAEMON, FakeJeedom, freePort, startDaemon, waitFor

LIFECYCLE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'php', 'check_daemon_lifecycle.php')


@unittest.skipIf(os.name == 'nt', 'démon : Linux seulement')
class DaemonLifecycleTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.pidFile = os.path.join(self.folder, 'deamon.pid')
        self.jeedom = FakeJeedom()
        self.addCleanup(self.jeedom.close)
        self.port = freePort()

    def start(self, **options) -> subprocess.Popen:
        daemon = startDaemon(self.folder, **{'port': self.port, 'callback': self.jeedom.url, **options})
        self.addCleanup(daemon.wait)
        self.addCleanup(daemon.kill)
        return daemon

    def startReady(self) -> subprocess.Popen:
        daemon = self.start()
        self.assertTrue(waitFor(lambda: os.path.exists(self.pidFile)), self.log())
        self.assertEqual(str(daemon.pid), self.writtenPid())
        return daemon

    def writtenPid(self) -> str:
        with open(self.pidFile, encoding='ascii') as file:
            return file.read().strip()

    def log(self) -> str:
        with open(os.path.join(self.folder, 'daemon.log'), encoding='utf-8') as file:
            return file.read()

    def assertStartFails(self, daemon: subprocess.Popen) -> None:
        self.assertEqual(1, daemon.wait(timeout=20), self.log())
        self.assertFalse(os.path.exists(self.pidFile))
        self.assertNotIn(b'daemonStarted', b''.join(self.jeedom.received))

    def testPortAnswersOnceThePidFileIsWritten(self):
        daemon = self.startReady()
        socket.create_connection(('127.0.0.1', self.port), timeout=1).close()
        self.assertTrue(waitFor(lambda: b'daemonStarted' in b''.join(self.jeedom.received)), self.log())

        daemon.terminate()
        self.assertEqual(0, daemon.wait(timeout=3), self.log())
        self.assertEqual(['daemon.log'], os.listdir(self.folder))

    def testSecondDaemonLeavesTheFirstOneRunning(self):
        first = self.startReady()
        self.assertEqual(1, self.start().wait(timeout=20), self.log())
        self.assertIsNone(first.poll())
        self.assertEqual(str(first.pid), self.writtenPid())

    def testUsedPortStopsTheDaemon(self):
        with socket.create_server(('127.0.0.1', self.port)):
            self.assertStartFails(self.start())

    def testKeyRefusedByJeedomStopsTheDaemon(self):
        self.assertStartFails(self.start(apiKey='AutreCle0000000000000000'))

    def testUnreachableJeedomStopsTheDaemon(self):
        self.assertStartFails(self.start(callback='http://127.0.0.1:1/'))

    def testRedirectedJeedomStopsTheDaemon(self):
        """ Un message redirigé perd son contenu : le démon ne pourrait rien transmettre """
        self.assertStartFails(self.start(callback=self.jeedom.url + 'moved'))


@unittest.skipUnless(shutil.which('php') and shutil.which('fuser') and os.name != 'nt', 'php ou fuser non installé')
class PhpLifecycleTest(unittest.TestCase):
    """ Vrais deamon_info, deamon_start et deamon_stop : un processus PHP par cas, tous en même temps """

    SCENARIOS = ('startStop', 'forgotten', 'double:0', 'double:300', 'double:1500', 'portUsed', 'pluginOnPort', 'outgoing', 'refusedKey', 'callbackKey')

    def runScenario(self, scenario: str) -> str:
        jeedom = FakeJeedom()
        folder = tempfile.mkdtemp(prefix='ttscast-lifecycle-')
        try:
            result = subprocess.run(['php', LIFECYCLE_SCRIPT, scenario, folder, jeedom.url, API_KEY, sys.executable, DAEMON],
                                    capture_output=True, text=True, timeout=60, check=False)
            return '' if (result.returncode, result.stdout) == (0, 'OK') else f'{scenario} : {result.stdout}{result.stderr}'
        finally:
            jeedom.close()
            shutil.rmtree(folder)

    def testLifecycle(self):
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual([], [failure for failure in pool.map(self.runScenario, self.SCENARIOS) if failure])

    def assertScriptPasses(self, name: str) -> None:
        script = os.path.join(os.path.dirname(LIFECYCLE_SCRIPT), name)
        result = subprocess.run(['php', script], capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((0, 'OK'), (result.returncode, result.stdout), result.stderr)

    def testRemovedDevice(self):
        """ Équipement supprimé : démon prévenu s'il tourne, rien d'envoyé s'il est arrêté """
        self.assertScriptPasses('check_remove.php')

    def testInstallMessages(self):
        """ Messages d'activation et de mise à jour, sans effacer les autres messages du plugin """
        self.assertScriptPasses('check_install_messages.php')

    def testInstallCleanup(self):
        """ Mise à jour : fichiers de développement laissés par les anciennes versions supprimés """
        self.assertScriptPasses('check_install_cleanup.php')


if __name__ == '__main__':
    unittest.main()
