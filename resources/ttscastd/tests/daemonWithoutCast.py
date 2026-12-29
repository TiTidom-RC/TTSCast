""" Vrai démon (ttscastd.main), sans découverte ni recherche d'appareils : aucun appareil du réseau n'est contacté.
Lancé avec les arguments du démon par daemonLauncher.py et par php/check_daemon_lifecycle.php. """

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ttscastd  # noqa: E402


class NoZeroconf:
    def close(self):
        pass


class NoBrowser:
    def stop_discovery(self):
        pass


ttscastd.zeroconf.Zeroconf = NoZeroconf
ttscastd.pychromecast.get_chromecasts = lambda **options: NoBrowser()
ttscastd.Functions.scanChromeCast = lambda mode='UNKNOWN': None
ttscastd.main()
