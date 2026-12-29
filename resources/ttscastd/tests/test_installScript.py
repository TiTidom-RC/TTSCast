"""resources/install_apt.sh : une seule installation à la fois entre les plugins qui partagent /opt/pyenv, et Python incomplet recompilé.

Vrai script, avec de faux apt-get, python3, chown et pyenv : rien n'est installé.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'install_apt.sh'

# Python installé par pyenv : crée le venv, et répond à « -m pip » (dernière étape de pyenv)
FAKE_PYTHON = """#!/bin/bash
[ "$1" = --version ] && echo "Python @VERSION@"
if [ "$2" = venv ]; then
    mkdir -p "${@: -1}/bin" && cp "$0" "${@: -1}/bin/python3"
fi
exit 0
"""

FAKE_PYENV = """#!/bin/bash
[ "$1" = install ] || exit 0
target="$PYENV_ROOT/versions/$3"
[ -d "$target/bin" ] && exit 0
echo "compile" >> "@ROOT@/journal"
sleep 0.5
mkdir -p "$target/bin"
cp "@ROOT@/python" "$target/bin/python3"
"""


@unittest.skipUnless(shutil.which('flock') and shutil.which('bash'), 'Linux uniquement')
class InstallScriptTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='install-script-'))
        self.addCleanup(shutil.rmtree, self.root)
        self.source = SCRIPT.read_text(encoding='utf-8')
        found = re.search(r'^PYTHON_VERSION=(\S+)$', self.source, re.M)
        assert found is not None
        self.version = found[1]
        self.python = self.root / 'pyenv/versions' / self.version / 'bin/python3'
        self._program('python', FAKE_PYTHON.replace('@VERSION@', self.version))
        self._program('pyenv/bin/pyenv', FAKE_PYENV)
        self._program('bin/apt-get', '#!/bin/bash\necho "apt $PLUGIN" >> "@ROOT@/journal"\nsleep 0.05\n')
        self._program('bin/python3', '#!/bin/bash\necho "Python 3.11.2"\n')
        self._program('bin/chown', '#!/bin/bash\n')
        (self.root / 'journal').touch()

    def _program(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace('@ROOT@', str(self.root)), encoding='utf-8')
        path.chmod(0o755)

    def _start(self, plugin, timeout=30):
        """Script d'un plugin, dans son dossier : pyenv et verrou communs."""
        resources = self.root / plugin / 'resources'
        resources.mkdir(parents=True)
        content = self.source
        for name, value in (('PYENV_DIR', self.root / 'pyenv'), ('LOCK_FILE', self.root / 'lock'), ('LOCK_TIMEOUT', timeout)):
            content = re.sub(rf'^{name}=.*$', f'{name}={value}', content, flags=re.M)
        (resources / 'install_apt.sh').write_text(content, encoding='utf-8')
        environment = {**os.environ, 'PATH': f"{self.root / 'bin'}:{os.environ['PATH']}", 'PLUGIN': plugin}
        environment.pop('PYENV_ROOT', None)
        process = subprocess.Popen(['bash', str(resources / 'install_apt.sh'), str(resources / 'dependency')], env=environment,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(process.kill)
        return process

    def _journal(self):
        return (self.root / 'journal').read_text(encoding='utf-8').split('\n')[:-1]

    def testSimultaneousInstallationsRunOneAfterTheOther(self):
        processes = [self._start('first'), self._start('second')]
        outputs = [process.communicate(timeout=30)[0] for process in processes]

        self.assertEqual([0, 0], [process.returncode for process in processes], outputs)
        self.assertEqual(1, sum('WAITING' in output for output in outputs), outputs)
        self.assertEqual(1, self._journal().count('compile'))
        apt = [line for line in self._journal() if line.startswith('apt')]
        self.assertEqual(1, sum(before != after for before, after in zip(apt, apt[1:])), apt)

    def testEndlessWaitFails(self):
        with subprocess.Popen(['flock', str(self.root / 'lock'), 'sleep', '30']) as other:
            self.addCleanup(other.kill)
            while subprocess.run(['flock', '-n', str(self.root / 'lock'), 'true'], check=False).returncode == 0:
                pass
            process = self._start('late', timeout=1)
            output = process.communicate(timeout=20)[0]
            subprocess.run(['pkill', '-P', str(other.pid)], check=False)
            other.kill()

        self.assertEqual(1, process.returncode, output)
        self.assertIn('Install FAILED', output)
        self.assertEqual([], self._journal())
        self.assertFalse((self.root / 'late/resources/dependency').exists())

    def testIncompletePythonIsCompiledAgain(self):
        # Installation interrompue : python3 présent, pip absent
        self._program(self.python.relative_to(self.root), '#!/bin/bash\n[ "$2" != pip ]\n')
        process = self._start('plugin')
        output = process.communicate(timeout=30)[0]

        self.assertEqual(0, process.returncode, output)
        self.assertEqual(1, self._journal().count('compile'), output)
        self.assertEqual((self.root / 'python').read_text(encoding='utf-8'), self.python.read_text(encoding='utf-8'))

    def testCompletePythonIsKept(self):
        self._program(self.python.relative_to(self.root), FAKE_PYTHON.replace('@VERSION@', self.version))
        process = self._start('plugin')
        output = process.communicate(timeout=30)[0]

        self.assertEqual(0, process.returncode, output)
        self.assertEqual(0, self._journal().count('compile'), output)
        self.assertNotIn('WAITING', output)


if __name__ == '__main__':
    unittest.main()
