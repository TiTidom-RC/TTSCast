# This file is part of Jeedom.
#
# Jeedom is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Jeedom is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Jeedom. If not, see <http://www.gnu.org/licenses/>.

import logging
try:
    import resource  # Linux uniquement : mesure de la consommation du démon (getResourcesUsage)
except ImportError:  # poste de développement Windows (tests) : le démon lui-même ne tourne que sous Linux
    resource = None
import sys
import os
import time
import hashlib
import traceback
import signal
import json
import argparse
import secrets
import threading
import datetime
import queue
import requests
import re
import errno
import wave
import io
import ipaddress
import itertools
import socket

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode, urlparse, parse_qs, quote, unquote
from uuid import UUID, uuid4

# Import pour Jeedom
try:
    # from jeedom.jeedom import *
    from jeedom.jeedom import jeedom_socket, jeedom_socket_handler, jeedom_utils, jeedom_com, JEEDOM_SOCKET_MESSAGE  # jeedom_serial
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing module jeedom.jeedom ::", e)
    sys.exit(1)

# Import pour Google Cloud TTS
try:
    from google.oauth2 import service_account
    from google.auth import exceptions as googleAuthErrors  # erreur réseau au renouvellement du jeton oauth2 : relancée par callGeminiWithRetry
    import google.cloud.texttospeech as googleCloudTTS
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing module Google Cloud TTS ::", e)
    sys.exit(1)

# Import pour PyChromeCast
try:
    import zeroconf
    import pychromecast
    from pychromecast import quick_play
    from pychromecast.controllers.media import MediaStatusListener
    from pychromecast.controllers.receiver import CastStatusListener
    from pychromecast.socket_client import ConnectionStatusListener
    from pychromecast.controllers import dashcast
    from pychromecast.controllers.multizone import MultizoneController, MultiZoneControllerListener
    from pychromecast.error import NotConnected, RequestFailed, RequestTimeout
    from pychromecast.dial import get_device_info, get_multizone_status, get_ssl_context
    from pychromecast.models import CastInfo, HostServiceInfo, MDNSServiceInfo
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing module PyChromecast ::", e)
    sys.exit(1)

# Import gTTS (Google Translate TTS)
try:
    from gtts import gTTS
except ImportError as e: 
    print("[DAEMON][IMPORT] Error: importing module gTTS ::", e)
    sys.exit(1)

# Import GenAI (Gemini)
try:
    import httpx2  # client HTTP de google-genai : erreurs de connexion relancées par callGeminiWithRetry
    from google import genai
    from google.genai import errors as genaiErrors
    from google.genai import types
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing modules for GenAI ::", e)
    sys.exit(1)

# Import traitement de texte (Markdown → plain text, strip emojis)
try:
    import markdown
    from bs4 import BeautifulSoup
    import emoji
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing modules for text processing ::", e)
    sys.exit(1)

# Import Piper TTS (optionnel — installé uniquement si l'utilisateur active Piper)
try:
    from piper_tts.voice import PiperVoice
    from piper_tts.config import SynthesisConfig
    _PIPER_AVAILABLE = True
except ImportError:
    PiperVoice = None
    SynthesisConfig = None
    _PIPER_AVAILABLE = False

# Import Config
try:
    from utils import Comm, Config
    import waitqueue
except ImportError as e:
    print("[DAEMON][IMPORT] Error: importing module config ::", e)
    sys.exit(1)


class Loops:
    # *** Boucle events from Jeedom ***
    @staticmethod
    def eventsFromJeedom(cycle=0.5):
        while not myConfig.IS_ENDING:
            try:
                raw = JEEDOM_SOCKET_MESSAGE.get(block=True, timeout=cycle)
            except queue.Empty:
                continue

            logging.debug("[DAEMON][SOCKET] Message received in socket JEEDOM_SOCKET_MESSAGE")

            try:
                message = json.loads(raw.decode('utf-8'))
                if not isinstance(message, dict) or 'cmd' not in message:
                    logging.error('[DAEMON][SOCKET] Message ignoré : objet JSON avec "cmd" attendu')
                    continue
                # Octets : avec du texte, compare_digest lève une erreur sur un caractère accentué au lieu de refuser
                if not secrets.compare_digest(str(message.get('apikey', '')).encode(), myConfig.apiKey.encode()):
                    logging.error('[DAEMON][SOCKET] Invalid apikey from socket (cmd :: %s)', message['cmd'])
                    continue

                # TODO ***** Gestion des messages reçus de Jeedom *****
                if message['cmd'] == 'action':
                    # TODO ***** Gestion des actions
                    logging.debug('[DAEMON][SOCKET] Action')
                    
                    if 'cmd_action' in message:
                        
                        # Traitement des actions (inclus les CustomCmd)
                        if message['cmd_action'] == 'ttstest':
                            logging.info('[DAEMON][SOCKET] Generate And Play Test TTS')

                            if all(keys in message for keys in ('ttsText', 'ttsGoogleName', 'ttsVoiceName', 'ttsLang', 'ttsEngine', 'ttsSpeed', 'ttsRSSSpeed', 'ttsRSSVoiceName', 'ttsGeminiVoiceName', 'ttsGeminiStyle', 'ttsSSML', 'ttsAI', 'ttsGemini', 'ttsStreaming', 'ttsPiperVoiceName')):
                                logging.debug('[DAEMON][SOCKET] Test TTS :: %s', message['ttsText'] + ' | ' + message['ttsGoogleName'] + ' | ' + message['ttsVoiceName'] + ' | ' + message['ttsLang'] + ' | ' + message['ttsEngine'] + ' | ' + message['ttsSpeed'] + ' | ' + message['ttsRSSVoiceName'] + ' | ' + message['ttsRSSSpeed'] + ' | ' + message['ttsSSML'] + ' | ' + message['ttsAI'] + ' | geminiVoice=' + message['ttsGeminiVoiceName'] + ' | geminiStyle=' + message['ttsGeminiStyle'] + ' | gemini=' + message['ttsGemini'] + ' | streaming=' + message['ttsStreaming'])
                                threading.Thread(target=TTSCast.generateTestTTS, args=[message['ttsText'], message['ttsGoogleName'], message['ttsVoiceName'], message['ttsRSSVoiceName'], message['ttsGeminiVoiceName'], message['ttsGeminiStyle'], message['ttsLang'], message['ttsEngine'], message['ttsPiperVoiceName'], message['ttsSpeed'], message['ttsRSSSpeed'], message['ttsSSML'], message['ttsAI'], message['ttsGemini'], message['ttsStreaming']]).start()
                            else:
                                logging.warning('[DAEMON][SOCKET] Test TTS :: Il manque des données pour traiter la commande.')
                        
                        elif message['cmd_action'] == 'tts':
                            # ══════════════════════════════════════════════════════════════════════
                            # SOCKET → WORKFLOW TTS : queue registration → thread → getTTS
                            # ══════════════════════════════════════════════════════════════════════
                            logging.info('[DAEMON][SOCKET] ════ Generate And Play TTS ════')
                    
                            if all(keys in message for keys in ('ttsText', 'ttsGoogleUUID', 'ttsVoiceName', 'ttsLang', 'ttsEngine', 'ttsSpeed', 'ttsOptions', 'ttsRSSSpeed', 'ttsRSSVoiceName', 'ttsGeminiVoiceName', 'ttsPiperVoiceName')):
                                logging.debug('[DAEMON][SOCKET] TTS :: %s', str(message))
                                # Enregistrement queue AVANT démarrage du thread — préserve l'ordre d'arrivée
                                _qr, _ticket = Functions.socketRegisterQueue(message['ttsGoogleUUID'], message.get('ttsOptions', ''), message.get('callerPid', None), 'TTS')
                                try:
                                    threading.Thread(target=TTSCast.getTTS, args=[message['ttsText'], message['ttsGoogleUUID'], message['ttsVoiceName'], message['ttsRSSVoiceName'], message['ttsGeminiVoiceName'], message['ttsLang'], message['ttsEngine'], message['ttsPiperVoiceName'], message['ttsSpeed'], message['ttsRSSSpeed'], message['ttsOptions'], message.get('cmdNotificationId', 0), _qr, _ticket]).start()
                                except Exception as _e:
                                    logging.error('[DAEMON][SOCKET] TTS :: Échec du démarrage du thread, libération du ticket de queue :: %s', _e)
                                    if _qr:
                                        Functions.waitQueueExit(_ticket)
                            else:
                                logging.warning('[DAEMON][SOCKET] TTS :: Il manque des données pour traiter la commande.')
                                
                        elif message['cmd_action'] == 'generatetts':
                            logging.info('[DAEMON][SOCKET] Generate TTS as Jeedom Engine')
                            
                            if all(keys in message for keys in ('ttsText', 'ttsFile', 'ttsVoiceName', 'ttsLang', 'ttsEngine', 'ttsSpeed', 'ttsOptions', 'ttsRSSSpeed', 'ttsRSSVoiceName', 'ttsGeminiVoiceName', 'ttsPiperVoiceName')):
                                logging.debug('[DAEMON][SOCKET] GenerateTTS :: %s', str(message))
                                threading.Thread(target=TTSCast.generateTTS, args=[message['ttsText'], message['ttsFile'], message['ttsVoiceName'], message['ttsRSSVoiceName'], message['ttsGeminiVoiceName'], message['ttsLang'], message['ttsEngine'], message['ttsPiperVoiceName'], message['ttsSpeed'], message['ttsRSSSpeed'], message['ttsOptions']]).start()
                            else:
                                logging.warning('[DAEMON][SOCKET] GenerateTTS :: Il manque des données pour traiter la commande.')
                        
                        elif (message['cmd_action'] == 'volumeset' and all(keys in message for keys in ('value', 'googleUUID'))):
                            logging.info('[DAEMON][SOCKET] Action :: VolumeSet = %s @ %s', message['value'], message['googleUUID'])
                            threading.Thread(target=Functions.mediaActions, args=[message['googleUUID'], message['value'], message['cmd_action']]).start()
                        
                        elif (message['cmd_action'] in ('volumeup', 'volumedown', 'media_pause', 'media_play', 'media_stop', 'media_next', 'media_quit', 'media_rewind', 'media_previous', 'mute_on', 'mute_off') and 'googleUUID' in message):
                            logging.info('[DAEMON][SOCKET] Action :: %s @ %s', message['cmd_action'], message['googleUUID'])
                            threading.Thread(target=Functions.mediaActions, args=[message['googleUUID'], '', message['cmd_action']]).start()
                            
                        elif (message['cmd_action'] in ('youtube', 'dashcast', 'radios', 'customradios', 'sounds', 'customsounds', 'media', 'start_app')):
                            # ══════════════════════════════════════════════════════════════════════
                            # SOCKET → WORKFLOW MEDIA : queue registration → thread → controllerActions
                            # ══════════════════════════════════════════════════════════════════════
                            logging.info('[DAEMON][SOCKET] ════ Media :: %s @ %s ════', message['cmd_action'], message['googleUUID'])
                            # Enregistrement queue AVANT démarrage du thread — préserve l'ordre d'arrivée
                            _qr, _ticket = Functions.socketRegisterQueue(message['googleUUID'], message.get('options', ''), message.get('callerPid', None), message['cmd_action'])
                            try:
                                threading.Thread(target=Functions.controllerActions, args=[message['googleUUID'], message['cmd_action'], message['value'], message['options'], _qr, _ticket]).start()
                            except Exception as _e:
                                logging.error('[DAEMON][SOCKET] Media :: Échec du démarrage du thread, libération du ticket de queue :: %s', _e)
                                if _qr:
                                    Functions.waitQueueExit(_ticket)

                elif message['cmd'] == 'purgettscache':
                    logging.info('[DAEMON][SOCKET] Purge TTS Cache')
                    
                    if 'days' in message:
                        threading.Thread(target=Functions.purgeCache, args=[message['days']]).start()
                    
                    else:
                        threading.Thread(target=Functions.purgeCache).start()
                        
                elif message['cmd'] == "addcast":
                    
                    if all(keys in message for keys in ('uuid', 'host', 'friendly_name')):
                        _uuid = UUID(message['uuid'])
                        _changes = []

                        if myCast.setIpHost(_uuid, message['host']):
                            _changes.append('host')

                        if _uuid not in myConfig.GCAST_UUID:
                            myConfig.GCAST_UUID.append(_uuid)
                            _changes.append('uuid')
                            myCast.castListeners(uuid=_uuid)
                        # deviceQueues[uuid] est créée paresseusement au premier enregistrement (waitQueueRegister) — pas d'init ici
                        
                        # Une seule ligne pour l'événement (au lieu d'une ligne par liste modifiée)
                        logging.debug(
                            '[DAEMON][SOCKET] Add Cast :: %s (%s) | fields = %s | IP_HOSTS (%d) | GCAST_UUID (%d)',
                            message['friendly_name'], message['host'], ', '.join(_changes) or 'none',
                            len(myConfig.IP_HOSTS), len(myConfig.GCAST_UUID)
                        )
                            
                elif message['cmd'] == "removecast":
                    if all(keys in message for keys in ('uuid', 'host', 'friendly_name')):
                        _uuid = UUID(message['uuid'])
                        _changes = []

                        if myCast.removeIpHost(_uuid):
                            _changes.append('host')
                        
                        if _uuid in myConfig.GCAST_UUID:
                            myConfig.GCAST_UUID.remove(_uuid)
                            _changes.append('uuid')
                            myCast.castRemove(uuid=_uuid)
                        
                        if message['uuid'] in myConfig.deviceQueues:
                            myConfig.deviceQueues.pop(message['uuid'], None)
                            _changes.append('deviceQueues')
                        
                        if message['uuid'] in myConfig.pluginSessions:
                            myConfig.pluginSessions.pop(message['uuid'], None)
                            _changes.append('pluginSessions')
                        
                        # Une seule ligne pour l'événement (au lieu d'une ligne par liste modifiée)
                        logging.debug(
                            '[DAEMON][SOCKET] Remove Cast :: %s (%s) | fields = %s | IP_HOSTS (%d) | GCAST_UUID (%d)',
                            message['friendly_name'], message['host'], ', '.join(_changes) or 'none',
                            len(myConfig.IP_HOSTS), len(myConfig.GCAST_UUID)
                        )
                        
                elif message['cmd'] == 'searchhosts':
                    # Scan (IP) : recherche dans un thread (une adresse qui ne répond pas peut prendre plusieurs secondes), résultat envoyé à Jeedom
                    _inputs = message.get('hosts', [])
                    threading.Thread(target=myCast.runHostSearch, args=(_inputs if isinstance(_inputs, list) else [],), name='HostSearch', daemon=True).start()

                elif message['cmd'] == "scanOn":
                    logging.debug('[DAEMON][SOCKET] ScanState = scanOn')
                    
                    myConfig.ScanMode = True
                    myConfig.ScanModeStart = int(time.time())
                    Comm.sendToJeedom.send_change_immediate({'scanState': 'scanOn'})  # type: ignore
                    
                elif message['cmd'] == "scanOff":
                    logging.debug('[DAEMON][SOCKET] ScanState = scanOff')
                    
                    myConfig.ScanMode = False
                    Comm.sendToJeedom.send_change_immediate({'scanState': 'scanOff'})  # type: ignore

                elif message['cmd'] == 'downloadpipermodel':
                    if 'voiceKey' in message:
                        logging.info('[DAEMON][SOCKET] Download Piper Model :: %s', message['voiceKey'])
                        threading.Thread(
                            target=PiperModelManager.downloadModelWithProgress,
                            args=[message['voiceKey'], myConfig.piperModelsDir, myConfig.piperVoicesCatalogPath, myConfig.piperTmpDir]
                        ).start()
                    else:
                        logging.warning('[DAEMON][SOCKET] Download Piper Model :: voiceKey manquant')

                elif message['cmd'] == 'refreshpipercatalog':
                    logging.info('[DAEMON][SOCKET] Refresh Piper Catalog')
                    threading.Thread(
                        target=PiperModelManager.fetchVoicesCatalog,
                        args=[myConfig.piperVoicesCatalogPath, True]
                    ).start()
                    
            except Exception as e:
                logging.error('[DAEMON][SOCKET] Send command to daemon error :: %s', e)
                logging.debug(traceback.format_exc())
        
    # *** Boucle principale infinie (daemon) ***
    @staticmethod
    def mainLoop(cycle=2):
        logging.info('[DAEMON][MAINLOOP] Starting MainLoop')
        
        # *** Thread pour les Event venant de Jeedom ***
        threading.Thread(target=Loops.eventsFromJeedom, args=(myConfig.cycleEvent,)).start()
        
        try:
            # Thread pour le browser (pychromecast)
            myConfig.NETCAST_ZCONF = zeroconf.Zeroconf()  # type: ignore
            # Adresses des équipements actifs (découverte par IP) transmises dès la création : la première interrogation les inclut
            myConfig.NETCAST_BROWSER = pychromecast.get_chromecasts(tries=None, retry_wait=5, timeout=30, blocking=False, callback=myCast.castCallBack, zeroconf_instance=myConfig.NETCAST_ZCONF, known_hosts=myCast.ipHostsList())  # type: ignore
            myCast.ipHostsApplied = set(myCast.ipHostsList())

            logging.info('[DAEMON][MAINLOOP][NETCAST] Listening for Chromecast events...')

            # Informer Jeedom que le démon est démarré
            Comm.sendToJeedom.send_change_immediate({'daemonStarted': '1'})  # type: ignore

            while not myConfig.IS_ENDING:
                try:
                    # *** Actions de la MainLoop ***
                    currentTime = int(time.time())
                    
                    # Arrêt du ScanMode au bout de 60 secondes
                    if (myConfig.ScanMode and (myConfig.ScanModeStart + myConfig.ScanModeTimeOut) <= currentTime):
                        myConfig.ScanMode = False
                        logging.info('[DAEMON][MAINLOOP] ScanMode END')
                        Comm.sendToJeedom.send_change_immediate({'scanState': 'scanOff'})  # type: ignore
                    # Heartbeat du démon
                    if ((myConfig.HeartbeatLastTime + myConfig.HeartbeatFrequency) <= currentTime):
                        logging.info('[DAEMON][MAINLOOP] Heartbeat = 1')
                        Comm.sendToJeedom.send_change_immediate({'heartbeat': '1'})  # type: ignore
                        myConfig.HeartbeatLastTime = currentTime
                        Functions.getResourcesUsage()
                    # Scan New Chromecast
                    if not myConfig.ScanPending:
                        if myConfig.ScanMode and (myConfig.ScanLastTime < myConfig.ScanModeStart):
                            threading.Thread(target=Functions.scanChromeCast, args=('ScanMode',)).start()
                        elif (myConfig.ScanLastTime + myConfig.ScanSchedule <= currentTime):
                            # Détail (GCAST Names, chromecasts scannés...) loggé en une seule entrée dans scanChromeCast
                            threading.Thread(target=Functions.scanChromeCast, args=('ScheduleMode',)).start()
                    else:
                        logging.debug('[DAEMON][MAINLOOP] ScanMode : SCAN PENDING !')
                    # Pause Cycle
                    time.sleep(cycle)
                except Exception as e:
                    logging.error('[DAEMON][MAINLOOP] Exception on MainLoop :: %s', e)
                    logging.debug(traceback.format_exc())    
                    shutdown(1)
        except KeyboardInterrupt:
            logging.info('[DAEMON][MAINLOOP] KeyboardInterrupt on MainLoop, Shutdown.')
            shutdown()
                    
class PiperModelManager:
    """
    Gère le catalogue des voix Piper (voices.json) et le téléchargement des modèles ONNX.
    """
    _catalog = {}

    @staticmethod
    def fetchVoicesCatalog(catalogPath, forceRefresh=False):
        """
        Charge le catalogue voices.json depuis le disque local ou le télécharge si absent/forcé.
        Met à jour le cache mémoire _catalog.
        Retourne le dict du catalogue (peut être vide si erreur).
        """
        if PiperModelManager._catalog and not forceRefresh:
            return PiperModelManager._catalog

        if not forceRefresh and os.path.isfile(catalogPath):
            try:
                with open(catalogPath, 'r', encoding='utf-8') as f:
                    PiperModelManager._catalog = json.load(f)
                logging.debug('[PIPER][CATALOG] Catalogue chargé (disque) :: %d voix', len(PiperModelManager._catalog))
                return PiperModelManager._catalog
            except Exception as e:
                logging.warning('[PIPER][CATALOG] Erreur lecture catalogue local :: %s', e)

        logging.info('[PIPER][CATALOG] Téléchargement du catalogue depuis HuggingFace...')
        try:
            resp = requests.get(
                myConfig.piperVoicesJsonUrl,
                headers={'User-Agent': 'TTSCast-Jeedom/1.0'},
                timeout=30
            )
            resp.raise_for_status()
            os.makedirs(os.path.dirname(catalogPath), exist_ok=True)
            with open(catalogPath, 'wb') as f:
                f.write(resp.content)
            PiperModelManager._catalog = resp.json()
            logging.info('[PIPER][CATALOG] Catalogue téléchargé :: %d voix', len(PiperModelManager._catalog))
            return PiperModelManager._catalog
        except Exception as e:
            logging.error('[PIPER][CATALOG] Impossible de télécharger le catalogue :: %s', e)
            return {}

    @staticmethod
    def checkModelSize(path, expectedSize):
        """
        Taille d'un fichier de voix reçu, comparée à celle du catalogue (0 si elle n'y est pas : fichier vide refusé seulement).
        Lève RuntimeError : un fichier vide ou incomplet, une fois en place, ne serait plus jamais retéléchargé.
        """
        size = os.path.getsize(path)
        if size == 0 or (expectedSize and size != expectedSize):
            raise RuntimeError(f'{size} octets reçus, {expectedSize or "au moins 1"} attendus (réessayez, ou rafraîchissez le catalogue des voix)')

    @staticmethod
    def ensureModel(voiceKey, modelsDir, catalogPath):
        """
        Vérifie la présence des fichiers modèle ONNX. Les télécharge si absents (lazy download).
        Retourne (onnx_path, config_path) ou lève RuntimeError.
        """
        onnxPath = os.path.join(modelsDir, f'{voiceKey}.onnx')
        configPath = os.path.join(modelsDir, f'{voiceKey}.onnx.json')

        if os.path.isfile(onnxPath) and os.path.isfile(configPath):
            return onnxPath, configPath

        logging.warning('[PIPER][MODEL] Modèle absent, téléchargement (lazy) :: %s', voiceKey)
        catalog = PiperModelManager.fetchVoicesCatalog(catalogPath)
        if not catalog:
            raise RuntimeError(f'Catalogue Piper indisponible — impossible de télécharger {voiceKey}')

        voiceInfo = catalog.get(voiceKey)
        if voiceInfo is None:
            raise RuntimeError(f'Voix Piper inconnue dans le catalogue :: {voiceKey}')

        os.makedirs(modelsDir, exist_ok=True)
        files = voiceInfo.get('files', {})

        for suffix, localPath in [('.onnx', onnxPath), ('.onnx.json', configPath)]:
            if os.path.isfile(localPath):
                continue
            remoteKey = next((k for k in files if k.endswith(suffix)), None)
            if remoteKey is None:
                raise RuntimeError(f'Fichier {suffix} introuvable dans le catalogue pour {voiceKey}')

            url = f'{myConfig.piperBaseHfUrl}/{remoteKey}'
            sizeBytes = files[remoteKey].get('size_bytes', 0)
            logging.info('[PIPER][MODEL] Téléchargement %s (%d Mo)...', os.path.basename(localPath), sizeBytes // 1024 // 1024)

            tmpPath = localPath + '.tmp'
            try:
                with requests.get(url, headers={'User-Agent': 'TTSCast-Jeedom/1.0'}, stream=True, timeout=300) as r:
                    r.raise_for_status()
                    with open(tmpPath, 'wb') as f:
                        for chunk in r.iter_content(chunk_size=65536):
                            f.write(chunk)
                PiperModelManager.checkModelSize(tmpPath, sizeBytes)
                os.rename(tmpPath, localPath)
                logging.info('[PIPER][MODEL] Téléchargement terminé :: %s', os.path.basename(localPath))
            except Exception as e:
                if os.path.isfile(tmpPath):
                    try:
                        os.remove(tmpPath)
                    except OSError:
                        pass
                raise RuntimeError(f'Échec téléchargement {os.path.basename(localPath)} :: {e}') from e

        return onnxPath, configPath

    @staticmethod
    def downloadModelWithProgress(voiceKey, modelsDir, catalogPath, tmpDir):
        """
        Télécharge un modèle en écrivant la progression dans un fichier JSON.
        Utilisé par la commande socket downloadpipermodel (déclenché depuis l'UI).
        Fichier de progression : <tmpDir>/piper_download_<voiceKey>.json
        """
        progressFile = os.path.join(tmpDir, f'piper_download_{voiceKey}.json')

        def _write(status, received=0, total=0, message=''):
            try:
                with open(progressFile, 'w', encoding='utf-8') as f:
                    json.dump({'status': status, 'received': received, 'total': total, 'message': message}, f)
            except Exception:
                pass

        try:
            os.makedirs(tmpDir, exist_ok=True)
            _write('starting')

            catalog = PiperModelManager.fetchVoicesCatalog(catalogPath)
            if not catalog:
                _write('error', message='Catalogue indisponible')
                return

            voiceInfo = catalog.get(voiceKey)
            if voiceInfo is None:
                _write('error', message=f'Voix inconnue :: {voiceKey}')
                return

            os.makedirs(modelsDir, exist_ok=True)
            files = voiceInfo.get('files', {})

            for suffix in ['.onnx', '.onnx.json']:
                localPath = os.path.join(modelsDir, f'{voiceKey}{suffix}')
                if os.path.isfile(localPath):
                    continue

                remoteKey = next((k for k in files if k.endswith(suffix)), None)
                if remoteKey is None:
                    _write('error', message=f'Fichier {suffix} introuvable dans le catalogue')
                    return

                url = f'{myConfig.piperBaseHfUrl}/{remoteKey}'
                total = files[remoteKey].get('size_bytes', 0)
                received = 0
                tmpPath = localPath + '.tmp'

                try:
                    with requests.get(url, headers={'User-Agent': 'TTSCast-Jeedom/1.0'}, stream=True, timeout=300) as r:
                        r.raise_for_status()
                        _lastWrite = 0.0
                        with open(tmpPath, 'wb') as f:
                            for chunk in r.iter_content(chunk_size=65536):
                                f.write(chunk)
                                received += len(chunk)
                                _now = time.time()
                                if _now - _lastWrite >= 1.0:
                                    _write('downloading', received, total)
                                    _lastWrite = _now
                    PiperModelManager.checkModelSize(tmpPath, total)
                    os.rename(tmpPath, localPath)
                except Exception as e:
                    if os.path.isfile(tmpPath):
                        try:
                            os.remove(tmpPath)
                        except OSError:
                            pass
                    _write('error', message=str(e))
                    return

            _write('done')
            logging.info('[PIPER][MODEL] Téléchargement terminé (UI) :: %s', voiceKey)

        except Exception as e:
            logging.error('[PIPER][MODEL] Erreur downloadModelWithProgress :: %s', e)
            _write('error', message=str(e))


class TTSCast:
    """ Class TTS Cast """

    @staticmethod
    def jeedomTTS(ttsText, ttsLang):
        filecontent = None
        try:
            ttsFullURI = f'{myConfig.ttsWebSrvJeeTTS}tts.php'
            logging.debug('[DAEMON][JeedomTTS] ttsFullURI :: %s', ttsFullURI)
            logging.debug('[DAEMON][JeedomTTS] ttsText Length :: %d', len(ttsText))
            
            ttsHeaders = {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'}
            ttsParams = {
                'apikey': myConfig.apiTTSKey,
                'voice': ttsLang,
                'path': 1,
                'text': ttsText
            }
            
            response = requests.post(ttsFullURI, headers=ttsHeaders, data=urlencode(ttsParams), timeout=30, verify=False)
            
            if response.status_code != requests.codes.ok:
                logging.error('[DAEMON][JeedomTTS] Status Code Error :: %s (%s)', response.status_code, response.reason)
            else:
                # Jeedom tts.php retourne toujours un chemin de fichier (path=1).
                # On décode proprement la réponse et on strip tout whitespace parasite
                # (newline, BOM…) avant d'appeler os.path.exists pour éviter les faux négatifs.
                ttsFilePath = response.content.decode('utf-8', errors='replace').strip()
                logging.debug('[DAEMON][JeedomTTS] ttsFilePath (Jeedom) :: %s', ttsFilePath)
                if os.path.exists(ttsFilePath):
                    logging.debug('[DAEMON][JeedomTTS] Response is a FilePath. Downloading Content Now.')
                    with open(ttsFilePath, 'rb') as fc:
                        filecontent = fc.read()
                else:
                    logging.error('[DAEMON][JeedomTTS] Fichier TTS (Jeedom) introuvable (pico/espeak absent ou en erreur, ou réponse invalide) :: %s | lang : %s | extrait : %s', ttsFilePath, ttsLang, repr(ttsText[:80]))
        except Exception as e:
            logging.error('[DAEMON][JeedomTTS] Erreur lors de la récupération du fichier TTS :: %s | lang : %s | extrait : %s', e, ttsLang, repr(ttsText[:80]))
            logging.debug(traceback.format_exc())
            filecontent = None
        return filecontent

    @staticmethod
    def voiceRSS(ttsText, ttsLang, ttsSpeed='0', ttsSSML=False):
        filecontent = None
        try:
            ttsLangCode = "-".join(ttsLang.split("-")[:2])
            ttsVoiceName = ttsLang.split("-")[2:][0]
            ttsUseSSML = 'true' if ttsSSML else 'false'
            
            logging.debug('[DAEMON][VoiceRSS] LanguageCode / VoiceName :: %s / %s', ttsLangCode, ttsVoiceName)
            
            ttsHeaders = {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'}
            
            # TODO Formats disponibles pour VoiceRSS : 16khz_16bit_mono ? 22khz_8bit_mono ? 22khz_16bit_mono ? 24khz_8bit_mono ? 24khz_16bit_mono ? 32khz_8bit_mono ? 32khz_16bit_mono ? 44khz_8bit_mono ? 44khz_16bit_mono ? 48khz_8bit_mono ? 48khz_16bit_mono ?  
            ttsParams = {
                "key": myConfig.apiRSSKey,
                "hl": ttsLangCode,
                "v": ttsVoiceName,
                "src": ttsText,
                "r": ttsSpeed,
                "c": 'mp3',
                "f": '16khz_16bit_mono',
                "ssml": ttsUseSSML,
                "b64": 'false'
            }
            
            response = requests.post(myConfig.ttsVoiceRSSUrl, headers=ttsHeaders, data=urlencode(ttsParams), timeout=30, verify=True)
            
            if response.status_code != requests.codes.ok:
                logging.warning('[DAEMON][VoiceRSS] Status Code Error :: %s (%s)', response.status_code, response.reason)
            elif len(response.content) < 2 or not (response.content.startswith(b'ID3') or (response.content[0] == 0xFF and response.content[1] >= 0xE0)):
                # Vérification positive des magic bytes MP3 (ID3v2 ou sync frame MPEG).
                # Couvre : réponse vide, erreur API texte (ex: "ERROR: 1 - ..."), HTML inattendu, etc.
                logging.warning('[DAEMON][VoiceRSS] Réponse invalide (non-MP3) :: %s', response.content[:80].decode('utf-8', errors='replace').strip())
            else:
                filecontent = response.content
        except Exception as e:
            logging.error('[DAEMON][VoiceRSS] Erreur lors de la récupération du fichier TTS :: %s | voix : %s | extrait : %s', e, ttsVoiceName, repr(ttsText[:80]))
            logging.debug(traceback.format_exc())
            filecontent = None
        return filecontent

    @staticmethod
    def _sendTTSResult(text, isTest, googleUUID='', cmdNotificationId=0, cmdOpts=None):
        if isTest:
            Comm.sendToJeedom.send_change_immediate({'ttsTestResult': text})  # type: ignore
            logging.debug('[DAEMON][TTS] ttsTestResult envoyé')
        elif googleUUID:
            Comm.sendToJeedom.send_change_immediate({'ttsLastMessage': {googleUUID: text}})  # type: ignore
            logging.debug('[DAEMON][TTS] ttsLastMessage envoyé :: UUID=%s', googleUUID)
        if cmdNotificationId:
            Comm.sendToJeedom.send_change_immediate({  # type: ignore
                'ttsNotifyResult': {
                    'googleUUID':        googleUUID,
                    'cmdNotificationId': cmdNotificationId,
                    'reformulatedText':  text,
                    'cmdOptions':        cmdOpts or {},
                }
            })
            logging.debug('[DAEMON][TTS] ttsNotifyResult envoyé :: cmdNotificationId=%s', cmdNotificationId)

    @staticmethod
    def generateTestTTS(ttsText, ttsGoogleName, ttsVoiceName, ttsRSSVoiceName, ttsGeminiVoiceName, ttsGeminiStyle, ttsLang, ttsEngine, ttsPiperVoiceName, ttsSpeed='1.0', ttsRSSSpeed='0', ttsSSML='0', ttsAI='0', ttsGemini='0', ttsStreaming='0'):
        # Override moteur si test Gemini TTS activé
        if ttsGemini == '1' and myConfig.geminiTTSEnabled:
            ttsEngine = 'geminitts'

        logging.debug('[DAEMON][TestTTS] Param TTSEngine :: %s', ttsEngine)
        
        logging.debug('[DAEMON][TestTTS] Check des répertoires')
        cachePath = myConfig.ttsCacheFolderWeb
        symLinkPath = myConfig.ttsCacheFolderTmp
        ttsSrvWeb = myConfig.ttsWebSrvCache
        
        _aiCustomSysPrompt = myConfig.aiCustomSysPrompt if myConfig.aiUseCustomSysPrompt else None
        _aiReformulatedText = None
        
        try:
            os.stat(symLinkPath)
        except Exception:
            os.mkdir(symLinkPath)
        try:
            os.stat(cachePath)
        except Exception:
            os.symlink(symLinkPath, cachePath)
        
        if ttsEngine == "gcloudtts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = gcloudtts')
            logging.debug('[DAEMON][TestTTS] Import de la clé API :: %s', myConfig.secretMask)
            if myConfig.gCloudApiKey != 'noKey':
                credentials = service_account.Credentials.from_service_account_file(os.path.join(myConfig.configFullPath, myConfig.gCloudApiKey))

                logging.debug('[DAEMON][TestTTS] Test et génération du fichier TTS (mp3/wav)')
                _ext = ".wav" if myConfig.gCloudAudioEncoding == "LINEAR16" else ".mp3"
                raw_filename = ttsText + "|gCloudTTS|" + ttsVoiceName + "|" + ttsSpeed + "|" + ttsSSML + "|" + myConfig.gCloudAudioEncoding
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + _ext
                filepath = os.path.join(symLinkPath, filename)
                
                logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)
                
                if not os.path.isfile(filepath) or myConfig.ttsDisableCache or ttsAI == '1':
                    language_code = "-".join(ttsVoiceName.split("-")[:2])
                    logging.debug('[DAEMON][TestTTS] LanguageCode :: %s', language_code)
                    if ttsSSML == '1':
                        logging.debug('[DAEMON][TestTTS] Génération du TTS avec SSML')
                        text_input = googleCloudTTS.SynthesisInput(ssml=ttsText)
                    elif ttsAI == '1':
                        ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                        if ttsAIText is not None:
                            logging.debug('[DAEMON][TestTTS] Génération du TTS avec IA')
                            if myConfig.appConvertSingleQuote:
                                ttsAIText = Functions.convertSingleQuoteToDoubleQuote(ttsAIText, True, "TestTTS")
                            _aiReformulatedText = ttsAIText
                            TTSCast._sendTTSResult(_aiReformulatedText, True)
                            text_input = googleCloudTTS.SynthesisInput(text=Functions.markdownToPlainText(ttsAIText))
                        else:
                            logging.warning('[DAEMON][TestTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                            if myConfig.appConvertSingleQuote:
                                ttsText = Functions.convertSingleQuoteToDoubleQuote(ttsText, True, "TestTTS")
                            text_input = googleCloudTTS.SynthesisInput(text=ttsText)
                    else:
                        logging.debug('[DAEMON][TestTTS] Génération du TTS')
                        if myConfig.appConvertSingleQuote:
                            ttsText = Functions.convertSingleQuoteToDoubleQuote(ttsText, True, "TestTTS")
                        text_input = googleCloudTTS.SynthesisInput(text=ttsText)
                    voice_params = googleCloudTTS.VoiceSelectionParams(language_code=language_code, name=ttsVoiceName)
                    # TODO Ajouter les effets possibles : https://cloud.google.com/text-to-speech/docs/audio-profiles
                    # Effets possibles : 'headphone-class-device', 'small-bluetooth-speaker-class-device', 'medium-bluetooth-speaker-class-device', 'large-home-entertainment-class-device', 'large-automotive-class-device', 'telephony-class-application'
                    # Audio encoding possibles : LINEAR16, OGG_OPUS, MP3
                    # Sample rate possibles : 8000, 16000, 22050, 24000, 44100, 48000
                    
                    if myConfig.gCloudAudioEncoding == "LINEAR16":
                        _audio_encoding = googleCloudTTS.AudioEncoding.LINEAR16
                    else:
                        _audio_encoding = googleCloudTTS.AudioEncoding.MP3

                    _useLinear16 = (_audio_encoding == googleCloudTTS.AudioEncoding.LINEAR16)

                    audio_config = googleCloudTTS.AudioConfig(
                        audio_encoding=_audio_encoding,
                        sample_rate_hertz=myConfig.gCloudSampleRate if _useLinear16 else None,
                        effects_profile_id=['medium-bluetooth-speaker-class-device'],
                        speaking_rate=float(ttsSpeed)
                    )

                    client = googleCloudTTS.TextToSpeechClient(credentials=credentials)
                    response = client.synthesize_speech(input=text_input, voice=voice_params, audio_config=audio_config, timeout=myConfig.ttsRequestTimeout)

                    with open(filepath, "wb") as out:
                        if _useLinear16:
                            with wave.open(out, 'wb') as wav_file:
                                wav_file.setnchannels(1)  # Mono
                                wav_file.setsampwidth(2)  # 16-bit
                                wav_file.setframerate(myConfig.gCloudSampleRate)
                                wav_file.writeframes(response.audio_content)
                        else:
                            out.write(response.audio_content)
                        logging.debug('[DAEMON][TestTTS] Fichier TTS généré :: %s', filepath)
                else:
                    logging.debug('[DAEMON][TestTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                
                if _aiReformulatedText is None:
                    TTSCast._sendTTSResult(ttsText, True)
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                _mimeType = "audio/wav" if myConfig.gCloudAudioEncoding == "LINEAR16" else "audio/mpeg"

                res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName, mimeType=_mimeType)
                logging.debug('[DAEMON][TestTTS] Diffusion :: url=%s | résultat=%s', urlFileToPlay, str(res))
            else:
                logging.warning('[DAEMON][TestTTS] Clé API (Google Cloud TTS) invalide :: ' + myConfig.gCloudApiKey)
        
        elif ttsEngine == "gtranslatetts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = gtranslatetts')
            raw_filename = ttsText + "|gTTS|" + ttsLang
            filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
            filepath = os.path.join(symLinkPath, filename)
            logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)
            
            if not os.path.isfile(filepath) or myConfig.ttsDisableCache or ttsAI == '1':
                langToTTS = ttsLang.split('-')[0]
                try:
                    if ttsAI == '1':
                        ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                        if ttsAIText is not None:
                            logging.debug('[DAEMON][TestTTS] Génération du TTS avec IA')
                            _aiReformulatedText = ttsAIText
                            TTSCast._sendTTSResult(_aiReformulatedText, True)
                            ttsText = Functions.markdownToPlainText(ttsAIText)
                        else:
                            logging.warning('[DAEMON][TestTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                    client = gTTS(ttsText, lang=langToTTS, timeout=myConfig.ttsRequestTimeout)
                    client.save(filepath)
                except Exception as e:
                    if os.path.isfile(filepath):
                        try:
                            os.remove(filepath)
                        except OSError:
                            pass
                    logging.warning('[DAEMON][TestTTS] Erreur API Google Translate :: %s | lang : %s | extrait : %s', e, ttsLang, repr(ttsText[:80]))
            else:
                logging.debug('[DAEMON][TestTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
            
            if _aiReformulatedText is None:
                TTSCast._sendTTSResult(ttsText, True)
            urlFileToPlay = f'{ttsSrvWeb}{filename}'
            
            res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName)
            logging.debug('[DAEMON][TestTTS] Diffusion :: url=%s | résultat=%s', urlFileToPlay, str(res))
        
        elif ttsEngine == "jeedomtts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = jeedomtts')
            raw_filename = ttsText + "|JeedomTTS|" + ttsLang
            filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
            filepath = os.path.join(symLinkPath, filename)
            logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)

            if not os.path.isfile(filepath) or myConfig.ttsDisableCache or ttsAI == '1':
                if ttsAI == '1':
                    ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                    if ttsAIText is not None:
                        logging.debug('[DAEMON][TestTTS] Génération du TTS avec IA')
                        _aiReformulatedText = ttsAIText
                        TTSCast._sendTTSResult(_aiReformulatedText, True)
                        ttsText = Functions.markdownToPlainText(ttsAIText)
                    else:
                        logging.warning('[DAEMON][TestTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                ttsResult = TTSCast.jeedomTTS(ttsText, ttsLang)
                if ttsResult is not None:
                    with open(filepath, 'wb') as f:
                        f.write(ttsResult)
                else:
                    logging.error('[DAEMON][TestTTS] Erreur JeedomTTS :: aucun fichier audio généré — lang : %s — extrait : %s', ttsLang, repr(ttsText[:80]))
                    return False
            else:
                logging.debug('[DAEMON][TestTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
            
            if _aiReformulatedText is None:
                TTSCast._sendTTSResult(ttsText, True)
            urlFileToPlay = f'{ttsSrvWeb}{filename}'
            
            res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName)
            logging.debug('[DAEMON][TestTTS] Diffusion :: url=%s | résultat=%s', urlFileToPlay, str(res))
        elif ttsEngine == "voicersstts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = voicersstts')
            logging.debug('[DAEMON][TestTTS] Import de la clé API :: %s', myConfig.secretMask)
            if myConfig.apiRSSKey != 'noKey':
                raw_filename = ttsText + "|VoiceRSSTTS|" + ttsRSSVoiceName + "|" + ttsRSSSpeed + "|" + ttsSSML
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
                filepath = os.path.join(symLinkPath, filename)
                logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)

                if not os.path.isfile(filepath) or myConfig.ttsDisableCache or (ttsAI == '1' and ttsSSML == '0'):
                    if ttsAI == '1' and ttsSSML == '0':
                        ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                        if ttsAIText is not None:
                            logging.debug('[DAEMON][TestTTS] Génération du TTS avec IA')
                            _aiReformulatedText = ttsAIText
                            TTSCast._sendTTSResult(_aiReformulatedText, True)
                            ttsText = Functions.markdownToPlainText(ttsAIText)
                        else:
                            logging.warning('[DAEMON][TestTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                    ttsResult = TTSCast.voiceRSS(ttsText, ttsRSSVoiceName, ttsRSSSpeed, True if ttsSSML == '1' else False)
                    if ttsResult is not None:
                        with open(filepath, 'wb') as f:
                            f.write(ttsResult)
                    else:
                        logging.warning('[DAEMON][TestTTS] Erreur VoiceRSS :: sortie incorrecte — voix : %s — extrait : %s', ttsRSSVoiceName, repr(ttsText[:80]))
                else:
                    logging.debug('[DAEMON][TestTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                
                if _aiReformulatedText is None:
                    TTSCast._sendTTSResult(ttsText, True)
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                
                res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName)
                logging.debug('[DAEMON][TestTTS] Diffusion :: url=%s | résultat=%s', urlFileToPlay, str(res))
            else:
                logging.warning('[DAEMON][TestTTS] Clé API (Voice RSS) invalide :: ' + myConfig.apiRSSKey)

        elif ttsEngine == "geminitts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = geminitts')
            # Pas de cache pour Gemini TTS : sortie LLM non déterministe, toujours régénérer
            raw_filename = ttsText + "|GeminiTTS|" + ttsGeminiVoiceName + "|" + myConfig.geminiTTSModel
            filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".wav"
            filepath = os.path.join(symLinkPath, filename)
            logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)

            _textToSynth = ttsText
            if ttsAI == '1':
                ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                if ttsAIText is not None:
                    logging.debug('[DAEMON][TestTTS] Génération Gemini TTS avec IA')
                    _aiReformulatedText = ttsAIText
                    TTSCast._sendTTSResult(_aiReformulatedText, True)
                    _textToSynth = Functions.markdownToPlainText(ttsAIText)
                else:
                    logging.warning('[DAEMON][TestTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
            if myConfig.appConvertSingleQuote:
                _textToSynth = Functions.convertSingleQuoteToDoubleQuote(_textToSynth, True, "TestTTS")
            _effectiveStyle = ttsGeminiStyle if ttsGeminiStyle else myConfig.geminiTTSStyle

            if _aiReformulatedText is None:
                TTSCast._sendTTSResult(ttsText, True)

            if ttsStreaming == '1':
                logging.debug('[DAEMON][TestTTS] Mode streaming activé pour Gemini TTS')
                _t = time.time()
                logging.info('[TIMING][GeminiStream] t0_start :: %.3f (%s)', _t, datetime.datetime.fromtimestamp(_t).strftime('%H:%M:%S.') + f'{int((_t % 1) * 1000):03d}')
                prefetch = TTSCast.geminiTTS(_textToSynth, ttsGeminiVoiceName, _effectiveStyle, streaming=True)
                if prefetch is None:
                    logging.error('[DAEMON][TestTTS] GeminiTTS streaming :: échec de la pré-lecture | voix : %s | extrait : %s', ttsGeminiVoiceName, repr(_textToSynth[:80]))
                    return
                streamIter, firstChunkBytes, sampleRate, channels, streamClient = prefetch
                streamMimeType = 'audio/wav'  # Le proxy envoie un stream WAV RIFF (PCM LE 16-bit)
                streamDir = myConfig.ttsStreamFolderTmp
                os.makedirs(streamDir, exist_ok=True)
                pipeName = str(uuid4()) + '.l16'
                pipePath = os.path.join(streamDir, pipeName)
                os.mkfifo(pipePath)  # type: ignore[attr-defined]  # POSIX only — cible Debian
                pipeUrl = f'{myConfig.ttsWebSrvMediaProxy}?type=stream&file={pipeName}&rate={sampleRate}&channels={channels}'
                logging.debug('[DAEMON][TestTTS] Pipe créé :: %s | URL :: %s', pipePath, pipeUrl)
                threading.Thread(target=TTSCast.geminiTTSStream, args=[streamIter, firstChunkBytes, sampleRate, channels, pipePath, filepath, streamClient]).start()
                _t = time.time()
                logging.info('[TIMING][GeminiStream] t1_castStart :: %.3f (%s)', _t, datetime.datetime.fromtimestamp(_t).strftime('%H:%M:%S.') + f'{int((_t % 1) * 1000):03d}')
                res = TTSCast.castToGoogleHome(pipeUrl, ttsGoogleName, mimeType=streamMimeType, streamType='LIVE')
            else:
                audioBytes = TTSCast.geminiTTS(_textToSynth, ttsGeminiVoiceName, _effectiveStyle)
                if isinstance(audioBytes, bytes):
                    with open(filepath, 'wb') as out:
                        out.write(audioBytes)
                    logging.debug('[DAEMON][TestTTS] Fichier TTS Gemini généré :: %s', filepath)
                else:
                    logging.error('[DAEMON][TestTTS] Echec de la génération Gemini TTS — voix : %s — extrait : %s', ttsGeminiVoiceName, repr(_textToSynth[:80]))
                    return
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                logging.debug('[DAEMON][TestTTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName, mimeType='audio/wav')

            logging.debug('[DAEMON][TestTTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))

        elif ttsEngine == "pipertts":
            logging.debug('[DAEMON][TestTTS] TTSEngine = pipertts')
            _piperVoice = ttsPiperVoiceName or myConfig.piperVoiceName
            if not _piperVoice:
                logging.error('[DAEMON][TestTTS] Piper TTS : aucune voix configurée.')
                return False
            _textToSynth = ttsText
            if ttsAI == '1':
                ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt)
                if ttsAIText is not None:
                    logging.debug('[DAEMON][TestTTS] Génération Piper TTS avec IA')
                    _aiReformulatedText = ttsAIText
                    TTSCast._sendTTSResult(_aiReformulatedText, True)
                    _textToSynth = Functions.markdownToPlainText(ttsAIText)
                else:
                    logging.warning('[DAEMON][TestTTS] Erreur IA. Génération Piper TTS sans IA (Backup)')
            _piperSpeakerId = TTSCast.resolvePiperSpeaker(None, _piperVoice, '[DAEMON][TestTTS]')
            raw_filename = _textToSynth + '|PiperTTS|' + _piperVoice + '|' + str(_piperSpeakerId) + '|' + str(myConfig.piperSentenceSilence)
            filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + '.wav'
            filepath = os.path.join(symLinkPath, filename)
            logging.debug('[DAEMON][TestTTS] Nom du fichier à générer :: %s', filepath)
            if not os.path.isfile(filepath) or myConfig.ttsDisableCache or ttsAI == '1':
                audioBytes = TTSCast.piperTTS(_textToSynth, _piperVoice, _piperSpeakerId)
                if isinstance(audioBytes, bytes):
                    with open(filepath, 'wb') as f:
                        f.write(audioBytes)
                    logging.debug('[DAEMON][TestTTS] Fichier WAV Piper généré :: %s', filepath)
                else:
                    logging.error('[DAEMON][TestTTS] Échec synthèse Piper — voix : %s', _piperVoice)
                    return False
            else:
                logging.debug('[DAEMON][TestTTS] Cache Piper — fichier existant :: %s', filepath)
            if _aiReformulatedText is None:
                TTSCast._sendTTSResult(ttsText, True)
            urlFileToPlay = f'{ttsSrvWeb}{filename}'
            res = TTSCast.castToGoogleHome(urlFileToPlay, ttsGoogleName, mimeType='audio/wav')
            logging.debug('[DAEMON][TestTTS] Diffusion :: url=%s | résultat=%s', urlFileToPlay, str(res))

    @staticmethod
    def generateTTS(ttsText, ttsFile, ttsVoiceName, ttsRSSVoiceName, ttsGeminiVoiceName, ttsLang, ttsEngine, ttsPiperVoiceName, ttsSpeed='1.0', ttsRSSSpeed='0', ttsOptions=None):
        """
        Génère un fichier audio TTS à la demande du Core Jeedom (TTSCast utilisé comme moteur TTS natif).

        Appelé via socket 'generatetts' → ttscast::generateTTS() PHP → hook tts() du Core.
        Le fichier résultant est écrit à l'emplacement ttsFile et le Core attend sa création.
        """
        try:
            if not ttsOptions:
                ttsOptions = None

            # Override moteur si Gemini TTS est le moteur par défaut
            if myConfig.geminiTTSDefault and myConfig.geminiTTSEnabled:
                ttsEngine = 'geminitts'

            _useAI = myConfig.aiDefault if myConfig.aiEnabled else False
            _aiCustomTone = None
            _aiCustomSysPrompt = myConfig.aiCustomSysPrompt if (myConfig.aiEnabled and myConfig.aiUseCustomSysPrompt) else None
            _aiCustomModel = None
            _aiCustomThinking = None
            _ttsModel = None
            _useSSML = False
            _silenceBefore = None
            _ttsGeminiStyle = myConfig.geminiTTSStyle
            _piperSpeakerOption = None

            try:
                if (ttsOptions is not None):
                    options_json = json.loads("{" + ttsOptions + "}")

                    # AI
                    if myConfig.aiEnabled:
                        _useAI = Functions.parseBoolOption(options_json.get('genai', myConfig.aiDefault))
                        _aiCustomTone = options_json.get('aitone', None)
                        _aiCustomSysPrompt = options_json.get('aisysprompt', myConfig.aiCustomSysPrompt if myConfig.aiUseCustomSysPrompt else None)
                        _aiCustomModel = options_json.get('aimodel', None)
                        _aiCustomThinking = options_json.get('aithinking', None)
                    # SSML
                    _useSSML = Functions.parseBoolOption(options_json.get('ssml', False))
                    # Before
                    _silenceBefore = options_json.get('before', None)
                    # Gemini TTS Style
                    _ttsGeminiStyle = options_json.get('style', _ttsGeminiStyle)
                    # Gemini TTS Model override (par notification)
                    _ttsModel = options_json.get('ttsmodel', None)
                    # Engine override (par notification)
                    _requestedEngine = options_json.get('engine', None)
                    if _requestedEngine is not None:
                        if _requestedEngine == 'geminitts' and not myConfig.geminiTTSEnabled:
                            logging.error('[DAEMON][GenerateTTS] Option "engine: geminitts" refusée : Gemini TTS n\'est pas activé dans la configuration du plugin. Activez Gemini TTS dans la configuration avant d\'utiliser cette option. Aucun TTS diffusé.')
                            return False
                        elif _requestedEngine == 'pipertts' and not _PIPER_AVAILABLE:
                            logging.error('[DAEMON][GenerateTTS] Option "engine: pipertts" refusée : piper-tts non installé. Réinstallez les dépendances depuis la page du plugin. Aucun TTS diffusé.')
                            return False
                        ttsEngine = _requestedEngine

                    if _silenceBefore is not None and _useSSML is False:
                        _useSSML = True
                        ttsText = "<speak><break time='" + str(_silenceBefore) + "' /><p>" + ttsText + "</p></speak>"
                        logging.debug('[DAEMON][GenerateTTS] Ajout de %s de silence avant le TTS :: %s', str(_silenceBefore), ttsText)
                    elif _silenceBefore is not None and _useSSML is True:
                        logging.error('[DAEMON][GenerateTTS] Les options "before" et "ssml" ne peuvent pas être utilisées dans la même commande. Aucun TTS diffusé.')
                        return False

                    # Custom Voice
                    _ttsVoiceCode = options_json.get('voice', None)
                    if _ttsVoiceCode is not None:
                        if ttsEngine == "gcloudtts":
                            ttsVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][GenerateTTS] Voix Custom (Google Cloud) :: %s', ttsVoiceName)
                        elif ttsEngine == "gtranslatetts":
                            ttsLang = _ttsVoiceCode
                            logging.debug('[DAEMON][GenerateTTS] Voix Custom (Google Translate) :: %s', ttsLang)
                        elif ttsEngine == "voicersstts":
                            ttsRSSVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][GenerateTTS] Voix Custom (VoiceRSS) :: %s', ttsRSSVoiceName)
                        elif ttsEngine == "geminitts":
                            ttsGeminiVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][GenerateTTS] Voix Custom (Gemini TTS) :: %s', ttsGeminiVoiceName)
                        elif ttsEngine == "pipertts":
                            ttsPiperVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][GenerateTTS] Voix Custom (Piper) :: %s', ttsPiperVoiceName)

                    # Speaker ID override pour Piper (modèles multi-locuteurs), contrôlé une fois la voix connue
                    _piperSpeakerOption = options_json.get('speaker', None)

                    logging.debug('[DAEMON][GenerateTTS] Options :: %s', str(options_json))
            except ValueError as e:
                logging.warning('[DAEMON][GenerateTTS] Options mal formatées (Json KO) :: %s', e)
            
            if ttsEngine == "gcloudtts":
                logging.debug('[DAEMON][GenerateTTS] TTSEngine = gcloudtts')
                logging.debug('[DAEMON][GenerateTTS] Import de la clé API :: %s', myConfig.secretMask)
                if myConfig.gCloudApiKey != 'noKey':
                    gKey = os.path.join(myConfig.configFullPath, myConfig.gCloudApiKey)
                    if os.path.exists(gKey):
                        credentials = service_account.Credentials.from_service_account_file(gKey)
                    else:
                        logging.error('[DAEMON][GenerateTTS] Impossible de charger le fichier JSON (clé API : KO) :: %s', gKey)
                        return False

                    logging.debug('[DAEMON][GenerateTTS] Génération du fichier TTS (mp3/wav)')
                    filepath = ttsFile
                    logging.debug('[DAEMON][GenerateTTS] Nom du fichier à générer :: %s', filepath)

                    if not os.path.isfile(filepath) or myConfig.ttsDisableCache or _useAI:
                        language_code = "-".join(ttsVoiceName.split("-")[:2])
                        if _useSSML:
                            logging.debug('[DAEMON][GenerateTTS] Génération du TTS avec SSML')
                            text_input = googleCloudTTS.SynthesisInput(ssml=ttsText)
                        elif _useAI:
                            ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                            if ttsAIText is not None:
                                logging.debug('[DAEMON][GenerateTTS] Génération du TTS avec IA')
                                if myConfig.appConvertSingleQuote:
                                    ttsAIText = Functions.convertSingleQuoteToDoubleQuote(ttsAIText)
                                text_input = googleCloudTTS.SynthesisInput(text=Functions.markdownToPlainText(ttsAIText))
                            else:
                                logging.warning('[DAEMON][GenerateTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                                if myConfig.appConvertSingleQuote:
                                    ttsText = Functions.convertSingleQuoteToDoubleQuote(ttsText)
                                text_input = googleCloudTTS.SynthesisInput(text=ttsText)
                        else:
                            logging.debug('[DAEMON][GenerateTTS] Génération du TTS')
                            if myConfig.appConvertSingleQuote:
                                ttsText = Functions.convertSingleQuoteToDoubleQuote(ttsText)
                            text_input = googleCloudTTS.SynthesisInput(text=ttsText)
                        voice_params = googleCloudTTS.VoiceSelectionParams(language_code=language_code, name=ttsVoiceName)
                        
                        _useLinear16 = (myConfig.gCloudAudioEncoding == "LINEAR16")
                        if _useLinear16:
                            _audio_encoding = googleCloudTTS.AudioEncoding.LINEAR16
                        else:
                            _audio_encoding = googleCloudTTS.AudioEncoding.MP3

                        audio_config = googleCloudTTS.AudioConfig(
                            audio_encoding=_audio_encoding, 
                            sample_rate_hertz=myConfig.gCloudSampleRate if _useLinear16 else None,
                            effects_profile_id=['medium-bluetooth-speaker-class-device'], 
                            speaking_rate=float(ttsSpeed)
                        )

                        client = googleCloudTTS.TextToSpeechClient(credentials=credentials)
                        response = client.synthesize_speech(input=text_input, voice=voice_params, audio_config=audio_config, timeout=myConfig.ttsRequestTimeout)

                        with open(filepath, "wb") as out:
                            if _useLinear16:
                                with wave.open(out, 'wb') as wav_file:
                                    wav_file.setnchannels(1)  # Mono
                                    wav_file.setsampwidth(2)  # 16-bit
                                    wav_file.setframerate(myConfig.gCloudSampleRate)
                                    wav_file.writeframes(response.audio_content)
                            else:
                                out.write(response.audio_content)
                            logging.debug('[DAEMON][GenerateTTS] Fichier TTS généré :: %s', filepath)
                    else:
                        logging.debug('[DAEMON][GenerateTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                else:
                    logging.warning('[DAEMON][GenerateTTS] Clé API invalide :: ' + myConfig.gCloudApiKey)
            
            elif ttsEngine == "gtranslatetts":
                logging.debug('[DAEMON][GenerateTTS] TTSEngine = gtranslatetts')
                filepath = ttsFile
                logging.debug('[DAEMON][GenerateTTS] Nom du fichier à générer :: %s', filepath)

                if not os.path.isfile(filepath) or myConfig.ttsDisableCache or _useAI:
                    langToTTS = ttsLang.split('-')[0]
                    try:
                        if _useAI:
                            ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                            if ttsAIText is not None:
                                logging.debug('[DAEMON][GenerateTTS] Génération du TTS avec IA')
                                ttsText = Functions.markdownToPlainText(ttsAIText)
                            else:
                                logging.warning('[DAEMON][GenerateTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                        client = gTTS(ttsText, lang=langToTTS, timeout=myConfig.ttsRequestTimeout)
                        client.save(filepath)
                        logging.debug('[DAEMON][GenerateTTS] Fichier TTS généré :: %s', filepath)
                    except Exception as e:
                        if os.path.isfile(filepath):
                            try:
                                os.remove(filepath)
                            except OSError:
                                pass
                        logging.warning('[DAEMON][GenerateTTS] Erreur API Google Translate :: %s | lang : %s | extrait : %s', e, ttsLang, repr(ttsText[:80]))
                else:
                    logging.debug('[DAEMON][GenerateTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
            
            elif ttsEngine == "voicersstts":
                logging.debug('[DAEMON][GenerateTTS] TTSEngine = voicersstts')
                logging.debug('[DAEMON][GenerateTTS] Import de la clé API :: %s', myConfig.secretMask)
                if myConfig.apiRSSKey != 'noKey':
                    filepath = ttsFile
                    logging.debug('[DAEMON][GenerateTTS] Nom du fichier à générer :: %s', filepath)

                    if not os.path.isfile(filepath) or myConfig.ttsDisableCache or (_useAI and not _useSSML):
                        if _useAI and not _useSSML:
                            ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                            if ttsAIText is not None:
                                logging.debug('[DAEMON][GenerateTTS] Génération du TTS avec IA')
                                ttsText = Functions.markdownToPlainText(ttsAIText)
                            else:
                                logging.warning('[DAEMON][GenerateTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                        ttsResult = TTSCast.voiceRSS(ttsText, ttsRSSVoiceName, ttsRSSSpeed, _useSSML)
                        if ttsResult is not None:
                            with open(filepath, 'wb') as f:
                                f.write(ttsResult)
                            logging.debug('[DAEMON][GenerateTTS] Fichier TTS généré :: %s', filepath)
                        else:
                            logging.warning('[DAEMON][GenerateTTS] Erreur VoiceRSS :: sortie incorrecte — voix : %s — extrait : %s', ttsRSSVoiceName, repr(ttsText[:80]))
                    else:
                        logging.debug('[DAEMON][GenerateTTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                else:
                    logging.warning('[DAEMON][GenerateTTS] Clé API (Voice RSS) invalide :: ' + myConfig.apiRSSKey)

            elif ttsEngine == "geminitts":
                logging.debug('[DAEMON][GenerateTTS] TTSEngine = geminitts')
                # Pas de cache pour Gemini TTS : sortie LLM non déterministe, toujours régénérer
                filepath = ttsFile
                logging.debug('[DAEMON][GenerateTTS] Nom du fichier à générer :: %s', filepath)
                _textToSynth = ttsText
                if _useAI:
                    ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                    if ttsAIText is not None:
                        logging.debug('[DAEMON][GenerateTTS] Génération Gemini TTS avec IA')
                        _textToSynth = Functions.markdownToPlainText(ttsAIText)
                    else:
                        logging.warning('[DAEMON][GenerateTTS] Erreur lors de la génération du TTS avec IA. Génération du TTS sans IA (Backup)')
                if myConfig.appConvertSingleQuote:
                    _textToSynth = Functions.convertSingleQuoteToDoubleQuote(_textToSynth)
                audioBytes = TTSCast.geminiTTS(_textToSynth, ttsGeminiVoiceName, _ttsGeminiStyle, model=_ttsModel)
                if isinstance(audioBytes, bytes):
                    with open(filepath, 'wb') as f:
                        f.write(audioBytes)
                    logging.debug('[DAEMON][GenerateTTS] Fichier TTS Gemini généré :: %s', filepath)
                else:
                    logging.warning('[DAEMON][GenerateTTS][GEMINI] Réponse invalide de l\'API Gemini TTS — voix : %s — extrait : %s', ttsGeminiVoiceName, repr(_textToSynth[:80]))

            elif ttsEngine == "pipertts":
                logging.debug('[DAEMON][GenerateTTS] TTSEngine = pipertts')
                _piperVoice = ttsPiperVoiceName or myConfig.piperVoiceName
                if not _piperVoice:
                    logging.error('[DAEMON][GenerateTTS] Piper TTS : aucune voix configurée.')
                    return False
                _piperSpeakerId = TTSCast.resolvePiperSpeaker(_piperSpeakerOption, _piperVoice, '[DAEMON][GenerateTTS]')
                filepath = ttsFile
                logging.debug('[DAEMON][GenerateTTS] Nom du fichier à générer :: %s', filepath)
                _textToSynth = ttsText
                if _useAI:
                    ttsAIText = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                    if ttsAIText is not None:
                        logging.debug('[DAEMON][GenerateTTS] Génération Piper TTS avec IA')
                        _textToSynth = Functions.markdownToPlainText(ttsAIText)
                    else:
                        logging.warning('[DAEMON][GenerateTTS] Erreur IA. Génération Piper TTS sans IA (Backup)')
                if not os.path.isfile(filepath) or myConfig.ttsDisableCache:
                    audioBytes = TTSCast.piperTTS(_textToSynth, _piperVoice, _piperSpeakerId)
                    if isinstance(audioBytes, bytes):
                        with open(filepath, 'wb') as f:
                            f.write(audioBytes)
                        logging.debug('[DAEMON][GenerateTTS] Fichier WAV Piper généré :: %s', filepath)
                    else:
                        logging.warning('[DAEMON][GenerateTTS][PIPER] Synthèse échouée — voix : %s', _piperVoice)
                else:
                    logging.debug('[DAEMON][GenerateTTS] Cache Piper — fichier existant :: %s', filepath)

            else:
                logging.error('[DAEMON][GenerateTTS] Moteur TTS inconnu ou non supporté : "%s". Valeurs acceptées : gcloudtts, gtranslatetts, jeedomtts, voicersstts, geminitts, pipertts.', ttsEngine)

        except Exception as e:
            logging.error('[DAEMON][GenerateTTS] Exception lors de la génération TTS :: %s | moteur : %s | extrait : %s', e, ttsEngine, repr(ttsText[:80]))
            logging.debug(traceback.format_exc())

    @staticmethod
    def getTTS(ttsText, ttsGoogleUUID, ttsVoiceName, ttsRSSVoiceName, ttsGeminiVoiceName, ttsLang, ttsEngine, ttsPiperVoiceName, ttsSpeed='1.0', ttsRSSSpeed='0', ttsOptions=None, cmdNotificationId=0, _queueRegistered=False, _ticket=None):
        # _queueRegistered / _ticket proviennent de la boucle des commandes (enregistrement dans la file avant le démarrage du thread) ;
        # _ticket (waitqueue.Ticket) porte toute la gestion de la file
        try:
            logging.debug('[DAEMON][TTS] Check des répertoires')
            cachePath = myConfig.ttsCacheFolderWeb
            symLinkPath = myConfig.ttsCacheFolderTmp
            ttsSrvWeb = myConfig.ttsWebSrvCache
            
            try:
                os.stat(symLinkPath)
            except Exception:
                os.mkdir(symLinkPath)
            try:
                os.stat(cachePath)
            except Exception:
                os.symlink(symLinkPath, cachePath)
            
            if not ttsOptions:
                ttsOptions = None

            # Override moteur si Gemini TTS est le moteur par défaut
            if myConfig.geminiTTSDefault and myConfig.geminiTTSEnabled:
                ttsEngine = 'geminitts'

            _ttsVolume = None
            _appDing = True
            _useAI = myConfig.aiDefault if myConfig.aiEnabled else False
            _aiCustomTone = None
            _aiCustomSysPrompt = myConfig.aiCustomSysPrompt if (myConfig.aiEnabled and myConfig.aiUseCustomSysPrompt) else None
            _aiCustomModel = None
            _aiCustomThinking = None
            _ttsModel = None
            _useSSML = False
            _silenceBefore = None
            _aiReformulatedText = None
            _cmdOpts = {}
            _originalTtsText = ttsText
            _ttsGeminiStyle = myConfig.geminiTTSStyle
            _useStreaming = myConfig.streamingDefault  # Gemini TTS uniquement — ignoré pour les autres moteurs
            _piperSpeakerOption = None
            
            try:
                if (ttsOptions is not None):
                    options_json = json.loads("{" + ttsOptions + "}")
                    
                    # General Options
                    _ttsVolume = options_json.get('volume', None)
                    _appDing = Functions.parseBoolOption(options_json.get('ding', True))

                    # AI
                    if myConfig.aiEnabled:
                        _useAI = Functions.parseBoolOption(options_json.get('genai', myConfig.aiDefault))
                        _aiCustomTone = options_json.get('aitone', None)
                        _aiCustomSysPrompt = options_json.get('aisysprompt', myConfig.aiCustomSysPrompt if myConfig.aiUseCustomSysPrompt else None)
                        _aiCustomModel = options_json.get('aimodel', None)
                        _aiCustomThinking = options_json.get('aithinking', None)
                    # SSML
                    _useSSML = Functions.parseBoolOption(options_json.get('ssml', False))
                    # Silent Before
                    _silenceBefore = options_json.get('before', None)
                    # Gemini TTS Style
                    _ttsGeminiStyle = options_json.get('style', _ttsGeminiStyle)
                    # Gemini TTS Model override (par notification)
                    _ttsModel = options_json.get('ttsmodel', None)
                    # Streaming mode
                    _useStreaming = Functions.parseBoolOption(options_json.get('streaming', myConfig.streamingDefault))
                    # Engine override (par notification)
                    _requestedEngine = options_json.get('engine', None)
                    if _requestedEngine is not None:
                        if _requestedEngine == 'geminitts' and not myConfig.geminiTTSEnabled:
                            logging.error('[DAEMON][TTS] Option "engine: geminitts" refusée : Gemini TTS n\'est pas activé dans la configuration du plugin. Activez Gemini TTS dans la configuration avant d\'utiliser cette option. Aucun TTS diffusé.')
                            return False
                        elif _requestedEngine == 'pipertts' and not _PIPER_AVAILABLE:
                            logging.error('[DAEMON][TTS] Option "engine: pipertts" refusée : piper-tts non installé. Réinstallez les dépendances depuis la page du plugin. Aucun TTS diffusé.')
                            return False
                        ttsEngine = _requestedEngine

                    if _silenceBefore is not None and _useSSML is False:
                        _useSSML = True
                        ttsText = "<speak><break time='" + str(_silenceBefore) + "' /><p>" + ttsText + "</p></speak>"
                        logging.info('[DAEMON][TTS] Ajout de %s de silence avant le TTS :: %s', str(_silenceBefore), ttsText)
                    elif _silenceBefore is not None and _useSSML is True:
                        logging.error('[DAEMON][TTS] Les options "before" et "ssml" ne peuvent pas être utilisées dans la même commande. Aucun TTS diffusé.')
                        return False
                    
                    # Custom Voice
                    _ttsVoiceCode = options_json.get('voice', None)

                    if _ttsVoiceCode is not None:
                        if ttsEngine == "gcloudtts":
                            ttsVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (Google Cloud) :: %s', ttsVoiceName)
                        elif ttsEngine == "gtranslatetts":
                            ttsLang = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (Google Translate) :: %s', ttsLang)
                        elif ttsEngine == "voicersstts":
                            ttsRSSVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (VoiceRSS) :: %s', ttsRSSVoiceName)
                        elif ttsEngine == "jeedomtts":
                            ttsLang = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (Jeedom) :: %s', ttsLang)
                        elif ttsEngine == "geminitts":
                            ttsGeminiVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (Gemini TTS) :: %s', ttsGeminiVoiceName)
                        elif ttsEngine == "pipertts":
                            ttsPiperVoiceName = _ttsVoiceCode
                            logging.debug('[DAEMON][TTS] Voix Custom (Piper) :: %s', ttsPiperVoiceName)

                    # Speaker ID override pour Piper (modèles multi-locuteurs), contrôlé une fois la voix connue
                    _piperSpeakerOption = options_json.get('speaker', None)

                    # Pass-through options for notification (non-daemon keys)
                    if cmdNotificationId:
                        _cmdOpts = {k: v for k, v in options_json.items() if k not in Config.DAEMON_OPTION_KEYS}
                        logging.debug('[DAEMON][TTS] Notification pass-through opts :: %s', str(_cmdOpts))
                    logging.debug('[DAEMON][TTS] Options :: %s', str(options_json))
            except ValueError as e:
                logging.warning('[DAEMON][TTS] Options mal formatées (Json KO) :: %s', e)
            
            _appDing = False if myConfig.appDisableDing else _appDing

            # Texte brut (sans IA, ou SSML prioritaire sur l'IA) : mise à jour ttsLastMessage + notification si applicable
            if not _useAI or _useSSML:
                TTSCast._sendTTSResult(_originalTtsText, False, ttsGoogleUUID, cmdNotificationId, _cmdOpts)

            if _useStreaming and ttsEngine != 'geminitts' and not myConfig.streamingDefault:
                logging.warning('[DAEMON][TTS] Option "streaming" ignorée : le mode streaming n\'est supporté que par le moteur Gemini TTS (moteur actif : "%s"). Supprimez l\'option "streaming:true" de cet appel TTS.', ttsEngine)

            # ══════════════════════════════════════════════════════════════════════
            # PRÉ-CALCUL genAI (pendant la période d'attente en queue = optimisation)
            # La reformulation IA s'exécute maintenant, tandis que la notification
            # précédente joue encore. Quand le tour arrive, le texte est déjà prêt.
            # ══════════════════════════════════════════════════════════════════════
            _aiPrecomputed = None
            if _useAI and not _useSSML:
                if _queueRegistered:
                    _ticket.setPhase('reformulation IA', myConfig.aiMaxTimeout)
                _aiResult = TTSCast.genAI(ttsText, _aiCustomSysPrompt, _aiCustomTone, _aiCustomModel, _aiCustomThinking)
                if _aiResult is not None:
                    _aiPrecomputed = Functions.markdownToPlainText(_aiResult)  # version clean pour le moteur TTS
                    TTSCast._sendTTSResult(_aiResult, False, ttsGoogleUUID, cmdNotificationId, _cmdOpts)
                else:
                    logging.warning('[DAEMON][TTS] Erreur lors de la génération du TTS avec IA. Génération sans IA (Backup)')
                    TTSCast._sendTTSResult(_originalTtsText, False, ttsGoogleUUID, cmdNotificationId, _cmdOpts)

            # ══════════════════════════════════════════════════════════════════════
            # ATTENTE DU TOUR (bloque jusqu'à ce que ce soit notre tour, voir waitqueue.py)
            # ══════════════════════════════════════════════════════════════════════
            if _queueRegistered:
                if not Functions.waitQueueHold(_ticket, ttsGoogleUUID):
                    return False
                waitqueue.phase('génération', Functions.engineTimeout(ttsEngine))

            if ttsEngine == "gcloudtts":
                logging.info('[DAEMON][TTS] TTSEngine = gcloudtts')
                logging.debug('[DAEMON][TTS] Import de la clé API :: %s', myConfig.secretMask)
                if myConfig.gCloudApiKey != 'noKey':
                    gKey = os.path.join(myConfig.configFullPath, myConfig.gCloudApiKey)
                    if os.path.exists(gKey):
                        credentials = service_account.Credentials.from_service_account_file(gKey)
                    else:
                        logging.error('[DAEMON][TTS] Impossible de charger le fichier JSON (clé API : KO) :: %s', gKey)
                        return False

                    logging.debug('[DAEMON][TTS] Génération du fichier TTS (mp3/wav)')
                    _ext = ".wav" if myConfig.gCloudAudioEncoding == "LINEAR16" else ".mp3"
                    raw_filename = ttsText + "|gCloudTTS|" + ttsVoiceName + "|" + ttsSpeed + "|" + str(_useSSML) + "|" + myConfig.gCloudAudioEncoding
                    filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + _ext
                    filepath = os.path.join(symLinkPath, filename)
                    
                    logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)

                    if not os.path.isfile(filepath) or myConfig.ttsDisableCache or _useAI:
                        language_code = "-".join(ttsVoiceName.split("-")[:2])
                        if _useSSML:
                            logging.debug('[DAEMON][TTS] Génération du TTS avec SSML')
                            text_input = googleCloudTTS.SynthesisInput(ssml=ttsText)
                        else:
                            _ttsForEngine = _aiPrecomputed or ttsText
                            if myConfig.appConvertSingleQuote:
                                _ttsForEngine = Functions.convertSingleQuoteToDoubleQuote(_ttsForEngine)
                            if _aiPrecomputed is not None:
                                logging.debug('[DAEMON][TTS] Génération du TTS avec IA (pré-calculée)')
                            else:
                                logging.debug('[DAEMON][TTS] Génération du TTS')
                            text_input = googleCloudTTS.SynthesisInput(text=_ttsForEngine)
                        voice_params = googleCloudTTS.VoiceSelectionParams(language_code=language_code, name=ttsVoiceName)

                        if myConfig.gCloudAudioEncoding == "LINEAR16":
                            _audio_encoding = googleCloudTTS.AudioEncoding.LINEAR16
                        else:
                            _audio_encoding = googleCloudTTS.AudioEncoding.MP3
                        
                        _useLinear16 = (_audio_encoding == googleCloudTTS.AudioEncoding.LINEAR16)

                        audio_config = googleCloudTTS.AudioConfig(
                            audio_encoding=_audio_encoding, 
                            effects_profile_id=['medium-bluetooth-speaker-class-device'], 
                            sample_rate_hertz=myConfig.gCloudSampleRate if _useLinear16 else None,
                            speaking_rate=float(ttsSpeed)
                        )

                        client = googleCloudTTS.TextToSpeechClient(credentials=credentials)
                        response = client.synthesize_speech(input=text_input, voice=voice_params, audio_config=audio_config, timeout=myConfig.ttsRequestTimeout)

                        with open(filepath, "wb") as out:
                            if _useLinear16:
                                with wave.open(out, 'wb') as wav_file:
                                    wav_file.setnchannels(1)  # Mono
                                    wav_file.setsampwidth(2)  # 16-bit
                                    wav_file.setframerate(myConfig.gCloudSampleRate)
                                    wav_file.writeframes(response.audio_content)
                            else:
                                out.write(response.audio_content)
                            logging.info('[DAEMON][TTS] Fichier TTS généré :: %s', filepath)
                    else:
                        logging.info('[DAEMON][TTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                    
                    urlFileToPlay = f'{ttsSrvWeb}{filename}'
                    logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                    
                    _mimeType = "audio/wav" if myConfig.gCloudAudioEncoding == "LINEAR16" else "audio/mpeg"

                    res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing, mimeType=_mimeType)
                    logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))
                else:
                    logging.warning('[DAEMON][TTS] Clé API invalide :: ' + myConfig.gCloudApiKey)
            
            elif ttsEngine == "gtranslatetts":
                logging.info('[DAEMON][TTS] TTSEngine = gtranslatetts')
                raw_filename = ttsText + "|gTTS|" + ttsLang
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
                filepath = os.path.join(symLinkPath, filename)
                logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)

                if not os.path.isfile(filepath) or myConfig.ttsDisableCache or _useAI:
                    langToTTS = ttsLang.split('-')[0]
                    try:
                        _ttsForEngine = _aiPrecomputed or ttsText
                        client = gTTS(_ttsForEngine, lang=langToTTS, timeout=myConfig.ttsRequestTimeout)
                        client.save(filepath)
                    except Exception as e:
                        if os.path.isfile(filepath):
                            try:
                                os.remove(filepath)
                            except OSError:
                                pass
                        logging.warning('[DAEMON][TTS] Erreur API Google Translate :: %s | lang : %s | extrait : %s', e, ttsLang, repr(ttsText[:80]))
                else:
                    logging.info('[DAEMON][TTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                
                res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing)
                logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))
            
            elif ttsEngine == "jeedomtts":
                logging.info('[DAEMON][TTS] TTSEngine = jeedomtts')
                
                raw_filename = ttsText + "|JeedomTTS|" + ttsLang
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
                filepath = os.path.join(symLinkPath, filename)
                logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)

                if not os.path.isfile(filepath) or myConfig.ttsDisableCache or _useAI:
                    _ttsForEngine = _aiPrecomputed or ttsText
                    ttsResult = TTSCast.jeedomTTS(_ttsForEngine, ttsLang)
                    if ttsResult is not None:
                        with open(filepath, 'wb') as f:
                            f.write(ttsResult)
                    else:
                        logging.error('[DAEMON][TTS] Erreur JeedomTTS :: aucun fichier audio généré — lang : %s — extrait : %s', ttsLang, repr(ttsText[:80]))
                        return False
                else:
                    logging.info('[DAEMON][TTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                
                res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing)
                logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))
            
            elif ttsEngine == "voicersstts":
                logging.info('[DAEMON][TTS] TTSEngine = voicersstts')
                logging.debug('[DAEMON][TTS] Import de la clé API :: %s', myConfig.secretMask)
                if myConfig.apiRSSKey != 'noKey':
                    raw_filename = ttsText + "|VoiceRSSTTS|" + ttsRSSVoiceName + "|" + ttsRSSSpeed + "|" + str(_useSSML)
                    filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".mp3"
                    filepath = os.path.join(symLinkPath, filename)
                    logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)

                    if not os.path.isfile(filepath) or myConfig.ttsDisableCache or (_useAI and not _useSSML):
                        _ttsForEngine = _aiPrecomputed or ttsText
                        ttsResult = TTSCast.voiceRSS(_ttsForEngine, ttsRSSVoiceName, ttsRSSSpeed, _useSSML)
                        if ttsResult is not None:
                            with open(filepath, 'wb') as f:
                                f.write(ttsResult)
                        else:
                            logging.warning('[DAEMON][TTS] Erreur VoiceRSS :: sortie incorrecte — voix : %s — extrait : %s', ttsRSSVoiceName, repr(ttsText[:80]))
                    else:
                        logging.info('[DAEMON][TTS] Le fichier TTS existe déjà dans le cache :: %s', filepath)
                    
                    urlFileToPlay = f'{ttsSrvWeb}{filename}'
                    logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                    
                    res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing)
                    logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))
                else:
                    logging.warning('[DAEMON][TTS] Clé API (Voice RSS) invalide :: ' + myConfig.apiRSSKey)

            elif ttsEngine == "geminitts":
                logging.info('[DAEMON][TTS] TTSEngine = geminitts')
                # Pas de cache pour Gemini TTS : sortie LLM non déterministe, toujours régénérer
                raw_filename = ttsText + "|GeminiTTS|" + ttsGeminiVoiceName + "|" + (_ttsModel or myConfig.geminiTTSModel)
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + ".wav"
                filepath = os.path.join(symLinkPath, filename)
                logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)
                _textToSynth = ttsText
                if _aiPrecomputed is not None:
                    logging.debug('[DAEMON][TTS] Génération Gemini TTS avec IA (pré-calculée)')
                    _textToSynth = _aiPrecomputed
                if myConfig.appConvertSingleQuote:
                    _textToSynth = Functions.convertSingleQuoteToDoubleQuote(_textToSynth)

                if _useStreaming:
                    logging.debug('[DAEMON][TTS] Mode streaming activé pour Gemini TTS')
                    mimeType = 'audio/wav'  # Le proxy envoie un stream WAV RIFF (PCM LE 16-bit)
                    streamDir = myConfig.ttsStreamFolderTmp
                    os.makedirs(streamDir, exist_ok=True)

                    def _streamPipe(
                        _text=_textToSynth, _voiceName=ttsGeminiVoiceName, _style=_ttsGeminiStyle, _model=_ttsModel,
                        _streamDir=streamDir, _filepath=filepath
                    ):
                        """Génère le TTS, crée le pipe FIFO et démarre le thread de streaming.
                        Appelé par castToGoogleHome après l'entrée en queue — la génération TTS est différée pour éviter
                        l'expiration du stream HTTP quelle que soit la durée d'attente en queue."""
                        _t = time.time()
                        logging.info('[TIMING][GeminiStream] t0_start :: %.3f (%s)', _t, datetime.datetime.fromtimestamp(_t).strftime('%H:%M:%S.') + f'{int((_t % 1) * 1000):03d}')
                        _prefetch = TTSCast.geminiTTS(_text, _voiceName, _style, streaming=True, model=_model)
                        if _prefetch is None:
                            logging.error('[DAEMON][TTS] GeminiTTS streaming :: échec de la pré-lecture | voix : %s | extrait : %s', _voiceName, repr(_text[:80]))
                            return None
                        _streamIter, _firstChunk, _sampleRate, _channels, _client = _prefetch
                        logging.debug('[DAEMON][TTS] Format stream détecté :: audio/wav (rate=%d, channels=%d)', _sampleRate, _channels)

                        _pipeName = str(uuid4()) + '.l16'
                        _pipePath = os.path.join(_streamDir, _pipeName)
                        try:
                            os.mkfifo(_pipePath)  # type: ignore[attr-defined]  # POSIX only — cible Debian
                        except Exception as _e:
                            logging.error('[DAEMON][TTS] Streaming :: impossible de créer le pipe :: %s', _e)
                            return None
                        _pipeUrl = f'{myConfig.ttsWebSrvMediaProxy}?type=stream&file={_pipeName}&rate={_sampleRate}&channels={_channels}'
                        logging.debug('[DAEMON][TTS] Pipe créé :: %s | URL :: %s', _pipePath, _pipeUrl)
                        threading.Thread(
                            target=TTSCast.geminiTTSStream,
                            args=[_streamIter, _firstChunk, _sampleRate, _channels, _pipePath, _filepath, _client, waitqueue.current()]
                        ).start()
                        _t = time.time()
                        logging.info('[TIMING][GeminiStream] t1_castStart :: %.3f (%s)', _t, datetime.datetime.fromtimestamp(_t).strftime('%H:%M:%S.') + f'{int((_t % 1) * 1000):03d}')
                        return _pipeUrl

                    res = TTSCast.castToGoogleHome(urltoplay='', googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing, mimeType=mimeType, streamType='LIVE', postQueuePipe=_streamPipe)

                else:
                    audioBytes = TTSCast.geminiTTS(_textToSynth, ttsGeminiVoiceName, _ttsGeminiStyle, model=_ttsModel)
                    if isinstance(audioBytes, bytes):
                        with open(filepath, 'wb') as f:
                            f.write(audioBytes)
                        logging.info('[DAEMON][TTS] Fichier TTS Gemini généré :: %s', filepath)
                    else:
                        logging.error('[DAEMON][TTS] GeminiTTS Error :: Incorrect Output — voix : %s — extrait : %s', ttsGeminiVoiceName, repr(_textToSynth[:80]))
                        return False
                    urlFileToPlay = f'{ttsSrvWeb}{filename}'
                    logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                    res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing, mimeType='audio/wav')

                logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))

            elif ttsEngine == "pipertts":
                logging.info('[DAEMON][TTS] TTSEngine = pipertts')
                _piperVoice = ttsPiperVoiceName or myConfig.piperVoiceName
                if not _piperVoice:
                    logging.error('[DAEMON][TTS] Piper TTS : aucune voix configurée.')
                    return False
                _piperSpeakerId = TTSCast.resolvePiperSpeaker(_piperSpeakerOption, _piperVoice, '[DAEMON][TTS]')
                raw_filename = ttsText + '|PiperTTS|' + _piperVoice + '|' + str(_piperSpeakerId) + '|' + str(myConfig.piperSentenceSilence)
                filename = hashlib.md5(raw_filename.encode('utf-8')).hexdigest() + '.wav'
                filepath = os.path.join(symLinkPath, filename)
                logging.debug('[DAEMON][TTS] Nom du fichier à générer :: %s', filepath)
                _textToSynth = ttsText
                if _aiPrecomputed is not None:
                    logging.debug('[DAEMON][TTS] Génération Piper TTS avec IA (pré-calculée)')
                    _textToSynth = _aiPrecomputed
                if not os.path.isfile(filepath) or myConfig.ttsDisableCache:
                    audioBytes = TTSCast.piperTTS(_textToSynth, _piperVoice, _piperSpeakerId)
                    if isinstance(audioBytes, bytes):
                        with open(filepath, 'wb') as f:
                            f.write(audioBytes)
                        logging.info('[DAEMON][TTS] Fichier WAV Piper généré :: %s', filepath)
                    else:
                        logging.error('[DAEMON][TTS] Piper TTS Error :: Synthèse échouée — voix : %s — extrait : %s', _piperVoice, repr(_textToSynth[:80]))
                        return False
                else:
                    logging.info('[DAEMON][TTS] Cache Piper — fichier existant :: %s', filepath)
                urlFileToPlay = f'{ttsSrvWeb}{filename}'
                logging.debug('[DAEMON][TTS] URL du fichier TTS à diffuser :: %s', urlFileToPlay)
                res = TTSCast.castToGoogleHome(urltoplay=urlFileToPlay, googleUUID=ttsGoogleUUID, volumeForPlay=_ttsVolume, appDing=_appDing, mimeType='audio/wav')
                logging.info('[DAEMON][TTS] Résultat de la lecture du TTS sur le Google Home :: %s', str(res))

            else:
                logging.error('[DAEMON][TTS] Moteur TTS inconnu ou non supporté : "%s". Valeurs acceptées : gcloudtts, gtranslatetts, jeedomtts, voicersstts, geminitts, pipertts.', ttsEngine)

        except Exception as e:
            logging.error('[DAEMON][TTS] Exception on TTS :: %s | moteur : %s | extrait : %s', e, ttsEngine, repr(ttsText[:80]))
            logging.debug(traceback.format_exc())
        finally:
            # Libération garantie du ticket de queue (succès, erreur ou return False anticipé)
            if _queueRegistered:
                Functions.waitQueueExit(_ticket)

    @staticmethod
    def castToGoogleHome(urltoplay, googleName='', googleUUID='', volumeForPlay=None, appDing=True, mimeType='audio/mpeg', streamType='BUFFERED', postQueuePipe=None):
        if googleName != '':
            logging.debug('[DAEMON][Cast] Diffusion (Test) sur le Google Home :: %s', googleName)
            
            chromecasts = None
            cast = None
            volumeBeforePlay = None
            groupSnapshot = None
            isGroup = False
            testConnectedUUID = None

            try:
                chromecasts = [mycast for mycast in list(myConfig.NETCAST_DEVICES.values()) if mycast.name == googleName]
                if not chromecasts:
                    logging.warning('[DAEMON][Cast] Aucun Chromecast avec ce nom :: %s', googleName)
                    return False
                cast = chromecasts[0]
                logging.debug('[DAEMON][Cast] Chromecast trouvé, tentative de lecture TTS')
                # Test possible sur un appareil non actif dans Jeedom (donc non connecté) : connexion à la demande, refermée en fin de test
                if not cast.socket_client.is_alive():
                    testConnectedUUID = cast.uuid
                myCast.castConnect(cast, timeout=10)

                # Si DashCast alors sortir de l'appli avant sinon cela plante
                Functions.checkIfDashCast(cast)

                volumeBeforePlay = cast.status.volume_level

                groupSnapshot = Functions.getGroupSnapshot(cast)
                isGroup = bool(groupSnapshot)
                logging.debug(f'[DAEMON][Cast] isGroup : {isGroup} :: {cast.name}')

                if not appDing:
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                    else:
                        cast.set_volume(volume=0)
                elif volumeForPlay is not None:
                    logging.debug('[DAEMON][Cast] Volume [avant / pendant] lecture :: [%s / %s]', str(volumeBeforePlay), str(volumeForPlay))
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), volumeForPlay / 100)
                    else:
                        cast.set_volume(volume=volumeForPlay / 100)
                
                urlThumb = f'{myConfig.ttsWebSrvImages}tts.png'
                logging.debug('[DAEMON][Cast] Thumb path :: %s', urlThumb)
                
                app_name = "default_media_receiver"
                app_data = {
                    "media_id": urltoplay,
                    "media_type": mimeType,
                    "stream_type": streamType,
                    "title": "TTSCast",
                    "thumb": urlThumb,
                    "metadata": {
                        "title": "TTSCast",
                        "subtitle": "Jeedom",
                        "images": [{"url": urlThumb}]
                    }
                }
                sessionBefore = cast.media_controller.status.media_session_id
                contentBefore = cast.media_controller.status.content_id
                playRequestedAt = time.monotonic()
                Functions.castQuickPlay(cast, app_name, app_data, '[DAEMON][Cast]')

                if (not appDing and volumeForPlay is not None):
                    logging.debug('[DAEMON][Cast] Volume [avant / pendant] lecture :: [%s / %s]', str(volumeBeforePlay), str(volumeForPlay))
                    if isGroup and bool(groupSnapshot):
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), volumeForPlay / 100)
                    else:
                        cast.set_volume(volume=volumeForPlay / 100)
                elif (not appDing):
                    if isGroup and bool(groupSnapshot):
                        Functions.restoreGroupMembersVolume(groupSnapshot)

                    if volumeBeforePlay is not None:
                        cast.set_volume(volume=volumeBeforePlay)

                Functions.waitMediaActive(cast, playRequestedAt)

                logging.info('[DAEMON][Cast] Diffusion lancée :: %s', str(cast.media_controller.status))

                Functions.trackPluginSession(str(cast.uuid), 'tts', cast)

                endReason = Functions.waitPlaybackEnd(cast, sessionBefore, playRequestedAt, '[DAEMON][Cast]', mediaUrl=urltoplay, contentBefore=contentBefore)

                if (volumeForPlay is not None):  # que ce soit appDing ou not appDing — restaurer AVANT quit_app
                    if isGroup and bool(groupSnapshot):
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)

                if endReason != 'replaced':  # un média lancé par ailleurs n'est pas arrêté
                    cast.quit_app()

                # Libération de la mémoire
                cast = None
                chromecasts = None
                return endReason in ('finished', 'interrupted', 'replaced')
            except Exception as e:
                if not isinstance(e, CastLaunchFailed):
                    logging.warning('[DAEMON][Cast] Exception (Chromecasts) :: %s', e)
                    logging.debug(traceback.format_exc())

                if volumeBeforePlay is not None:
                    if isGroup and groupSnapshot:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        if cast is not None:
                            cast.set_volume(volume=volumeBeforePlay)
                
                # Libération de la mémoire
                cast = None
                chromecasts = None
                return False
            finally:
                if testConnectedUUID is not None:
                    myCast.releaseTestCast(testConnectedUUID)

        elif googleUUID != '':
            logging.debug('[DAEMON][Cast] Diffusion sur le Google Home :: %s', googleUUID)
            
            cast = None
            volumeBeforePlay = None
            groupSnapshot = None
            isGroup = False
            
            try:
                _uuid = UUID(googleUUID)
                if _uuid in myConfig.NETCAST_DEVICES:
                    cast = myConfig.NETCAST_DEVICES[_uuid]
                    logging.debug('[DAEMON][Cast] Chromecast trouvé, tentative de lecture TTS')
                else:
                    logging.warning('[DAEMON][Cast] Aucun Chromecast avec cet UUID :: %s', googleUUID)
                    return False

                # Streaming : création du pipe (après l'entrée en queue gérée par getTTS)
                if postQueuePipe is not None:
                    waitqueue.phase('génération (flux)', myConfig.geminiTTSTimeout)
                    _postUrl = postQueuePipe()
                    if _postUrl is None:
                        return False
                    urltoplay = _postUrl

                waitqueue.phase('lancement', myConfig.queueLaunchTimeout)
                if Functions.orphanedBeforeLaunch('[DAEMON][Cast]'):
                    return False

                # Si DashCast alors sortir de l'appli avant sinon cela plante
                Functions.checkIfDashCast(cast)

                volumeBeforePlay = cast.status.volume_level

                groupSnapshot = Functions.getGroupSnapshot(cast)
                isGroup = bool(groupSnapshot)
                logging.debug(f'[DAEMON][Cast] isGroup : {isGroup} :: {cast.name}')

                if not appDing:
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                    else:
                        cast.set_volume(volume=0)
                elif volumeForPlay is not None:
                    logging.debug('[DAEMON][Cast] Volume [avant / pendant] lecture :: [%s / %s]', str(volumeBeforePlay), str(volumeForPlay))
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), volumeForPlay / 100)
                    else:
                        cast.set_volume(volume=volumeForPlay / 100)
            
                urlThumb = f'{myConfig.ttsWebSrvImages}tts.png'
                logging.debug('[DAEMON][Cast] Thumb path :: %s', urlThumb)
            
                app_name = "default_media_receiver"
                app_data = {
                    "media_id": urltoplay, 
                    "media_type": mimeType, 
                    "stream_type": streamType,
                    "title": "TTSCast", 
                    "thumb": urlThumb,
                    "metadata": {
                        "title": "TTSCast",
                        "subtitle": "Jeedom",
                        "images": [{"url": urlThumb}]
                    }
                }

                sessionBefore = cast.media_controller.status.media_session_id
                contentBefore = cast.media_controller.status.content_id
                playRequestedAt = time.monotonic()
                Functions.castQuickPlay(cast, app_name, app_data, '[DAEMON][Cast]')

                if (not appDing and volumeForPlay is not None):
                    logging.debug('[DAEMON][Cast] Volume [avant / pendant] lecture :: [%s / %s]', str(volumeBeforePlay), str(volumeForPlay))
                    if isGroup and bool(groupSnapshot):
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), volumeForPlay / 100)
                    else:
                        cast.set_volume(volume=volumeForPlay / 100)
                elif (not appDing):
                    if isGroup and bool(groupSnapshot):
                        Functions.restoreGroupMembersVolume(groupSnapshot)

                    if volumeBeforePlay is not None:
                        cast.set_volume(volume=volumeBeforePlay)

                Functions.waitMediaActive(cast, playRequestedAt)

                logging.info('[DAEMON][Cast] Diffusion lancée :: %s', str(cast.media_controller.status))

                Functions.trackPluginSession(googleUUID, 'tts', cast)

                endReason = Functions.waitPlaybackEnd(cast, sessionBefore, playRequestedAt, '[DAEMON][Cast]', mediaUrl=urltoplay, contentBefore=contentBefore)
                if endReason == 'orphaned':  # la suivante occupe déjà l'enceinte : ni volume ni arrêt
                    return False
                waitqueue.phase('fin', myConfig.queueLaunchTimeout)

                # Notification abandonnée pendant la fin : la suivante occupe l'enceinte, ni volume ni arrêt
                if volumeForPlay is not None and not waitqueue.isOrphaned():  # que ce soit appDing ou not appDing — restaurer AVANT quit_app
                    if isGroup and bool(groupSnapshot):
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)

                if endReason != 'replaced' and not waitqueue.isOrphaned():  # un média lancé par ailleurs n'est pas arrêté
                    cast.quit_app()

                # Libération de la mémoire
                cast = None
                return endReason in ('finished', 'interrupted', 'replaced')
            except Exception as e:
                if not isinstance(e, CastLaunchFailed):
                    logging.warning('[DAEMON][Cast] Exception (Chromecasts) :: %s', e)
                    logging.debug(traceback.format_exc())

                if volumeBeforePlay is not None and not waitqueue.isOrphaned():
                    try:
                        if isGroup and groupSnapshot:
                            Functions.restoreGroupMembersVolume(groupSnapshot)
                        else:
                            if cast is not None:
                                cast.set_volume(volume=volumeBeforePlay)
                    except Exception as _ve:
                        logging.debug('[DAEMON][Cast] Volume restore failed :: %s', _ve)
                
                # Libération de la mémoire
                cast = None
                return False
        else:
            logging.debug('[DAEMON][Cast] Diffusion impossible (GoogleHome + GoogleUUID manquants)')
            return False

    @staticmethod
    def resolveAiModelAndThinking(requestedModel, requestedThinking):
        """
        Valide les options aimodel / aithinking d'une notification. Retourne (modelId, thinkingLevel, thinkingRequested) :
        - modelId : modèle demandé s'il est proposé, sinon le modèle de la configuration ;
        - thinkingLevel : niveau demandé s'il est accepté par le modèle, sinon le plus bas du modèle (toujours renseigné) ;
        - thinkingRequested : True si le niveau vient de l'option aithinking (délai d'appel long).
        Une option invalide est ignorée (avertissement dans le log).
        """
        modelId = myConfig.aiModel
        if requestedModel:
            if requestedModel in myConfig.aiModels:
                modelId = requestedModel
            else:
                logging.warning('[DAEMON][GenAI] Option "aimodel" ignorée : modèle "%s" non proposé (modèles proposés : %s). Modèle de la configuration utilisé : %s', requestedModel, ', '.join(myConfig.aiModels), modelId)
        levels = myConfig.aiModels[modelId]

        if requestedThinking:
            level = str(requestedThinking).strip().lower()
            if level in levels:
                return modelId, level, True
            logging.warning('[DAEMON][GenAI] Option "aithinking" ignorée : niveau "%s" non accepté par le modèle "%s" (niveaux acceptés : %s). Niveau "%s" utilisé.', requestedThinking, modelId, ', '.join(levels), levels[0])
        return modelId, levels[0], False

    @staticmethod
    def resolveGeminiTTSModel(requestedModel):
        """
        Valide l'option ttsmodel d'une notification : modèle demandé s'il est proposé, sinon le modèle de la configuration.
        Une option invalide est ignorée (avertissement dans le log).
        """
        if requestedModel:
            if requestedModel in myConfig.geminiTTSAllowedModels:
                return requestedModel
            logging.warning('[DAEMON][GeminiTTS] Option "ttsmodel" ignorée : modèle "%s" non proposé (modèles proposés : %s). Modèle de la configuration utilisé : %s', requestedModel, ', '.join(myConfig.geminiTTSAllowedModels), myConfig.geminiTTSModel)
        return myConfig.geminiTTSModel

    @staticmethod
    def geminiRetryDelay(error):
        """
        Retourne le délai d'attente (en secondes) demandé par Gemini dans une erreur (RetryInfo.retryDelay, ex : "37s"), ou None.
        """
        details = getattr(error, 'details', None)
        if not isinstance(details, dict):
            return None
        body = details.get('error', details)
        for item in body.get('details') or []:
            if isinstance(item, dict) and str(item.get('@type', '')).endswith('google.rpc.RetryInfo'):
                match = re.fullmatch(r'(\d+(?:\.\d+)?)s', str(item.get('retryDelay', '')))
                if match:
                    return float(match.group(1))
        return None

    @staticmethod
    def geminiErrorAdvice(error):
        """Indication ajoutée au log d'une erreur Gemini qui ne se résout pas seule et que l'utilisateur peut corriger
        (sinon chaîne vide), selon le mode d'authentification : clé API (Gemini Developer API) ou oauth2 (Vertex AI).
        Les autres erreurs sont passagères (relancées) ou viennent de la requête du plugin."""
        if not isinstance(error, genaiErrors.APIError):
            return ''
        code = getattr(error, 'code', None)
        if myConfig.aiAuthMode == 'oauth2':
            advice = {
                401: 'identifiants Gemini refusés : vérifiez-les dans la configuration du plugin',
                403: 'accès Gemini refusé : vérifiez dans la console Google Cloud que l\'API Vertex AI est activée et que le compte de service a les droits Vertex AI',
                404: 'projet Gemini introuvable : vérifiez l\'ID du projet dans la configuration du plugin',
            }.get(code)
        elif code == 400:
            advice = 'facturation Gemini à activer pour ce projet' if getattr(error, 'status', None) == 'FAILED_PRECONDITION' else None
        else:
            advice = {
                401: 'identifiants Gemini refusés : vérifiez-les dans la configuration du plugin',
                402: 'crédit Gemini épuisé : rechargez-le dans Google AI Studio',
                403: 'accès Gemini refusé : vérifiez la clé et la facturation du projet dans Google AI Studio',
            }.get(code)
        return ' — ' + advice if advice else ''

    @staticmethod
    def geminiConfigWithTimeout(config, timeoutMs):
        """Copie de la configuration d'un appel Gemini avec le délai HTTP de la tentative en cours (en ms)."""
        return config.model_copy(update={'http_options': types.HttpOptions(timeout=timeoutMs)})

    @staticmethod
    def callGeminiWithRetry(logTag, budgetSeconds, call):
        """
        Exécute call(timeoutMs) — un appel Gemini — en relançant les erreurs transitoires rapides, sans jamais dépasser
        budgetSeconds au total : le délai de l'appel reste celui attendu par les appelants (PHP, file d'attente).
        - Relancées : erreurs Gemini de code myConfig.geminiRetryHttpCodes, erreurs de connexion et erreurs réseau au renouvellement
          du jeton oauth2 (TransportError ; jamais RefreshError : identifiants refusés). Jamais un timeout (budget épuisé).
        - call reçoit le temps restant (en ms), à utiliser comme délai HTTP de la tentative. Attente : retryDelay indiqué par Gemini, sinon myConfig.geminiRetryDelays.
        - Toute autre erreur, ou la dernière, est relevée telle quelle.
        """
        deadline = time.monotonic() + budgetSeconds
        attempt = 1
        while True:
            timeoutMs = max(1000, int((deadline - time.monotonic()) * 1000))
            try:
                return call(timeoutMs)
            except (genaiErrors.APIError, httpx2.ConnectError, googleAuthErrors.TransportError) as e:
                code = getattr(e, 'code', None)
                if isinstance(e, genaiErrors.APIError) and code not in myConfig.geminiRetryHttpCodes:
                    raise
                retryDelay = TTSCast.geminiRetryDelay(e)
                if retryDelay is not None:
                    logging.warning('%s Gemini demande d\'attendre %gs avant de réessayer (code %s, tentative %d/%d)', logTag, retryDelay, code, attempt, myConfig.geminiRetryAttempts)
                if attempt >= myConfig.geminiRetryAttempts:
                    raise
                wait = retryDelay if retryDelay is not None else myConfig.geminiRetryDelays[min(attempt, len(myConfig.geminiRetryDelays)) - 1]
                remaining = deadline - time.monotonic() - wait
                if remaining < myConfig.geminiRetryMinRemaining:
                    if retryDelay is not None:
                        logging.warning('%s Pas de nouvelle tentative : l\'attente demandée par Gemini (%gs) dépasse le délai disponible — quota Gemini probablement atteint (par minute ou journalier)', logTag, retryDelay)
                    raise
                logging.warning('%s Erreur transitoire (%s) — nouvelle tentative %d/%d dans %gs (temps restant : %ds)', logTag, code if code is not None else type(e).__name__, attempt + 1, myConfig.geminiRetryAttempts, wait, int(remaining))
                time.sleep(wait)
                attempt += 1

    @staticmethod
    def genAI(_aiPrompt, _aiCustomSysPrompt=None, _aiCustomTone=None, _aiCustomModel=None, _aiCustomThinking=None):
        """
        Reformule une phrase en utilisant l'API Gemini avec un ton spécifique.
        """
        _aiModelId = myConfig.aiModel
        try:
            _aiModelId, _aiThinkingLevel, _aiThinkingRequested = TTSCast.resolveAiModelAndThinking(_aiCustomModel, _aiCustomThinking)
            _aiTimeout = myConfig.aiMaxTimeout if _aiThinkingRequested else myConfig.aiBaseTimeout  # secondes, relances comprises — une réflexion demandée (et la recherche Google) allonge la durée de l'appel
            if (myConfig.gCloudApiKey != 'noKey' and myConfig.aiProjectID != 'noProjectID') or myConfig.aiApiKey != 'noKey':
                # Initialisation du client Gemini
                credentials = None
                client = None
                
                if myConfig.aiAuthMode == 'oauth2' and myConfig.gCloudApiKey != 'noKey':
                    gKey = os.path.join(myConfig.configFullPath, myConfig.gCloudApiKey)
                    if os.path.exists(gKey):
                        logging.debug('[DAEMON][genAI] Chargement des credentials (pour le moteur IA) à partir du fichier JSON :: %s', myConfig.gCloudApiKey)
                        credentials = service_account.Credentials.from_service_account_file(gKey, scopes=myConfig.aiScopes)
                        client = genai.Client(
                            enterprise=True,
                            project=myConfig.aiProjectID,
                            location="global",
                            credentials=credentials,
                        )
                    else:
                        logging.warning('[DAEMON][genAI] Impossible de charger le fichier JSON (clé API : KO) :: %s', gKey)
                        return None
                elif myConfig.aiAuthMode == 'apikey' and myConfig.aiApiKey != 'noKey':
                    logging.debug('[DAEMON][genAI] Chargement du moteur IA en utilisant la clé API :: %s', myConfig.secretMask if myConfig.aiApiKey else "N/A")
                    client = genai.Client(api_key=myConfig.aiApiKey, http_options=types.HttpOptions(api_version=myConfig.geminiApiVersion))
                else:
                    logging.warning('[DAEMON][genAI] Mode d\'authentification invalide ou clé API manquante (mode configuré : %s).', myConfig.aiAuthMode)
                    return None
                
                logging.debug('[DAEMON][genAI] Reformulation de texte via IA')
                
                MODEL_ID = _aiModelId
                logging.debug('[DAEMON][GenAI] Utilisation du modèle :: %s', MODEL_ID)
                
                # thinking_level uniquement : thinking_budget est refusé à partir de Gemini 3.5 (et les deux ensemble sont refusés)
                THINKING_CONFIG = types.ThinkingConfig(thinking_level=types.ThinkingLevel[_aiThinkingLevel.upper()])
                logging.debug('[DAEMON][GenAI] Niveau de réflexion :: %s%s', _aiThinkingLevel, '' if _aiThinkingRequested else ' (par défaut)')
                GOOGLE_SEARCH_TOOL = types.Tool(google_search=types.GoogleSearch())

                if _aiCustomSysPrompt is not None:
                    SYSTEM_INSTRUCTION = _aiCustomSysPrompt
                elif _aiCustomTone is not None:
                    SYSTEM_INSTRUCTION = myConfig.aiSysPrompt(_aiCustomTone)
                else:
                    SYSTEM_INSTRUCTION = myConfig.aiSysPrompt()
                logging.debug('[DAEMON][GenAI] Instructions Système (repr) :: %s', repr(SYSTEM_INSTRUCTION))
                
                genConfig = types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    thinking_config=THINKING_CONFIG,
                    tools=[GOOGLE_SEARCH_TOOL],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)  # aucun outil de fonction Python : l'AFC du SDK n'a pas lieu d'être activé
                )
                response = TTSCast.callGeminiWithRetry('[DAEMON][GenAI]', _aiTimeout, lambda timeoutMs: client.models.generate_content(
                    model=MODEL_ID,
                    contents=_aiPrompt,
                    config=TTSCast.geminiConfigWithTimeout(genConfig, timeoutMs),
                ))
                
                # Logger l'utilisation des tokens et les envoyer à Jeedom
                # Initialisation des variables par défaut
                input_tokens = 0
                output_tokens = 0
                thoughts_tokens = 0
                tool_tokens = 0
                total_tokens = 0
                finish_reason = ''
                safety_blocked = 0
                searchQueries = []
                
                if hasattr(response, 'usage_metadata') and response.usage_metadata:
                    usage = response.usage_metadata
                    input_tokens = getattr(usage, 'prompt_token_count', 0) or 0
                    output_tokens = getattr(usage, 'candidates_token_count', 0) or 0
                    thoughts_tokens = getattr(usage, 'thoughts_token_count', 0) or 0
                    tool_tokens = getattr(usage, 'tool_use_prompt_token_count', 0) or 0
                    total_tokens = getattr(usage, 'total_token_count', 0) or 0
                    # cache_tokens = getattr(usage, 'cached_content_token_count', 0) or 0
                else:
                    logging.warning('[DAEMON][GenAI][TOKENS] usage_metadata absent ou vide dans la réponse - stats à 0')
                
                # Extraire les métriques de qualité et sécurité
                if hasattr(response, 'candidates') and response.candidates:
                    candidate = response.candidates[0]
                    # Finish reason
                    if hasattr(candidate, 'finish_reason') and candidate.finish_reason:
                        finish_reason = str(candidate.finish_reason).replace('FinishReason.', '')
                    # Recherches Google effectuées (grounding) : les tokens de l'outil ne sont pas forcément comptés dans Tool
                    groundingMetadata = getattr(candidate, 'grounding_metadata', None)
                    if groundingMetadata and getattr(groundingMetadata, 'web_search_queries', None):
                        searchQueries = list(groundingMetadata.web_search_queries)
                    # Avg logprobs
                    # if hasattr(candidate, 'avg_logprobs') and candidate.avg_logprobs is not None:
                    #     avg_logprobs = float(candidate.avg_logprobs)
                    # Safety ratings
                    if hasattr(candidate, 'safety_ratings') and candidate.safety_ratings:
                        for rating in candidate.safety_ratings:
                            if hasattr(rating, 'blocked') and rating.blocked:
                                safety_blocked = 1
                                break
                
                # Log complet des stats IA
                logging.info('[DAEMON][GenAI][TOKENS] Model: %s | Input: %d | Output: %d | Thoughts: %d | Tool: %d | Total: %d | FinishReason: %s | SafetyBlocked: %d | GoogleSearches: %d', MODEL_ID, input_tokens, output_tokens, thoughts_tokens, tool_tokens, total_tokens, finish_reason, safety_blocked, len(searchQueries))
                if searchQueries:
                    logging.debug('[DAEMON][GenAI] Recherches Google effectuées :: %s', searchQueries)
                
                # Envoyer les tokens à l'équipement virtuel TTSCast AI Stats uniquement si input_tokens > 0
                # (car input_tokens devrait toujours être > 0 si l'API a fonctionné normalement)
                if input_tokens > 0:
                    try:
                        data = {
                            'ai_tokens_input': input_tokens,
                            'ai_tokens_output': output_tokens,
                            'ai_tokens_thoughts': thoughts_tokens,
                            'ai_google_searches': len(searchQueries),
                            'ai_tokens_total': total_tokens,
                            # 'ai_cache_tokens': cache_tokens,
                            'ai_finish_reason': finish_reason,
                            # 'ai_avg_logprobs': avg_logprobs,
                            'ai_safety_blocked': safety_blocked
                        }
                        Comm.sendToJeedom.add_changes('aiStats::TTSCast_AI_Stats', data)  # type: ignore
                        logging.debug('[DAEMON][GenAI][TOKENS] Stats envoyées à Jeedom')
                    except Exception as e:
                        logging.warning('[DAEMON][GenAI][TOKENS] Erreur lors de l\'envoi des tokens à Jeedom: %s', e)
                else:
                    logging.warning('[DAEMON][GenAI][TOKENS] Aucun token reçu (input=0) - stats non envoyées à Jeedom')
                
                if not response.text:
                    logging.warning('[DAEMON][GenAI] Aucune réponse générée par Gemini — extrait : %s', repr(_aiPrompt[:80]))
                    return None
                else:
                    raw_text = response.text.strip()
                    logging.debug('[DAEMON][GenAI] Réponse générée par Gemini (repr) :: %s', repr(raw_text))
                    return raw_text
            else:
                logging.warning('[DAEMON][GenAI] Clé (JSON ou Api) et/ou ID de projet Google invalide :: %s, %s, %s', myConfig.gCloudApiKey, myConfig.secretMask if myConfig.aiApiKey else "N/A", myConfig.aiProjectID)
                return None
        except Exception as e:
            logging.error('[DAEMON][GenAI] Erreur :: %s | modèle : %s | extrait : %s%s', e, _aiModelId, repr(_aiPrompt[:80]), TTSCast.geminiErrorAdvice(e))
            return None

    @staticmethod
    def geminiTTS(ttsText: str, voiceName: str, style: str = '', streaming: bool = False, model: str | None = None):
        """
        Génère l'audio TTS via l'API Gemini.
        - model : modèle Gemini TTS pour cette synthèse (option ttsmodel) ; None = modèle par défaut du plugin.
        - streaming=False (défaut) : bloquant, retourne les bytes WAV complets ou None.
        - streaming=True : pré-lit le premier chunk pour détecter le format audio réel,
          retourne (stream_iterator, first_chunk_bytes, sampleRate, channels) ou None.
          Utilisé exclusivement par le mode streaming Gemini TTS dans getTTS.
        """
        modelId = TTSCast.resolveGeminiTTSModel(model)
        try:
            # ── Authentification ──────────────────────────────────────────────
            if not ((myConfig.gCloudApiKey != 'noKey' and myConfig.aiProjectID != 'noProjectID') or myConfig.aiApiKey != 'noKey'):
                logging.warning('[DAEMON][GeminiTTS] Clé API IA non configurée.')
                return None

            if myConfig.aiAuthMode == 'oauth2' and myConfig.gCloudApiKey != 'noKey':
                gKey = os.path.join(myConfig.configFullPath, myConfig.gCloudApiKey)
                if not os.path.exists(gKey):
                    logging.error('[DAEMON][GeminiTTS] Impossible de charger le fichier JSON :: %s', gKey)
                    return None
                logging.debug('[DAEMON][GeminiTTS] Chargement des credentials OAuth2 :: %s', myConfig.gCloudApiKey)
                credentials = service_account.Credentials.from_service_account_file(gKey, scopes=myConfig.aiScopes)
                client = genai.Client(enterprise=True, project=myConfig.aiProjectID, location='global', credentials=credentials)
            elif myConfig.aiAuthMode == 'apikey' and myConfig.aiApiKey != 'noKey':
                logging.debug('[DAEMON][GeminiTTS] Client API key :: %s', myConfig.secretMask)
                client = genai.Client(api_key=myConfig.aiApiKey, http_options=types.HttpOptions(api_version=myConfig.geminiApiVersion))
            else:
                logging.error('[DAEMON][GeminiTTS] Mode auth invalide ou clé manquante (mode configuré : %s).', myConfig.aiAuthMode)
                return None

            # ── Prompt & configuration audio ──────────────────────────────────
            # Le texte est une transcription lue mot pour mot : le style passe par speech_metadata
            # (placé dans le texte, il serait lu à voix haute).
            prompt = [types.Content(role='user', parts=[types.Part(
                text=ttsText,
                speech_metadata=types.SpeechMetadata(style=style) if style else None
            )])]
            genConfig = types.GenerateContentConfig(
                response_modalities=['AUDIO'],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),  # aucun outil de fonction Python : l'AFC du SDK n'a pas lieu d'être activé
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voiceName)
                    )
                )
            )
            logging.debug('[DAEMON][GeminiTTS] Modèle :: %s | Voix :: %s | Style :: %s | Mode :: %s',
                          modelId, voiceName, style if style else 'N/A',
                          'stream' if streaming else 'buffered')

            if streaming:
                # ── Mode streaming : pré-lecture du premier chunk ─────────────
                # La relance ne couvre que l'ouverture du flux, jusqu'au premier chunk audio : une coupure en cours de lecture n'est pas relancée
                def openStream(_timeoutMs):
                    # Délai complet à chaque tentative (et non le temps restant) : pour httpx2 il s'applique à chaque lecture,
                    # donc aussi entre les chunks pendant toute la diffusion du flux (geminiTTSStream)
                    streamIterator = client.models.generate_content_stream(
                        model=modelId,
                        contents=prompt,
                        config=TTSCast.geminiConfigWithTimeout(genConfig, myConfig.geminiTTSTimeout * 1000),
                    )
                    for chunk in streamIterator:
                        if (chunk.candidates
                                and (content := chunk.candidates[0].content)
                                and content.parts
                                and (blob := content.parts[0].inline_data)
                                and blob.data):
                            return streamIterator, blob
                    return None

                opened = TTSCast.callGeminiWithRetry('[DAEMON][GeminiTTS]', myConfig.geminiTTSTimeout, openStream)
                if opened is not None:
                    streamIterator, blob = opened
                    mime_type = blob.mime_type or ''
                    rate_match = re.search(r'rate=(\d+)', mime_type)
                    channels_match = re.search(r'channels=(\d+)', mime_type)
                    sampleRate = int(rate_match.group(1)) if rate_match else 24000
                    channels = int(channels_match.group(1)) if channels_match else 1
                    logging.debug('[DAEMON][GeminiTTS] Premier chunk stream :: mime=%s | rate=%d | channels=%d | riff=%s', mime_type, sampleRate, channels, blob.data[:4] == b'RIFF')
                    return streamIterator, blob.data, sampleRate, channels, client
                logging.error('[DAEMON][GeminiTTS] Streaming :: aucun chunk audio reçu | voix : %s | extrait : %s', voiceName, repr(ttsText[:80]))
                return None

            else:
                # ── Mode buffered : réponse complète, encapsulation WAV ───────
                response = TTSCast.callGeminiWithRetry('[DAEMON][GeminiTTS]', myConfig.geminiTTSTimeout, lambda timeoutMs: client.models.generate_content(
                    model=modelId,
                    contents=prompt,
                    config=TTSCast.geminiConfigWithTimeout(genConfig, timeoutMs),
                ))
                if hasattr(response, 'usage_metadata') and response.usage_metadata:
                    usage = response.usage_metadata
                    input_tokens = getattr(usage, 'prompt_token_count', 0) or 0
                    output_tokens = getattr(usage, 'candidates_token_count', 0) or 0
                    total_tokens = getattr(usage, 'total_token_count', 0) or 0
                    logging.info('[DAEMON][GeminiTTS][TOKENS] Model: %s | Input: %d | Output: %d | Total: %d',
                                 modelId, input_tokens, output_tokens, total_tokens)
                if (response.candidates
                        and (content := response.candidates[0].content)
                        and content.parts
                        and (blob := content.parts[0].inline_data)
                        and blob.data):
                    audio_data = blob.data
                    mime_type = blob.mime_type or ''
                    logging.debug('[DAEMON][GeminiTTS] Audio généré :: %d bytes | mime_type :: %s', len(audio_data), mime_type)
                    # L'API Gemini TTS retourne du PCM brut (ex: "audio/l16; rate=24000; channels=1")
                    if 'wav' not in mime_type.lower():
                        rate_match = re.search(r'rate=(\d+)', mime_type)
                        channels_match = re.search(r'channels=(\d+)', mime_type)
                        sample_rate = int(rate_match.group(1)) if rate_match else 24000
                        channels = int(channels_match.group(1)) if channels_match else 1
                        buf = io.BytesIO()
                        with wave.open(buf, 'wb') as wf:
                            wf.setnchannels(channels)
                            wf.setsampwidth(2)   # 16-bit signed little-endian (PCM L16)
                            wf.setframerate(sample_rate)
                            wf.writeframes(audio_data)
                        audio_data = buf.getvalue()
                        logging.debug('[DAEMON][GeminiTTS] PCM encapsulé en WAV :: %d bytes | rate :: %d Hz | channels :: %d',
                                      len(audio_data), sample_rate, channels)
                    else:
                        logging.debug('[DAEMON][GeminiTTS] Audio WAV natif retourné :: %d bytes', len(audio_data))
                    return audio_data
                logging.warning('[DAEMON][GeminiTTS] Aucune donnée audio dans la réponse | voix : %s | extrait : %s', voiceName, repr(ttsText[:80]))
                return None

        except Exception as e:
            logging.error('[DAEMON][GeminiTTS] Exception :: %s | Modèle : %s | Voix : %s | Mode : %s | Extrait : %s%s', e, modelId, voiceName, 'stream' if streaming else 'buffered', repr(ttsText[:80]), TTSCast.geminiErrorAdvice(e))
            logging.debug(traceback.format_exc())
            return None

    @staticmethod
    def geminiTTSStream(streamIterator, firstChunkBytes: bytes, sampleRate: int, channels: int, pipePath: str, cacheFilePath: str = '', _client=None, queueTicket=None):  # noqa: ARG004 — _client maintenu en vie pour éviter la fermeture des sockets httpx2
        """
        Écrit le stream TTS Gemini dans le named pipe (mkfifo).
        Reçoit l'itérateur de stream déjà initié et le premier chunk pré-lu.
        Construit le WAV pour la mise en cache si cacheFilePath fourni.
        queueTicket : notification de la file d'attente, informée de la fin de l'envoi (plafond de lecture d'un flux live).
        """
        fd = None
        pcmBuffer = [firstChunkBytes]
        try:
            # Ouvrir le pipe en écriture non-bloquant avec retry 10 s
            deadline = time.time() + 10.0
            while time.time() < deadline:
                try:
                    fd = os.open(pipePath, os.O_WRONLY | os.O_NONBLOCK)  # type: ignore[attr-defined]  # POSIX only — cible Debian
                    break
                except OSError as oe:
                    if oe.errno == errno.ENXIO:
                        time.sleep(0.005)  # 5ms — réduit la latence avant la première écriture dans le pipe
                        fd = None
                        continue
                    raise
            if fd is None:
                if queueTicket is not None and queueTicket.state == waitqueue.ORPHANED:
                    logging.debug('[DAEMON][GeminiTTSStream] Notification abandonnée par la file : flux non diffusé :: %s', pipePath)
                else:
                    logging.error('[DAEMON][GeminiTTSStream] Timeout (10s) : aucun lecteur sur le pipe :: %s', pipePath)
                return None

            # Retirer O_NONBLOCK après l'ouverture : les écritures doivent bloquer si le buffer est plein
            os.set_blocking(fd, True)  # type: ignore[attr-defined]  # POSIX only — cible Debian
            logging.debug('[DAEMON][GeminiTTSStream] Pipe ouvert en écriture, démarrage du streaming')

            # Header WAV RIFF pour stream de durée inconnue
            # audio/L16 (RFC 2586) attend du big-endian, mais Gemini retourne du PCM little-endian.
            # audio/wav accepte du PCM LE nativement — patch des tailles à 0x7FFFFFFF pour stream ouvert.
            _wavBuf = io.BytesIO()
            with wave.open(_wavBuf, 'wb') as _wh:
                _wh.setnchannels(channels)
                _wh.setsampwidth(2)
                _wh.setframerate(sampleRate)
                _wh.writeframes(b'')
            _wavHeader = bytearray(_wavBuf.getvalue())
            _wavHeader[4:8]   = b'\xff\xff\xff\x7f'  # RIFF chunk size : durée inconnue
            _wavHeader[40:44] = b'\xff\xff\xff\x7f'  # data chunk size : durée inconnue
            os.write(fd, bytes(_wavHeader))

            # Écrire le premier chunk déjà pré-lu
            os.write(fd, firstChunkBytes)

            # Continuer l'itération du stream
            for chunk in streamIterator:
                if (chunk.candidates
                        and (content := chunk.candidates[0].content)
                        and content.parts
                        and (blob := content.parts[0].inline_data)
                        and blob.data):
                    pcmBuffer.append(blob.data)
                    os.write(fd, blob.data)

            os.close(fd)
            fd = None
            logging.debug('[DAEMON][GeminiTTSStream] Streaming PCM terminé :: %d chunks', len(pcmBuffer))

            # Construire le WAV pour la mise en cache
            allPcm = b''.join(pcmBuffer)
            buf = io.BytesIO()
            with wave.open(buf, 'wb') as wf:
                wf.setnchannels(channels)
                wf.setsampwidth(2)
                wf.setframerate(sampleRate)
                wf.writeframes(allPcm)
            wavBytes = buf.getvalue()
            logging.debug('[DAEMON][GeminiTTSStream] WAV cache :: %d bytes | rate=%d | channels=%d', len(wavBytes), sampleRate, channels)
            if cacheFilePath:
                with open(cacheFilePath, 'wb') as f:
                    f.write(wavBytes)
                logging.debug('[DAEMON][GeminiTTSStream] Fichier TTS Gemini stream mis en cache :: %s', cacheFilePath)
                _t = time.time()
                logging.info('[TIMING][GeminiStream] t2_cacheWritten :: %.3f (%s)', _t, datetime.datetime.fromtimestamp(_t).strftime('%H:%M:%S.') + f'{int((_t % 1) * 1000):03d}')
            return wavBytes
        except BrokenPipeError:
            # Le client (Chromecast via proxy PHP) a fermé la connexion avant la fin du stream
            # Ce comportement est attendu si le Chromecast déconnecte (LOAD_FAILED, stop, etc.)
            logging.warning('[DAEMON][GeminiTTSStream] Client déconnecté avant la fin du stream (Broken pipe)')
            return None
        except Exception as e:
            logging.error('[DAEMON][GeminiTTSStream] Exception :: %s | chunks reçus : %d', e, len(pcmBuffer))
            logging.debug(traceback.format_exc())
            return None
        finally:
            if queueTicket is not None:
                # PCM 16 bits : 2 octets par échantillon et par canal
                queueTicket.streamAudioSeconds = sum(len(chunk) for chunk in pcmBuffer) / max(sampleRate * channels * 2, 1)
                queueTicket.streamEndedAt = time.monotonic()
            if fd is not None:
                try:
                    os.close(fd)
                except Exception:
                    pass
            try:
                os.unlink(pipePath)
            except Exception:
                pass

    @staticmethod
    def handleAiReformat(message):
        """
        Handler synchrone pour aiReformat.
        Appelé directement depuis jeedom_socket_handler.handle() — répond sur le socket.
        """
        text = message.get('text', '')
        ttsOptions = message.get('ttsOptions')
        logging.debug('[DAEMON][SYNC][aiReformat] Texte :: %s', text[:80] if text else '')

        if not text:
            return {'reformulated': '', 'original': ''}

        # Parser les options depuis ttsOptions (même format JSON brut que pour getTTS)
        aiSysPrompt = None
        aiTone = None
        aiModel = None
        aiThinking = None
        if ttsOptions:
            try:
                options_json = json.loads('{' + ttsOptions + '}')
                aiSysPrompt = options_json.get('aisysprompt')
                aiTone = options_json.get('aitone')
                aiModel = options_json.get('aimodel')
                aiThinking = options_json.get('aithinking')
            except Exception as e:
                logging.warning('[DAEMON][SYNC][aiReformat] Impossible de parser les options :: %s', e)

        reformulated = TTSCast.genAI(text, aiSysPrompt, aiTone, aiModel, aiThinking)
        if reformulated is None:
            logging.warning('[DAEMON][SYNC][aiReformat] genAI retourne None — retour texte original')
            reformulated = text

        logging.debug('[DAEMON][SYNC][aiReformat] Résultat :: %s', reformulated[:80] if reformulated else '')
        return {'reformulated': reformulated, 'original': text}

    @staticmethod
    def handleGetDefaultPrompt(message):
        """
        Handler synchrone pour getDefaultPrompt.
        Retourne le prompt système par défaut (sans ton personnalisé).
        """
        logging.debug('[DAEMON][SYNC][getDefaultPrompt] Requête reçue')
        return {'prompt': myConfig.aiSysPrompt()}

    @staticmethod
    def resolvePiperSpeaker(requested, voiceKey, logTag):
        """
        Locuteur Piper à utiliser : celui de l'option "speaker" s'il existe dans la voix, sinon le locuteur par défaut de la voix,
        c'est-à-dire l'ID Locuteur de la configuration pour la voix de la configuration et le premier locuteur (0) pour une autre voix
        (option "voice"), l'ID Locuteur de la configuration n'ayant de sens que pour sa voix.
        Nombre de locuteurs lu dans le catalogue des voix ; pour une voix absente du catalogue, tout numéro positif ou nul est accepté.
        """
        defaultSpeaker = myConfig.piperSpeakerId if voiceKey == myConfig.piperVoiceName else 0
        if requested is None:
            return defaultSpeaker
        speakerId = None
        if isinstance(requested, int) and not isinstance(requested, bool):
            speakerId = requested
        elif isinstance(requested, str) and requested.strip().isascii() and requested.strip().isdigit():
            speakerId = int(requested.strip())
        numSpeakers = PiperModelManager.fetchVoicesCatalog(myConfig.piperVoicesCatalogPath).get(voiceKey, {}).get('num_speakers')
        if speakerId is None or speakerId < 0 or (isinstance(numSpeakers, int) and speakerId >= numSpeakers):
            if not isinstance(numSpeakers, int):
                _range = ''
            elif numSpeakers <= 1:
                _range = ' (un seul locuteur : 0)'
            else:
                _range = f' (0 à {numSpeakers - 1})'
            logging.warning('%s Option "speaker" ignorée : %r n\'est pas un locuteur de la voix %s%s. Locuteur par défaut utilisé : %s.', logTag, requested, voiceKey, _range, defaultSpeaker)
            return defaultSpeaker
        return speakerId

    @staticmethod
    def piperTTS(text, voiceKey, speakerId=0):
        """
        Génère l'audio TTS via Piper (local, hors-ligne), avec la pause de la configuration entre les phrases.
        Charge le modèle ONNX en cache mémoire pour éviter les rechargements successifs.
        Retourne les bytes WAV PCM 16-bit mono, ou None en cas d'erreur.
        """
        try:
            if not _PIPER_AVAILABLE or PiperVoice is None or SynthesisConfig is None:
                logging.error('[DAEMON][PiperTTS] piper-tts non disponible (dépendances manquantes — réinstallez les dépendances depuis la page du plugin).')
                return None

            onnxPath, configPath = PiperModelManager.ensureModel(
                voiceKey, myConfig.piperModelsDir, myConfig.piperVoicesCatalogPath
            )

            # Cache mémoire — recharger uniquement si la voix change
            if myConfig.piperVoiceCache['key'] != voiceKey:
                logging.debug('[DAEMON][PiperTTS] Chargement modèle ONNX :: %s', voiceKey)
                myConfig.piperVoiceCache['model'] = PiperVoice.load(onnxPath, config_path=configPath, use_cuda=False)
                myConfig.piperVoiceCache['key'] = voiceKey
                logging.debug('[DAEMON][PiperTTS] Modèle chargé :: %s', voiceKey)

            piperVoice = myConfig.piperVoiceCache['model']
            if piperVoice is None:
                raise RuntimeError(f'Modèle Piper non chargé pour la voix :: {voiceKey}')
            # Locuteur toujours transmis (0 = premier locuteur) : sans lui, Piper prendrait le locuteur par défaut de la voix
            synConfig = SynthesisConfig(speaker_id=speakerId, sentence_silence=myConfig.piperSentenceSilence)

            buf = io.BytesIO()
            with wave.open(buf, 'wb') as wav:
                piperVoice.synthesize_wav(text, wav, syn_config=synConfig)

            logging.debug('[DAEMON][PiperTTS] Synthèse terminée :: %s | speaker=%s | pause=%s s | %d bytes', voiceKey, speakerId, myConfig.piperSentenceSilence, buf.tell())
            return buf.getvalue()

        except Exception as e:
            logging.error('[DAEMON][PiperTTS] Erreur :: %s | voix : %s | extrait : %s', e, voiceKey, repr(text[:80]))
            logging.debug(traceback.format_exc())
            return None

class CastLaunchFailed(Exception):
    """ Lecture non démarrée : l'enceinte n'a pas répondu au lancement, ou l'a refusé (déjà signalé dans le log) """


class Functions:
    """ Class Functions """

    @staticmethod
    def resolveCanonicalUUID(current_uuid_str):
        """
        Trouve un UUID 'canonique' pour un équipement (Member <-> Group), basé sur l'activité de la file d'attente.
        Utilisée à la fois par le système de queue (waitQueueRegister) et par le tracking de session (trackPluginSession/
        computePlaybackOwner) — un membre et son groupe doivent partager la même identité pour ces deux usages.
        Permet de lier Member -> Group ou Group -> Member si une file est déjà active.
        """
        try:
            current_uuid = UUID(current_uuid_str)
        except ValueError:
            return current_uuid_str

        def _queueActive(uuid_key):
            queue = myConfig.deviceQueues.get(uuid_key)
            return queue is not None and queue.isActive()

        # 1. Si la queue existe déjà pour cet UUID et est active, on l'utilise (Priorité locale)
        if _queueActive(current_uuid_str):
            return current_uuid_str

        # 2. Si c'est un membre, est-il dans un groupe actif ?
        for group_uuid, mz in list(myConfig.NETCAST_GROUPS.items()):  # copie : le dictionnaire peut être modifié par la découverte / castRemove
            # mz.members contient des chaines UUID (parfois sans tirets)
            member_found = False
            try:
                for m_str in mz.members:
                    if UUID(m_str) == current_uuid:
                        member_found = True
                        break
            except Exception:
                pass
            
            if member_found:
                # Si ce groupe a une file active, on s'y greffe
                if _queueActive(str(group_uuid)):
                    logging.debug(f'[DAEMON][ResolveCanonical] Redirected Member {current_uuid_str} to Group {str(group_uuid)}')
                    return str(group_uuid)

        # 3. Si c'est un groupe, est-ce qu'un membre est actif ?
        mz = myConfig.NETCAST_GROUPS.get(current_uuid)  # lecture unique : le groupe peut être retiré entre un test et un accès
        if mz is not None:
            try:
                for m_str in mz.members:
                    m_uuid = UUID(m_str)
                    m_key = str(m_uuid)
                    if _queueActive(m_key):
                        logging.debug(f'[DAEMON][ResolveCanonical] Redirected Group {current_uuid_str} to Member {m_key}')
                        return m_key
            except Exception:
                pass

        return current_uuid_str

    @staticmethod
    def trackPluginSession(googleUUID, controller, cast):
        """Mémorise le media_session_id associé au dernier lancement plugin réussi sur ce device.
        Utilisé par computePlaybackOwner() pour distinguer une lecture pilotée par le plugin d'une lecture externe.
        Résout l'UUID canonique en interne — accepte indifféremment un UUID brut ou déjà résolu (idempotent)."""
        targetUUID = Functions.resolveCanonicalUUID(googleUUID)
        mediaSessionId = cast.media_controller.status.media_session_id
        myConfig.pluginSessions[targetUUID] = {
            'mediaSessionId': mediaSessionId,
            'controller': controller
        }
        logging.debug(f'[DAEMON][PlaybackOwner] TrackSession {targetUUID} :: controller={controller} mediaSessionId={mediaSessionId}')

    @staticmethod
    def isMediaBusy(mediaStatus):
        """Retourne True si un media_controller.status indique une lecture en cours (PLAYING ou PAUSED).
        Centralise la formule utilisée pour is_busy/playback_owner (scan périodique, MyMediaStatusListener)."""
        return bool(mediaStatus and (mediaStatus.player_is_playing or mediaStatus.player_is_paused))

    @staticmethod
    def waitPlaybackEnd(cast, sessionBefore, requestedAt, logTag, mediaUrl=None, contentBefore=None, clock=time.monotonic, sleep=time.sleep):
        """Attend la fin de la lecture lancée sur cast (TTS, son) et retourne la raison de la fin :
        - 'finished' : fin normale ;
        - 'interrupted' : session arrêtée (force, arrêt de l'application, coupure de la connexion Cast) ;
        - 'replaced' : un autre média a pris la place sur l'enceinte (ne pas l'arrêter) ;
        - 'error' : échec de chargement ou erreur de lecture ;
        - 'notStarted' : lecture pas démarrée dans le délai cmdWaitTimeout ;
        - 'stalled' : lecture sans progression (pause, mise en mémoire tampon, position figée) pendant cmdWaitTimeout, ou flux LIVE
          entièrement envoyé encore en lecture alors que le temps passé en lecture dépasse la durée de son audio de cmdWaitTimeout, et au
          moins cmdWaitTimeout après la fin de l'envoi ;
        - 'orphaned' : notification déclarée bloquée par la file d'attente, la suivante occupe l'enceinte (ne plus rien y faire).
        L'échéance de la notification dans la file d'attente suit la progression (waitqueue.progress).
        Notre session est la première dont l'identifiant diffère de sessionBefore (relevé avant quick_play), ou celle qui affiche mediaUrl :
        l'enceinte renumérote ses sessions à partir de 1 à chaque lancement d'application, un même identifiant ne prouve donc rien.
        Si l'enceinte affichait déjà mediaUrl avant le lancement (contentBefore, même TTS rejoué depuis le cache), il faut en plus
        une lecture en cours (PLAYING ou BUFFERING) pour écarter l'état restant de la diffusion précédente.
        Une lecture qui progresse n'a aucune limite de durée : l'état est redemandé à l'enceinte toutes les playbackStatusRefresh
        secondes, et seule une nouvelle position plus avancée (ou un flux LIVE qui répond en lecture) compte comme progression.
        requestedAt : time.monotonic() relevé avant quick_play, pour ne retenir que les échecs de chargement postérieurs."""
        timeout = myConfig.cmdWaitTimeout
        uuidStr = str(cast.uuid)
        startedAt = clock()
        lastRefresh = startedAt
        lastProgress = startedAt
        ourSession = None
        hasPlayed = False
        maxPosition = None
        previousState = None
        errorCode = None  # code d'échec de chargement remonté par l'enceinte (reason 'error')
        playedSeconds = 0.0  # temps passé en lecture (PLAYING), comparé à la durée de l'audio d'un flux LIVE
        lastTick = startedAt
        liveOverrun = False
        lastUpdated = cast.media_controller.status.last_updated
        queueTicket = waitqueue.current()
        waitqueue.phase('lecture', timeout, startedAt)
        reason = None
        while reason is None:
            now = clock()
            if previousState == 'PLAYING':
                playedSeconds += now - lastTick
            lastTick = now
            if waitqueue.isOrphaned():
                reason = 'orphaned'
                break
            status = cast.media_controller.status
            sessionId = status.media_session_id
            state = status.player_state
            if ourSession is None and sessionId is not None and (
                sessionId != sessionBefore
                or (mediaUrl and status.content_id == mediaUrl and (contentBefore != mediaUrl or state in ('PLAYING', 'BUFFERING')))
            ):
                ourSession = sessionId

            loadFailure = myConfig.loadFailures.get(uuidStr)
            if loadFailure is not None and loadFailure[0] >= requestedAt:
                reason = 'error'
                errorCode = loadFailure[1]
            elif ourSession is not None and sessionId is None:
                reason = 'interrupted'
            elif ourSession is not None and sessionId != ourSession:
                reason = 'replaced'
            elif ourSession is not None:
                if state == 'IDLE' and status.idle_reason == 'ERROR':
                    reason = 'error'
                elif state == 'IDLE' and status.idle_reason == 'INTERRUPTED':
                    reason = 'replaced'
                elif state == 'IDLE' and status.idle_reason in ('FINISHED', 'CANCELLED'):
                    reason = 'finished'
                elif hasPlayed and state not in ('PLAYING', 'PAUSED', 'BUFFERING'):
                    reason = 'finished'
                elif state == 'PLAYING':
                    position = status.current_time
                    if not hasPlayed:
                        hasPlayed = True
                        logging.debug('%s Diffusion en cours :: %s', logTag, str(status))
                    fresh = status.last_updated != lastUpdated
                    if previousState != 'PLAYING' or (fresh and (
                        status.stream_type == 'LIVE' or maxPosition is None or (position is not None and position > maxPosition)
                    )):
                        lastProgress = now
                        waitqueue.progress(timeout, now)
                    if position is not None:
                        maxPosition = position if maxPosition is None else max(maxPosition, position)
                elif previousState == 'PLAYING':
                    lastProgress = now  # la lecture avançait jusqu'à ce changement d'état (pause, mise en mémoire tampon)
                    waitqueue.progress(timeout, now)
                previousState = state
            lastUpdated = status.last_updated

            if reason is None:
                streamEnded = queueTicket is not None and queueTicket.streamEndedAt is not None
                if not hasPlayed and now - startedAt >= timeout:
                    reason = 'notStarted'
                elif hasPlayed and now - lastProgress >= timeout:
                    reason = 'stalled'
                elif (streamEnded and playedSeconds >= (queueTicket.streamAudioSeconds or 0) + timeout
                      and now - queueTicket.streamEndedAt >= timeout):
                    reason = 'stalled'  # flux live entièrement lu, mais l'enceinte reste en lecture
                    liveOverrun = True

            if reason is None:
                if now - lastRefresh >= myConfig.playbackStatusRefresh:
                    lastRefresh = now
                    try:
                        cast.media_controller.update_status()
                    except Exception as e:
                        logging.debug('%s Demande d\'état à l\'enceinte impossible :: %s', logTag, e)
                sleep(0.1)

        castName = getattr(cast, 'name', uuidStr)
        if reason == 'error':
            Functions.reportPlaybackError(logTag, uuidStr, castName, errorCode, mediaUrl, status)
        elif reason == 'notStarted':
            logging.warning('%s Lecture non démarrée sur %s après %ds : arrêt de la diffusion (état : %s)', logTag, castName, timeout, state)
        elif reason == 'stalled' and liveOverrun:
            logging.warning('%s Lecture toujours en cours sur %s %ds après la fin de l\'audio (%ds) : arrêt de la diffusion', logTag, castName, timeout, int(queueTicket.streamAudioSeconds or 0))
        elif reason == 'stalled':
            logging.warning('%s Lecture sans progression sur %s depuis %ds (état : %s) : arrêt de la diffusion', logTag, castName, timeout, state)
        elif reason == 'interrupted':
            logging.info('%s Lecture interrompue sur %s (arrêt de l\'application ou coupure de la connexion)', logTag, castName)
        elif reason == 'replaced':
            logging.info('%s Lecture remplacée sur %s par un autre média, qui n\'est pas arrêté', logTag, castName)
        elif reason == 'orphaned':
            logging.debug('%s Notification déclarée bloquée par la file : fin du suivi sur %s, sans action sur l\'enceinte', logTag, castName)
        else:
            logging.debug('%s Fin de lecture sur %s', logTag, castName)
        return reason

    @staticmethod
    def computePlaybackOwner(targetUUID, currentMediaSessionId, isBusy, appId=None):
        """Retourne 'IDLE' / 'NOTIFICATION' / 'PLUGIN' / 'EXTERNAL' / 'DASHCAST' selon qui possède la session média active.
        'NOTIFICATION' = TTS/son ; 'PLUGIN' = média persistant (radio/media/youtube) ; 'DASHCAST' = app DashCast active (sans session média).
        start_app ne remonte 'PLUGIN' que si l'app lancée expose elle-même une session média standard.
        Compare currentMediaSessionId à l'entrée enregistrée dans pluginSessions ; purge uniquement sur mismatch."""
        if appId == myConfig.dashCastAppId:
            return 'DASHCAST'
        if not isBusy:
            return 'IDLE'
        tracked = myConfig.pluginSessions.get(targetUUID)
        if tracked and tracked['mediaSessionId'] == currentMediaSessionId:
            return 'NOTIFICATION' if tracked['controller'] in ('tts', 'sounds', 'customsounds') else 'PLUGIN'
        myConfig.pluginSessions.pop(targetUUID, None)
        return 'EXTERNAL'

    @staticmethod
    def waitQueueRegister(googleUUID, cmdWait, cmdForce, callerName, callerPid):
        """Prend la place dans la file IMMÉDIATEMENT, sans attendre le tour (voir waitqueue.py).
        Appelée depuis socketRegisterQueue (boucle des commandes), avant le démarrage du thread : l'ordre d'arrivée est conservé.
        cmdWait : entier déjà validé (parseWaitOption) ou None. Retourne le ticket."""

        targetUUID = Functions.resolveCanonicalUUID(googleUUID)
        if targetUUID != googleUUID:
            logging.debug(f'[DAEMON][WaitQueue][{callerName}] Resolved Linked UUID {googleUUID} -> {targetUUID}')

        queue = myConfig.deviceQueues.get(targetUUID)
        if queue is None:
            queue = myConfig.deviceQueues[targetUUID] = waitqueue.DeviceQueue(targetUUID, myConfig)

        # force : passe devant tout le monde ; la file est gelée jusqu'à sa sortie. La diffusion en cours est coupée au tour de
        # la notification (waitQueueHold) : la boucle des commandes n'attend pas l'enceinte
        if cmdForce:
            ticket = queue.register('force', callerName)
            logging.debug(f'[DAEMON][WaitQueue][{callerName}] Register Force {targetUUID}')
            return ticket

        if cmdWait is None:
            ticket = queue.register('auto', callerName)
            logging.debug(f'[DAEMON][WaitQueue][{callerName}] Registered auto ticket={ticket.number} for {targetUUID}')
        else:
            ticket = queue.register('wait', callerName, waitValue=int(cmdWait), pid=callerPid)
            logging.debug(f'[DAEMON][WaitQueue][{callerName}] Registered wait={ticket.waitValue} #{ticket.order} pid={callerPid} ticket={ticket.number} for {targetUUID}')
        return ticket

    @staticmethod
    def parseWaitOption(value):
        """Option wait : nombre entier positif ou nul (un nombre décimal est tronqué). Retourne None si absente ou invalide."""
        if value is None:
            return None
        try:
            wait = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return wait if wait >= 0 else None

    @staticmethod
    def parseBoolOption(value):
        """Option booléenne (force, ding, genai…) : un texte vaut faux s'il s'agit de "false", "0", "no", "non", "off" ou d'un texte vide ;
        toute autre valeur suit sa vérité Python."""
        if isinstance(value, str):
            return value.strip().lower() not in ('', 'false', '0', 'no', 'non', 'off')
        return bool(value)

    @staticmethod
    def socketRegisterQueue(uuid_str, options_str, callerPid, callerName='Socket'):
        """Parse les options wait/force et enregistre SYSTÉMATIQUEMENT un ticket en queue AVANT de démarrer le thread
        (même sans wait/force — mise en file automatique). Garantit que l'ordre d'arrivée des commandes est
        préservé, indépendamment des durées de traitement.
        Retourne (queueRegistered, ticket)."""
        cmdWait = None
        cmdForce = False
        try:
            if options_str:
                options_json = json.loads("{" + options_str + "}")
                rawWait = options_json.get('wait', None)
                cmdWait = Functions.parseWaitOption(rawWait)
                if rawWait is not None and cmdWait is None:
                    logging.warning('[DAEMON][SOCKET] Option "wait" ignorée : valeur %s invalide (nombre entier positif ou nul attendu). Notification mise en file sans ordre "wait".', json.dumps(rawWait, ensure_ascii=False))
                cmdForce = Functions.parseBoolOption(options_json.get('force', False))

            _uuid_obj = UUID(uuid_str)
            if _uuid_obj in myConfig.NETCAST_DEVICES:
                return True, Functions.waitQueueRegister(uuid_str, cmdWait, cmdForce, callerName, callerPid)
            logging.warning('[DAEMON][SOCKET] WaitQueue: Chromecast introuvable pour UUID :: %s', uuid_str)
        except Exception as _e:
            logging.warning('[DAEMON][SOCKET] WaitQueue register error :: %s', _e)
        return False, None

    @staticmethod
    def waitQueueHold(ticket, googleUUID):
        """Attend le tour de la notification (à appeler après la reformulation IA, juste avant la génération et le cast).
        Au tour d'un « force », la diffusion en cours est coupée (forceCut) sur l'appareil de la file et sur googleUUID s'il est
        différent (membre et groupe liés par la file).
        False : notification non diffusée (attente au-delà de l'âge maximal, ou déclarée bloquée pendant sa préparation)."""
        def cut():
            for target in Functions.forceCutTargets(ticket.queue.uuid, googleUUID):
                Functions.forceCut(target)
        return ticket.queue.hold(ticket, cut=cut)

    @staticmethod
    def forceCutTargets(queueUUID, googleUUID):
        """ Enceintes à couper au tour d'un « force » : l'appareil de la file, puis l'enceinte demandée si elle est différente """
        try:
            same = UUID(str(queueUUID)) == UUID(str(googleUUID))
        except ValueError:
            same = str(queueUUID) == str(googleUUID)
        return [queueUUID] if same else [queueUUID, googleUUID]

    @staticmethod
    def waitQueueExit(ticket):
        """Sortie de la file (diffusée, en erreur ou non diffusée) : sans effet si la notification a déjà été déclarée bloquée."""
        ticket.queue.release(ticket)

    @staticmethod
    def engineTimeout(ttsEngine):
        """Durée maximale (secondes) de la génération d'un TTS par moteur, pour la détection des notifications bloquées."""
        if ttsEngine == 'geminitts':
            return myConfig.geminiTTSTimeout
        if ttsEngine == 'pipertts':
            return myConfig.queuePiperTimeout
        return myConfig.ttsRequestTimeout

    @staticmethod
    def setGroupMembersVolume(membersUUIDs, targetVolume):
        """
        Définit le volume sur une liste de UUIDs (membres d'un groupe) en parallèle.
        Args:
            membersUUIDs (list): Liste des UUIDs des membres.
            targetVolume (float): Volume cible (0.0 à 1.0).
        """
        def _setVol(uuid_dev, vol):
            if uuid_dev in myConfig.NETCAST_DEVICES:
                try:
                    dev = myConfig.NETCAST_DEVICES[uuid_dev]
                    dev.set_volume(vol)
                except Exception as ex:
                    logging.error('[DAEMON][GroupVol] Error on %s :: %s', uuid_dev, ex)

        # Une seule ligne pour tout le groupe (au lieu d'une ligne par membre) — succès individuels non répétés, erreurs toujours détaillées
        _names = [myConfig.NETCAST_DEVICES[u].name for u in membersUUIDs if u in myConfig.NETCAST_DEVICES]
        logging.debug('[DAEMON][GroupVol] Set volume=%s sur %d membre(s) :: %s', targetVolume, len(membersUUIDs), ', '.join(_names) or '(aucun)')

        threads = []
        for member_uuid in membersUUIDs:
            t = threading.Thread(target=_setVol, args=(member_uuid, targetVolume))
            t.start()
            threads.append(t)
        
        for t in threads:
            t.join()

    @staticmethod
    def restoreGroupMembersVolume(volumeSnapshot):
        """
        Restaure les volumes mémorisés pour chaque membre en parallèle.
        Args:
           volumeSnapshot (dict): { uuid: volume_float }
        """
        def _resVol(uuid_dev, vol):
            if uuid_dev in myConfig.NETCAST_DEVICES:
                try:
                    dev = myConfig.NETCAST_DEVICES[uuid_dev]
                    dev.set_volume(vol)
                except Exception as ex:
                    logging.error('[DAEMON][GroupVol] Error restoring %s :: %s', uuid_dev, ex)

        # Une seule ligne pour tout le groupe (au lieu d'une ligne par membre) — succès individuels non répétés, erreurs toujours détaillées
        logging.debug(
            '[DAEMON][GroupVol] Restore volume sur %d membre(s) :: %s',
            len(volumeSnapshot),
            ', '.join(f'{myConfig.NETCAST_DEVICES[u].name}={v}' for u, v in volumeSnapshot.items() if u in myConfig.NETCAST_DEVICES) or '(aucun)'
        )

        threads = []
        for m_uuid, m_vol in volumeSnapshot.items():
            t = threading.Thread(target=_resVol, args=(m_uuid, m_vol))
            t.start()
            threads.append(t)
        
        for t in threads:
            t.join()

    @staticmethod
    def getGroupSnapshot(cast):
        """
        Récupère les volumes actuels des membres d'un groupe.
        Args:
            cast: L'objet chromecast (groupe).
        Returns:
            dict: { uuid: volume_float } ou vide si ce n'est pas un groupe.
        """
        snapshot = {}
        try:
            mz = myConfig.NETCAST_GROUPS.get(cast.uuid)  # lecture unique : le groupe peut être retiré entre un test et un accès
            if mz is not None:
                # Une paire stéréo apparaît comme un seul membre (l'enceinte leader), dont le volume pilote les deux enceintes : aucun cas particulier
                for member_uuid_str in mz.members:
                    # Convert string UUID to UUID object used in NETCAST_DEVICES
                    try:
                        member_uuid = UUID(member_uuid_str)
                    except ValueError:
                        logging.warning(f"[DAEMON][GroupSnapshot] Invalid UUID string: {member_uuid_str}")
                        continue

                    dev = myConfig.NETCAST_DEVICES.get(member_uuid)
                    if dev is None:
                        logging.warning(f"[DAEMON][GroupSnapshot] Member {member_uuid} not found in NETCAST_DEVICES")
                    elif dev.socket_client.is_connected and dev.status is not None:
                        snapshot[member_uuid] = dev.status.volume_level
                    else:
                        # Membres connectés en amont (cf. connectGroupMember) : jamais d'attente ici, pour ne pas retarder la diffusion
                        logging.warning(f"[DAEMON][GroupSnapshot] Member {dev.name} ({member_uuid}) not connected, volume not managed")
            else:
                logging.debug(f"[DAEMON][GroupSnapshot] Cast {cast.name} ({cast.uuid}) not in NETCAST_GROUPS")
        except Exception as e:
            logging.error(f"[DAEMON][GroupSnapshot] Error: {e}")
        
        # Une seule ligne consolidée : snapshot final (uuid=volume déjà présent, pas besoin d'une ligne par membre)
        logging.debug(
            "[DAEMON][GroupSnapshot] %s (%s) :: snapshot=%s",
            cast.name, cast.uuid, snapshot
        )
        return snapshot

    @staticmethod
    def markdownToPlainText(text):
        """ Convert Markdown text to plain text and strip emojis for TTS engines """
        # Convert Markdown to HTML and then extract text
        html = markdown.markdown(text)
        soup = BeautifulSoup(html, "html.parser")
        plain = soup.get_text()
        # Strip emojis — not suitable for TTS synthesis (pass through to notifications)
        plain = emoji.replace_emoji(plain, replace=' ')
        return ' '.join(plain.split())

    @staticmethod
    def convertSingleQuoteToDoubleQuote(text: str, showLogs: bool = False, callerFunc: str = "SingleQuote") -> str:
        """
        Remplace une apostrophe (' droite ou ’ typographique) par un guillemet double (") uniquement si le caractère suivant est une lettre accentuée.
        
        Args:
            text: La chaîne de caractères à traiter.
            showLogs: Indique si les logs doivent être affichées.
            callerFunc: Le nom de la fonction appelante (pour les logs).

        Returns:
            result: La chaîne de caractères avec les remplacements effectués.
        """
        # Liste des caractères accentués (minuscules et majuscules)
        char_accented = "éèêëàâäôöîïûüùçÉÈÊËÀÂÄÔÖÎÏÛÜÙÇ"
        
        # L'expression régulière se décompose ainsi :
        # ['’]   : recherche une apostrophe droite ou typographique (les modèles IA produisent souvent la seconde).
        # (      : commence un groupe de capture.
        # [...]  : une classe de caractères, recherche n'importe quel caractère listé à l'intérieur.
        # )      : termine le groupe de capture.
        # Le groupe de capture permet de "retenir" le caractère accentué pour le réutiliser.
        pattern = f"['’]([{char_accented}])"
        
        # La chaîne de remplacement :
        # "      : un guillemet double littéral.
        # \1     : est une référence au contenu du premier groupe de capture
        #          (c'est-à-dire notre caractère accentué).
        replacement = r'"\1'
        
        result = re.sub(pattern, replacement, text)

        # Pour les tests
        if showLogs:
            logging.debug('[DAEMON][%s] Texte avant conversion :: %s', callerFunc, text)
            logging.debug('[DAEMON][%s] Texte après conversion :: %s', callerFunc, result)

        return result

    @staticmethod
    def removeNonUtf8Chars(text):
        return text.encode('utf-8', 'ignore').decode('utf-8')

    @staticmethod
    def checkIfDashCast(chromecast=None):
        if chromecast is not None and (chromecast.status.app_id == myConfig.dashCastAppId):
            logging.debug('[DAEMON][checkIfDashCast] QuitDashCastApp')
            chromecast.quit_app()
            t = 5
            while (chromecast.status.app_id not in [None, 'E8C28D3C']) and t > 0:
                time.sleep(0.1)
                t = t - 0.1
            time.sleep(0.5)
            return True
        else:
            return False

    @staticmethod
    def describeLoadError(code):
        """ Code d'échec de chargement de l'enceinte, lisible : « MEDIA_DECODE (fichier audio illisible ou corrompu), code 102 » """
        if code is None:
            return 'code non communiqué'
        known = myConfig.castLoadErrors.get(code)
        return f'{known[0]} ({known[1]}), code {code}' if known else f'code {code}'

    @staticmethod
    def mediaSource(mediaUrl):
        """ (type, fichier) d'un média lu via le proxy audio du plugin (type : tts, sounds, customsounds, stream), sinon (None, None) """
        if not mediaUrl:
            return None, None
        query = parse_qs(urlparse(mediaUrl).query)
        return query.get('type', [None])[0], query.get('file', [None])[0]

    @staticmethod
    def reportPlaybackError(logTag, uuidStr, castName, errorCode, mediaUrl, status, source=None, name=None):
        """ Échec de lecture (chargement refusé ou erreur de lecture) : avertissement dans le log, avec le fichier en cause, et
        signalement à Jeedom pour le centre de messages. source / name : type de lecture (media, radios, customradios, youtube) et
        nom à afficher ; sans source, déduits de l'URL du proxy audio (TTS, sons) """
        if source is not None:
            sourceType, fileName = source, name
        else:
            sourceType, fileName = Functions.mediaSource(mediaUrl)
            if sourceType == 'stream':
                fileName = None  # tube de diffusion temporaire, sans fichier à désigner
        label = {'radios': 'radio', 'customradios': 'radio', 'youtube': 'vidéo YouTube'}.get(sourceType, 'fichier')
        cause = Functions.describeLoadError(errorCode) if errorCode is not None else 'erreur de lecture'
        logging.warning('%s Lecture en échec sur %s : %s%s :: %s', logTag, castName, cause,
                        f' ({label} : {fileName})' if fileName else '', str(status))
        known = myConfig.castLoadErrors.get(errorCode)
        try:
            Comm.sendToJeedom.send_change_immediate({'playbackError': {  # type: ignore
                'uuid': uuidStr, 'device': castName, 'code': errorCode, 'codeName': known[0] if known else '',
                'source': sourceType or '', 'file': fileName or ''}})
        except Exception as e:
            logging.debug('%s Signalement de l\'échec à Jeedom impossible :: %s', logTag, e)

    @staticmethod
    def orphanedBeforeLaunch(logTag):
        """ True si la commande a été déclarée bloquée par la file : la suivante occupe l'enceinte, rien n'est lancé """
        if waitqueue.isOrphaned():
            logging.debug('%s Commande déclarée bloquée par la file : pas de lancement', logTag)
            return True
        return False

    @staticmethod
    def castQuickPlay(cast, appName, appData, logTag):
        """ Lance la lecture (quick_play) en attendant la réponse de l'enceinte au plus castLaunchTimeout secondes. Sans réponse ou
        en cas de refus, la lecture est suivie si elle a démarré quand même ; sinon CastLaunchFailed, déjà signalée dans le log """
        startedAt = time.monotonic()
        try:
            quick_play.quick_play(cast, appName, appData, timeout=myConfig.castLaunchTimeout)
        except (RequestTimeout, RequestFailed) as e:
            if isinstance(e, RequestTimeout):
                logging.warning('%s Pas de réponse de %s au lancement de la lecture (%s) en %ss', logTag, cast.name, appName, myConfig.castLaunchTimeout)
            else:
                logging.warning('%s Lancement de la lecture refusé par %s ou connexion perdue (%s) :: %s', logTag, cast.name, appName, e)
            if Functions.mediaStarted(cast, appData.get('media_id')):
                logging.info('%s Lecture démarrée sur %s malgré l\'absence de réponse', logTag, cast.name)
                return
            logging.warning('%s Lecture non démarrée sur %s', logTag, cast.name)
            raise CastLaunchFailed(str(e)) from e
        logging.debug('%s Lancement de la lecture sur %s en %.1fs', logTag, cast.name, time.monotonic() - startedAt)

    @staticmethod
    def waitMediaActive(cast, requestedAt, clock=time.monotonic):
        """ Attend une session média active sur cast, au plus mediaActivationTimeout secondes : réveil immédiat dès la session
        active, comme block_until_active. S'arrête aussi sur un échec de chargement (LOAD_FAILED) postérieur à requestedAt, relevé
        toutes les 0,1 s : il ne crée aucune session, et la suite (suivi de la lecture, vérification du démarrage) le signale """
        event = cast.media_controller.session_active_event
        uuidStr = str(cast.uuid)
        deadline = clock() + myConfig.mediaActivationTimeout
        while not event.wait(max(0.0, min(0.1, deadline - clock()))):
            loadFailure = myConfig.loadFailures.get(uuidStr)
            if (loadFailure is not None and loadFailure[0] >= requestedAt) or clock() >= deadline:
                return

    @staticmethod
    def confirmPlaybackStart(cast, mediaId, requestedAt, sessionBefore, contentBefore, logTag, source, name, clock=time.monotonic, sleep=time.sleep):
        """ Démarrage d'une lecture longue (Media, radios, YouTube), dont la fin n'est pas suivie : arrêt au premier état qui tranche,
        au plus mediaStartCheckTimeout secondes. Retourne 'started' (lecture en cours, ou déjà terminée ou arrêtée), 'unconfirmed'
        (aucun état décisif dans le délai) ou 'orphaned' (notification abandonnée par la file). Échec (chargement refusé, erreur de
        lecture) : signalé dans le log et au centre de messages (reportPlaybackError), puis CastLaunchFailed.
        Notre lecture : celle qui affiche mediaId, dans une nouvelle session ou à la place d'un autre média, ou en cours de lecture
        (l'enceinte garde l'état final de la lecture précédente du même média). requestedAt : time.monotonic() relevé avant le
        lancement, pour ne retenir que les échecs de chargement postérieurs """
        uuidStr = str(cast.uuid)
        deadline = clock() + myConfig.mediaStartCheckTimeout
        while True:
            if waitqueue.isOrphaned():
                return 'orphaned'
            status = cast.media_controller.status
            state = status.player_state
            loadFailure = myConfig.loadFailures.get(uuidStr)
            ours = status.content_id == mediaId and (status.media_session_id != sessionBefore or contentBefore != mediaId
                                                     or state in ('BUFFERING', 'PLAYING'))
            failed, errorCode = False, None
            if loadFailure is not None and loadFailure[0] >= requestedAt:
                failed, errorCode = True, loadFailure[1]
            elif ours and state == 'IDLE' and status.idle_reason == 'ERROR':
                failed = True
            elif ours and (state in ('BUFFERING', 'PLAYING', 'PAUSED')
                           or (state == 'IDLE' and status.idle_reason in ('FINISHED', 'CANCELLED', 'INTERRUPTED'))):
                return 'started'
            if failed:
                Functions.reportPlaybackError(logTag, uuidStr, getattr(cast, 'name', uuidStr), errorCode, mediaId, status, source=source, name=name)
                raise CastLaunchFailed('lecture en échec')
            if clock() >= deadline:
                return 'unconfirmed'
            sleep(0.1)

    @staticmethod
    def mediaStarted(cast, mediaId):
        """ True si l'enceinte charge ou lit le média mediaId """
        status = cast.media_controller.status
        return bool(mediaId) and status.content_id == mediaId and status.player_state in ('BUFFERING', 'PLAYING', 'PAUSED')

    @staticmethod
    def mediaMimeType(url, cast, logTag):
        """ Type d'un média de la commande Media : extension connue, sinon type annoncé par le serveur (audio, vidéo, HLS, DASH),
        sinon type selon l'appareil (audio pour une enceinte ou un groupe, vidéo pour un écran), avec un avertissement """
        extension = os.path.splitext(urlparse(url).path)[1].lstrip('.').lower()
        if extension in myConfig.mediaMimeTypes:
            return myConfig.mediaMimeTypes[extension]
        served = Functions.servedMimeType(url)
        if served is not None:
            logging.debug('%s Type annoncé par le serveur :: %s', logTag, served)
            return served
        fallback = 'audio/mpeg' if getattr(cast.cast_info, 'cast_type', None) in ('audio', 'group') else 'video/mp4'
        logging.warning('%s Type du média non déterminé (%s) : %s utilisé, précisez l\'option type', logTag, url, fallback)
        return fallback

    @staticmethod
    def mediaFileName(url):
        """ Nom (décodé, avec extension) du fichier de média de la commande Media, trouvé dans le chemin de l'URL, sinon dans ses
        paramètres (proxy, script) ; seul un nom à l'extension de média connue est retenu, sinon None.
        L'URL n'est jamais affichée : elle peut contenir un jeton ou des identifiants """
        parsed = urlparse(url)
        candidates = [unquote(parsed.path)] + [value for values in parse_qs(parsed.query).values() for value in values]
        for candidate in candidates:
            fileName = os.path.basename(candidate).strip()
            name, extension = os.path.splitext(fileName)
            if extension.lstrip('.').lower() in myConfig.mediaMimeTypes and name.strip():
                return fileName
        return None

    @staticmethod
    def servedMimeType(url):
        """ Type annoncé par le serveur du média (Content-Type) s'il désigne un média ; None sinon (serveur injoignable, réponse en
        erreur, type non média). GET fermé dès les en-têtes reçus si le serveur refuse HEAD """
        headers = {'User-Agent': 'TTSCast-Jeedom/1.0'}
        try:
            response = requests.head(url, headers=headers, allow_redirects=True, timeout=myConfig.mediaProbeTimeout)
            if response.status_code in (405, 501):
                with requests.get(url, headers=headers, stream=True, timeout=myConfig.mediaProbeTimeout) as response:
                    pass
        except requests.RequestException as e:
            logging.debug('[DAEMON][controllerActions] Media :: Serveur du média injoignable (%s) :: %s', url, e)
            return None
        if not response.ok:
            return None
        mimeType = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
        if mimeType.startswith(('audio/', 'video/')) or mimeType in ('application/x-mpegurl', 'application/vnd.apple.mpegurl', 'application/dash+xml'):
            return mimeType
        return None

    @staticmethod
    def forceCut(googleUUID):
        """ Notification « force » : coupe la diffusion en cours sur l'enceinte, au tour de la notification (waitQueueHold). En cas
        d'échec, la notification est diffusée quand même : la file reste gelée jusqu'à sa sortie """
        try:
            Functions.forceQuitApp(myConfig.NETCAST_DEVICES.get(UUID(googleUUID)))
        except Exception as e:
            logging.warning('[DAEMON][WaitQueue] Force :: diffusion en cours non coupée sur %s :: %s', googleUUID, e)

    @staticmethod
    def forceQuitApp(chromecast=None):
        if chromecast is not None and (chromecast.status.app_id not in [None, 'E8C28D3C']):
            logging.debug('[DAEMON][forceQuitApp] QuitApp')
            chromecast.quit_app()
            t = 5
            while (chromecast.status.app_id not in [None, 'E8C28D3C']) and t > 0:
                time.sleep(0.1)
                t = t - 0.1
            time.sleep(0.5)
            return True
        else:
            return False

    @staticmethod
    def controllerStartApp(cast, _googleUUID, _value, _options):
        logging.debug(f'[DAEMON][controllerActions] Lancement de l\'application :: {_value}')
        
        _volume = None
        _appDing = True
        
        try:
            if (_options is not None):
                options_json = json.loads("{" + _options + "}")
                _volume = options_json.get('volume', None)
                _appDing = Functions.parseBoolOption(options_json.get('ding', True))
                logging.debug(f'[DAEMON][controllerActions] StartApp :: Options :: {str(options_json)}')
        except ValueError as e:
            logging.warning(f'[DAEMON][controllerActions] StartApp :: Options mal formatées (Json KO) :: {e}')
        
        _appDing = False if myConfig.appDisableDing else _appDing
        
        volumeBeforePlay = None
        groupSnapshot = None
        isGroup = False

        try:
            # Si DashCast alors sortir de l'appli avant sinon cela plante    
            Functions.checkIfDashCast(cast)
            
            volumeBeforePlay = cast.status.volume_level

            groupSnapshot = Functions.getGroupSnapshot(cast)
            isGroup = bool(groupSnapshot)
            
            if not _appDing:
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                else:
                    cast.set_volume(volume=0)
            elif (_volume is not None):
                logging.debug(f'[DAEMON][controllerActions] StartApp :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                else:
                    cast.set_volume(volume=_volume / 100)

            if Functions.orphanedBeforeLaunch('[DAEMON][controllerActions] StartApp ::'):
                return False
            cast.start_app(_value)
            
            if (not _appDing and _volume is not None):
                logging.debug(f'[DAEMON][controllerActions] StartApp :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                else:
                    cast.set_volume(volume=_volume / 100)
            elif (not _appDing):
                if isGroup:
                    Functions.restoreGroupMembersVolume(groupSnapshot)
                else:
                    cast.set_volume(volume=volumeBeforePlay)
            
            cast.media_controller.block_until_active(timeout=myConfig.mediaActivationTimeout)
            
            logging.debug(f'[DAEMON][controllerActions] StartApp :: Application lancée :: {str(_value)}')
            
            Functions.trackPluginSession(_googleUUID, 'start_app', cast)
            
            return True
            
        except Exception as e:
            logging.error(f'[DAEMON][controllerStartApp] Exception ({_googleUUID}) :: {e}')
            if volumeBeforePlay is not None:
                if isGroup and groupSnapshot:
                    Functions.restoreGroupMembersVolume(groupSnapshot)
                else:
                    if cast is not None:
                        cast.set_volume(volume=volumeBeforePlay)
            
            return False

    @staticmethod
    def controllerYoutube(cast, _googleUUID, _value, _options):
        logging.debug(f'[DAEMON][controllerActions] YouTube Id @ UUID :: {_value} @ {_googleUUID}')
        
        _playlist = None
        _enqueue = False
        _volume = None
        _appDing = True
        
        try:
            if (_options is not None):
                options_json = json.loads("{" + _options + "}")
                _playlist = options_json.get('playlist', None)
                _enqueue = Functions.parseBoolOption(options_json.get('enqueue', False))
                _volume = options_json.get('volume', None)
                _appDing = Functions.parseBoolOption(options_json.get('ding', True))
                logging.debug(f'[DAEMON][controllerActions] YouTube :: Options :: {str(options_json)}')
        except ValueError as e:
            logging.warning(f'[DAEMON][controllerActions] YouTube :: Options mal formatées (Json KO) :: {e}')
        
        _appDing = False if myConfig.appDisableDing else _appDing
        
        volumeBeforePlay = None
        groupSnapshot = None
        isGroup = False

        try:
            Functions.checkIfDashCast(cast)
            
            volumeBeforePlay = cast.status.volume_level
            
            groupSnapshot = Functions.getGroupSnapshot(cast)
            isGroup = bool(groupSnapshot)
            
            if not _appDing:
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                else:
                    cast.set_volume(volume=0)
            elif (_volume is not None):
                logging.debug(f'[DAEMON][controllerActions] YouTube :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                else:
                    cast.set_volume(volume=_volume / 100)

            app_name = "youtube"
            app_data = {
                "media_id": _value,
                "playlist_id": _playlist,
                "enqueue": _enqueue
            }
            if Functions.orphanedBeforeLaunch('[DAEMON][controllerActions] YouTube ::'):
                return False
            sessionBefore = cast.media_controller.status.media_session_id
            contentBefore = cast.media_controller.status.content_id
            playRequestedAt = time.monotonic()
            Functions.castQuickPlay(cast, app_name, app_data, '[DAEMON][controllerActions] YouTube ::')
            
            if (not _appDing and _volume is not None):
                logging.debug(f'[DAEMON][controllerActions] YouTube :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                if isGroup:
                    Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                else:
                    cast.set_volume(volume=_volume / 100)
            elif (not _appDing):
                if isGroup:
                    Functions.restoreGroupMembersVolume(groupSnapshot)
                else:
                    cast.set_volume(volume=volumeBeforePlay)
            
            Functions.waitMediaActive(cast, playRequestedAt)

            # Vidéo ajoutée à la suite d'une lecture en cours (enqueue) : aucun démarrage à attendre
            started = 'started' if _enqueue else Functions.confirmPlaybackStart(
                cast, _value, playRequestedAt, sessionBefore, contentBefore, '[DAEMON][controllerActions] YouTube ::', 'youtube', _value)
            if started == 'started':
                logging.info(f'[DAEMON][controllerActions] YouTube :: Diffusion lancée :: {cast.name} | ID: {_value}')
            elif started == 'unconfirmed':
                logging.info(f'[DAEMON][controllerActions] YouTube :: Lecture demandée, démarrage non confirmé en {myConfig.mediaStartCheckTimeout}s :: {cast.name} | ID: {_value}')
            
            Functions.trackPluginSession(_googleUUID, 'youtube', cast)
            
            return True
        except Exception as e:
            if not isinstance(e, CastLaunchFailed):
                logging.error(f'[DAEMON][controllerYoutube] Exception ({_googleUUID}) :: {e}')
            if volumeBeforePlay is not None:
                if isGroup and groupSnapshot:
                    Functions.restoreGroupMembersVolume(groupSnapshot)
                else:
                    if cast is not None:
                        cast.set_volume(volume=volumeBeforePlay)
            
            return False

    @staticmethod
    def controllerDashCast(cast, _googleUUID, _value, _options):
        logging.debug(f'[DAEMON][controllerActions] DashCast URL / Options @ UUID :: {_value} / {_options} @ {_googleUUID}')
        
        player = dashcast.DashCastController()
        cast.register_handler(player)
        
        _forceDisplay = False  # affichage forcé (hors iframe) ; l'option « force » est celle de la file (priorité)
        _reload_seconds = None
        options_json = {}

        try:
            if (_options is not None):
                options_json = json.loads("{" + _options + "}")
                _forceDisplay = Functions.parseBoolOption(options_json.get('force_display', False))
                _reload_seconds = options_json.get('reload_seconds', None)
        except ValueError as e:
            logging.warning(f'[DAEMON][controllerActions] DashCast :: Options mal formatées (Json KO) :: {e}')
        
        try:
            try:
                if Functions.parseBoolOption(options_json.get('quit_app', False)):
                    logging.debug('[DAEMON][controllerActions] DashCast :: QuitOtherApp')
                    cast.quit_app()
                    t = 5
                    while cast.status.app_id is not None and t > 0:
                        time.sleep(0.1)
                        t = t - 0.1
                time.sleep(1)
                
                logging.debug(f'[DAEMON][controllerActions] DashCast :: LoadUrl | Options :: {_value} | {str(options_json)}')
                if Functions.orphanedBeforeLaunch('[DAEMON][controllerActions] DashCast ::'):
                    cast.unregister_handler(player)
                    return False
                player.load_url(url=_value, force=_forceDisplay, reload_seconds=_reload_seconds)  # type: ignore
                time.sleep(2)
                
                Functions.trackPluginSession(_googleUUID, 'dashcast', cast)
                
                cast.unregister_handler(player)
                time.sleep(1)
                
                return True
            except Exception as _inner_e:
                logging.error(f'[DAEMON][controllerDashCast] Exception inner ({_googleUUID}) :: {_inner_e}')
                return False
            
        except Exception as e:
            logging.error(f'[DAEMON][controllerDashCast] Exception ({_googleUUID}) :: {e}')
            player = None
            # TODO : Si une exception survient, est-ce que DashCast peut rester dans un état "bloqué" ? Faut-il tenter un quit_app de secours ici ?
            
            return False
            
    @staticmethod
    def controllerRadios(cast, _googleUUID, _value, _options, _controller):
        radioType = 'CustomRadios' if _controller == 'customradios' else 'Radios'
        logging.debug(f'[DAEMON][controllerActions] {radioType} Streaming ID @ UUID :: {_value} @ {_googleUUID}')
        
        if _value == '':
            cast.quit_app()
            time.sleep(1)
            return True
        else:
            if (_controller == 'customradios'):
                _RadiosFilePath = myConfig.customRadiosFilePath
            else:
                _RadiosFilePath = myConfig.radiosFilePath
            
            if not os.path.isfile(_RadiosFilePath):
                logging.error(f'[DAEMON][controllerActions] {radioType} JSON GetFile ERROR :: {_value} @ {_googleUUID}')
                return False
            else:
                _volume = None
                _appDing = True
                try:
                    if (_options is not None):
                        options_json = json.loads("{" + _options + "}")
                        _volume = options_json.get('volume', None)
                        _appDing = Functions.parseBoolOption(options_json.get('ding', True))
                        logging.debug(f'[DAEMON][controllerActions] {radioType} :: Options :: {str(options_json)}')
                except ValueError as e:
                    logging.warning(f'[DAEMON][controllerActions] {radioType} :: Options mal formatées (Json KO) :: {e}')

                _appDing = False if myConfig.appDisableDing else _appDing
                
                volumeBeforePlay = None
                groupSnapshot = None
                isGroup = False

                try:
                    # Si DashCast alors sortir de l'appli avant sinon cela plante
                    Functions.checkIfDashCast(cast)
                    
                    volumeBeforePlay = cast.status.volume_level
                    
                    groupSnapshot = Functions.getGroupSnapshot(cast)
                    isGroup = bool(groupSnapshot)

                    if not _appDing:
                        if isGroup:
                            Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                        else:
                            cast.set_volume(volume=0)
                    elif (_volume is not None):
                        logging.debug(f'[DAEMON][controllerActions] {radioType} :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                        if isGroup:
                            Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                        else:
                            cast.set_volume(volume=_volume / 100)
                    
                    f = open(_RadiosFilePath, "r")
                    radiosArray = json.loads(f.read())
                    f.close()
                    
                    if _value in radiosArray:
                        radio = radiosArray[_value]
                        if "NoLogo" in radio['image']:
                            radioThumb = f'{myConfig.ttsWebSrvImages}tts.png'
                        else:
                            radioThumb = radio['image']
                        radioUrl = radio['location']
                        radioTitle = radio['title']
                        radioArtist = "TTSCast Radio"
                        radioAlbumName = "Jeedom"
                        
                        app_name = "default_media_receiver"
                        app_data = {
                            "media_id": radioUrl,
                            "media_type": "audio/mpeg",
                            "title": radioTitle,
                            "thumb": radioThumb,
                            "metadata": {
                                "metadataType": 3,
                                "title": radioTitle,
                                "artist": radioArtist,
                                "albumName": radioAlbumName,
                                "images": [{"url": radioThumb}]
                            },
                            "stream_type": "LIVE"
                        }
                        if Functions.orphanedBeforeLaunch(f'[DAEMON][controllerActions] {radioType} ::'):
                            return False
                        sessionBefore = cast.media_controller.status.media_session_id
                        contentBefore = cast.media_controller.status.content_id
                        playRequestedAt = time.monotonic()
                        Functions.castQuickPlay(cast, app_name, app_data, f'[DAEMON][controllerActions] {radioType} ::')
                        
                        if (not _appDing and _volume is not None):
                            logging.debug(f'[DAEMON][controllerActions] {radioType} :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                            if isGroup:
                                Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                            else:
                                cast.set_volume(volume=_volume / 100)
                        elif (not _appDing):
                            if isGroup:
                                Functions.restoreGroupMembersVolume(groupSnapshot)
                            else:
                                cast.set_volume(volume=volumeBeforePlay)
                        
                        Functions.waitMediaActive(cast, playRequestedAt)

                        started = Functions.confirmPlaybackStart(cast, radioUrl, playRequestedAt, sessionBefore, contentBefore,
                                                                 f'[DAEMON][controllerActions] {radioType} ::', _controller, radioTitle)
                        if started == 'started':
                            logging.info(f'[DAEMON][controllerActions] Diffusion {radioType} lancée :: {cast.name} | {radioTitle}')
                        elif started == 'unconfirmed':
                            logging.info(f'[DAEMON][controllerActions] Lecture {radioType} demandée, démarrage non confirmé en {myConfig.mediaStartCheckTimeout}s :: {cast.name} | {radioTitle}')

                        Functions.trackPluginSession(_googleUUID, _controller, cast)
                    
                    return True
                except Exception as e:
                    if not isinstance(e, CastLaunchFailed):
                        logging.error(f'[DAEMON][controllerRadios] Exception ({_googleUUID}) :: {e}')
                    if volumeBeforePlay is not None:
                        if isGroup and groupSnapshot:
                            Functions.restoreGroupMembersVolume(groupSnapshot)
                        else:
                            cast.set_volume(volume=volumeBeforePlay)
                    
                    return False

    @staticmethod
    def controllerSounds(cast, _googleUUID, _value, _options, _controller):
        soundType = 'CustomSounds' if _controller == 'customsounds' else 'Sounds'
        logging.debug(f'[DAEMON][controllerActions] {soundType} Streaming ID @ UUID :: {_value} @ {_googleUUID}')
        
        if _value == '':
            cast.quit_app()
            time.sleep(1)
            return True
        else:
            _volume = None
            _appDing = True
            
            try:
                if (_options is not None):
                    options_json = json.loads("{" + _options + "}")
                    _volume = options_json.get('volume', None)
                    _appDing = Functions.parseBoolOption(options_json.get('ding', True))
                    logging.debug(f'[DAEMON][controllerActions] {soundType} :: Options :: {str(options_json)}')
            except ValueError as e:
                logging.warning(f'[DAEMON][controllerActions] {soundType} :: Options mal formatées (Json KO) :: {e}')

            _appDing = False if myConfig.appDisableDing else _appDing
            
            volumeBeforePlay = None
            groupSnapshot = None
            isGroup = False

            try:
                # Si DashCast alors sortir de l'appli avant sinon cela plante
                Functions.checkIfDashCast(cast)
                
                volumeBeforePlay = cast.status.volume_level

                groupSnapshot = Functions.getGroupSnapshot(cast)
                isGroup = bool(groupSnapshot)

                if not _appDing:
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                    else:
                        cast.set_volume(volume=0)
                elif (_volume is not None):
                    logging.debug(f'[DAEMON][controllerActions] {soundType} :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                    else:
                        cast.set_volume(volume=_volume / 100)
                
                if (_controller == 'customsounds'):
                    soundURL = f'{myConfig.ttsWebSrvMediaProxy}?type=customsounds&file={quote(_value, safe="")}'
                else:
                    soundURL = f'{myConfig.ttsWebSrvMediaProxy}?type=sounds&file={quote(_value, safe="")}'
                logging.debug(f'[DAEMON][controllerActions] {soundType} :: FilePath :: {soundURL}')

                soundThumb = f'{myConfig.ttsWebSrvImages}tts.png'
                soundAlbumName = "Jeedom"
                soundTitle = f"TTSCast {soundType}"
                soundArtist = _value

                _ext = os.path.splitext(_value)[1].lstrip('.').lower()
                soundMimeType = myConfig.mediaMimeTypes.get(_ext, 'audio/mpeg')

                app_name = "default_media_receiver"
                # app_name = "bubbleupnp"
                app_data = {
                    "media_id": soundURL,
                    "media_type": soundMimeType,
                    "stream_type": "BUFFERED",
                    "title": soundTitle,
                    "thumb": soundThumb,
                    "metadata": {
                        "metadataType": 3,
                        "title": soundTitle,
                        "artist": soundArtist,
                        "albumName": soundAlbumName,
                        "images": [{"url": soundThumb}]
                    }
                }
                if Functions.orphanedBeforeLaunch(f'[DAEMON][controllerActions] {soundType} ::'):
                    return False
                sessionBefore = cast.media_controller.status.media_session_id
                contentBefore = cast.media_controller.status.content_id
                playRequestedAt = time.monotonic()
                Functions.castQuickPlay(cast, app_name, app_data, f'[DAEMON][controllerActions] {soundType} ::')

                if (not _appDing and _volume is not None):
                    logging.debug(f'[DAEMON][controllerActions] {soundType} :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                    else:
                        cast.set_volume(volume=_volume / 100)
                elif (not _appDing):
                    if isGroup:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)
                
                Functions.waitMediaActive(cast, playRequestedAt)
                
                logging.info(f'[DAEMON][controllerActions] Diffusion {soundType} lancée :: {cast.name} | {_value}')
                
                Functions.trackPluginSession(_googleUUID, _controller, cast)

                endReason = Functions.waitPlaybackEnd(cast, sessionBefore, playRequestedAt, f'[DAEMON][controllerActions] {soundType} ::', mediaUrl=soundURL, contentBefore=contentBefore)
                if endReason == 'orphaned':  # la suivante occupe déjà l'enceinte : ni volume ni arrêt
                    return False
                waitqueue.phase('fin', myConfig.queueLaunchTimeout)

                # Notification abandonnée pendant la fin : la suivante occupe l'enceinte, ni volume ni arrêt
                if _volume is not None and not waitqueue.isOrphaned():  # restaurer AVANT quit_app
                    if isGroup:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)

                if endReason != 'replaced' and not waitqueue.isOrphaned():  # un média lancé par ailleurs n'est pas arrêté
                    cast.quit_app()

                return endReason in ('finished', 'interrupted', 'replaced')

            except Exception as e:
                if not isinstance(e, CastLaunchFailed):
                    logging.error(f'[DAEMON][controllerSounds] Exception ({_googleUUID}) :: {e}')
                if volumeBeforePlay is not None and not waitqueue.isOrphaned():
                    if isGroup and groupSnapshot:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)
                return False

    @staticmethod
    def controllerMedia(cast, _googleUUID, _value, _options):
        logging.debug(f'[DAEMON][controllerActions] Media Streaming ID @ UUID :: {_value} @ {_googleUUID}')
        
        if not Functions.isURL(_value):
            logging.error(f'[DAEMON][controllerActions] Media ERROR (not URL) :: {_value} @ {_googleUUID}')
            return False
        else:
            _volume = None
            _appDing = True
            _mediaType = None
            _app = None
            try:
                if (_options is not None):
                    options_json = json.loads("{" + _options + "}")
                    _volume = options_json.get('volume', None)
                    _appDing = Functions.parseBoolOption(options_json.get('ding', True))
                    _mediaType = options_json.get('type', None)
                    _app = options_json.get('app', None)

                    logging.debug(f'[DAEMON][controllerActions] Media :: Options :: {str(options_json)}')
            except ValueError as e:
                logging.warning(f'[DAEMON][controllerActions] Media :: Options mal formatées (Json KO) :: {e}')

            _appDing = False if myConfig.appDisableDing else _appDing

            # Récepteur Google Cast, ou BubbleUPnP avec l'option "app": "bubbleupnp"
            app_name = "default_media_receiver"
            if _app is not None:
                if str(_app).strip().lower() == 'bubbleupnp':
                    app_name = "bubbleupnp"
                else:
                    logging.warning(f'[DAEMON][controllerActions] Media :: Option app inconnue ({_app}) : récepteur Google Cast utilisé')

            volumeBeforePlay = None
            groupSnapshot = None
            isGroup = False

            try:
                if _mediaType not in (None, ''):
                    mediaType = str(_mediaType).strip()
                else:
                    mediaType = Functions.mediaMimeType(_value, cast, '[DAEMON][controllerActions] Media ::')
                if mediaType.startswith('audio/'):
                    metadataType = 3  # METADATA_TYPE_MUSICTRACK
                elif mediaType.startswith('video/'):
                    metadataType = 1  # METADATA_TYPE_MOVIE
                else:
                    metadataType = 0  # METADATA_TYPE_GENERIC
                mediaStreamType = "BUFFERED"
                logging.debug(f'[DAEMON][controllerActions] Media :: Récepteur / type :: {app_name} / {mediaType}')

                # Si DashCast alors sortir de l'appli avant sinon cela plante
                Functions.checkIfDashCast(cast)
                
                volumeBeforePlay = cast.status.volume_level
                groupSnapshot = Functions.getGroupSnapshot(cast)
                isGroup = bool(groupSnapshot)

                if not _appDing:
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), 0.0)
                    else:
                        cast.set_volume(volume=0)
                elif (_volume is not None):
                    logging.debug(f'[DAEMON][controllerActions] Media :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                    else:
                        cast.set_volume(volume=_volume / 100)
                
                media = _value
                mediaImage = f'{myConfig.ttsWebSrvImages}tts.png'

                # Affichage aligné sur les sons : titre « TTSCast Media », nom du fichier en artiste (et en sous-titre, affiché pour
                # une vidéo) ; sans nom de fichier de média dans l'URL, ni artiste ni sous-titre
                metadata = {
                    "metadataType": metadataType,
                    "title": "TTSCast Media",
                    "albumName": "Jeedom",
                    "images": [{"url": mediaImage}]
                }
                mediaFileName = Functions.mediaFileName(_value)
                if mediaFileName is not None:
                    metadata["subtitle"] = mediaFileName
                    metadata["artist"] = mediaFileName

                app_data = {
                    "media_id": media,
                    "media_type": mediaType,
                    "stream_type": mediaStreamType,
                    "metadata": metadata
                }

                if Functions.orphanedBeforeLaunch('[DAEMON][controllerActions] Media ::'):
                    return False
                sessionBefore = cast.media_controller.status.media_session_id
                contentBefore = cast.media_controller.status.content_id
                playRequestedAt = time.monotonic()
                Functions.castQuickPlay(cast, app_name, app_data, '[DAEMON][controllerActions] Media ::')
                    
                if (not _appDing and _volume is not None):
                    logging.debug(f'[DAEMON][controllerActions] Media :: Volume [avant / pendant] lecture :: [{str(volumeBeforePlay)} / {str(_volume)}]')
                    if isGroup:
                        Functions.setGroupMembersVolume(list(groupSnapshot.keys()), _volume / 100)
                    else:
                        cast.set_volume(volume=_volume / 100)
                elif (not _appDing):
                    if isGroup:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)
                
                Functions.waitMediaActive(cast, playRequestedAt)

                started = Functions.confirmPlaybackStart(cast, media, playRequestedAt, sessionBefore, contentBefore,
                                                         '[DAEMON][controllerActions] Media ::', 'media', mediaFileName)
                if started == 'started':
                    logging.info(f'[DAEMON][controllerActions] Diffusion Media lancée :: {cast.name} | {_value}')
                elif started == 'unconfirmed':
                    logging.info(f'[DAEMON][controllerActions] Lecture Media demandée, démarrage non confirmé en {myConfig.mediaStartCheckTimeout}s :: {cast.name} | {_value}')

                Functions.trackPluginSession(_googleUUID, 'media', cast)
                
                return True
                
            except Exception as e:
                if not isinstance(e, CastLaunchFailed):
                    logging.error(f'[DAEMON][controllerMedia] Exception ({_googleUUID}) :: {e}')
                if volumeBeforePlay is not None:
                    if isGroup and groupSnapshot:
                        Functions.restoreGroupMembersVolume(groupSnapshot)
                    else:
                        cast.set_volume(volume=volumeBeforePlay)
                
                return False

    @staticmethod
    def controllerActions(_googleUUID='UNKNOWN', _controller='', _value='', _options='', _queueRegistered=False, _ticket=None):
        if _googleUUID != 'UNKNOWN':
            cast = None
            try:
                _uuid = UUID(_googleUUID)
                if (_uuid in myConfig.NETCAST_DEVICES):
                    cast = myConfig.NETCAST_DEVICES[_uuid]    
                    logging.debug('[DAEMON][controllerActions] Chromecast trouvé, lancement des actions')
                else:
                    logging.debug(f'[DAEMON][controllerActions] Aucun Chromecast avec cet UUID :: {_googleUUID}')
                    return False

                # ══════════════════════════════════════════════════════════════════════
                # ATTENTE DU TOUR (bloque jusqu'à ce que ce soit notre tour, voir waitqueue.py)
                # ══════════════════════════════════════════════════════════════════════
                if _queueRegistered:
                    if not Functions.waitQueueHold(_ticket, _googleUUID):
                        return False
                    waitqueue.phase('lancement', myConfig.queueLaunchTimeout)

                if (_controller == 'start_app'):
                    return Functions.controllerStartApp(cast, _googleUUID, _value, _options)

                elif (_controller == 'youtube'):
                    return Functions.controllerYoutube(cast, _googleUUID, _value, _options)

                elif (_controller == 'dashcast'):
                    return Functions.controllerDashCast(cast, _googleUUID, _value, _options)
                
                elif (_controller in ['radios', 'customradios']):
                    return Functions.controllerRadios(cast, _googleUUID, _value, _options, _controller)
                    
                elif (_controller in ['sounds', 'customsounds']):
                    return Functions.controllerSounds(cast, _googleUUID, _value, _options, _controller)
                
                elif (_controller in ['media']):
                    return Functions.controllerMedia(cast, _googleUUID, _value, _options)
                
                return True
                
            except Exception as e:
                logging.error(f'[DAEMON][controllerActions] Exception on controllerActions ({_googleUUID}) :: {e}')
                logging.debug(traceback.format_exc())
                return False
            finally:
                # Libération garantie du ticket de queue (succès, erreur ou return False anticipé)
                if _queueRegistered:
                    Functions.waitQueueExit(_ticket)

    @staticmethod
    def mediaActions(_googleUUID='UNKNOWN', _value='0', _mode=''):
        if _googleUUID != 'UNKNOWN':
            cast = None
            try:
                _uuid = UUID(_googleUUID)
                if (_uuid in myConfig.NETCAST_DEVICES):
                    cast = myConfig.NETCAST_DEVICES[_uuid]
                    logging.debug('[DAEMON][mediaActions] Chromecast trouvé, lancement des actions')
                else:
                    logging.debug(f'[DAEMON][mediaActions] Aucun Chromecast avec cet UUID :: {_googleUUID}')
                    return False
                
                if (_mode in ('volumeset', 'volumeup', 'volumedown')):
                    castVolumeLevel = None
                    if (_mode == 'volumeset'):
                        castVolumeLevel = round(cast.set_volume(volume=float(_value) / 100) * 100)
                    elif (_mode == 'volumeup'):
                        castVolumeLevel = round(cast.volume_up(delta=0.05) * 100)
                    elif (_mode == 'volumedown'): 
                        castVolumeLevel = round(cast.volume_down(delta=0.05) * 100)
                    logging.debug(f'[DAEMON][mediaActions] Chromecast Volume @ UUID :: {str(castVolumeLevel)} @ {_googleUUID}')
                elif (_mode == 'media_pause'):
                    cast.media_controller.pause()
                    logging.debug(f'[DAEMON][mediaActions] PAUSE :: {_googleUUID}')
                elif (_mode == 'media_play'):
                    cast.media_controller.play()
                    logging.debug(f'[DAEMON][mediaActions] PLAY :: {_googleUUID}')
                elif (_mode == 'media_stop'): 
                    cast.media_controller.stop()
                    logging.debug(f'[DAEMON][mediaActions] STOP :: {_googleUUID}')
                elif (_mode == 'media_quit'): 
                    cast.quit_app()
                    logging.debug(f'[DAEMON][mediaActions] QUIT :: {_googleUUID}')
                elif (_mode == 'media_next'): 
                    cast.media_controller.queue_next()
                    logging.debug(f'[DAEMON][mediaActions] NEXT :: {_googleUUID}')
                elif (_mode == 'media_previous'): 
                    cast.media_controller.queue_prev()
                    logging.debug(f'[DAEMON][mediaActions] PREVIOUS :: {_googleUUID}')
                elif (_mode == 'media_rewind'): 
                    cast.media_controller.rewind()
                    logging.debug(f'[DAEMON][mediaActions] REWIND :: {_googleUUID}')
                elif (_mode == 'mute_on'): 
                    cast.set_volume_muted(True)
                    logging.debug(f'[DAEMON][mediaActions] MUTE ON :: {_googleUUID}')
                elif (_mode == 'mute_off'): 
                    cast.set_volume_muted(False)
                    logging.debug(f'[DAEMON][mediaActions] MUTE OFF :: {_googleUUID}')
                    
                # Libération de la mémoire
                cast = None
                return True
            except Exception as e:
                logging.error(f'[DAEMON][mediaActions] Exception on mediaActions ({_googleUUID}) :: {e}')
                logging.debug(traceback.format_exc())
                
                # Libération de la mémoire
                cast = None
                return False

    @staticmethod
    def scanChromeCast(_mode='UNKNOWN'):
        try:
            logging.debug('[DAEMON][SCANNER] Start Scanner :: %s', _mode)
            myConfig.ScanPending = True
            
            if (_mode == "ScanMode"):
                currentTime = int(time.time())
                currentTimeStr = datetime.datetime.fromtimestamp(currentTime).strftime("%d/%m/%Y - %H:%M:%S")
            
                # Thread pour le discovery (pychromecast)
                """ 
                browser = pychromecast.discovery.CastBrowser(myCast.MyCastListener(), myConfig.NETCAST_ZCONF, myConfig.KNOWN_HOSTS)
                browser.start_discovery()
                logging.info('[DAEMON][MAINLOOP][NETCAST] Listening for Chromecast events...') """
                
                # Le Scan (mDNS) n'exporte que les appareils vus en mDNS : les appareils connus uniquement par leur adresse IP
                # (équipements interrogés par IP, hôtes de groupes ajoutés par PyChromecast) relèvent du Scan (IP)
                scanned = [d for d in list(myConfig.NETCAST_DEVICES.values()) if 'mDNS' in (myCast.discoveryOf(d) or '')]
                exported = [myCast.scanDataOf(d, currentTimeStr) for d in scanned]
                logging.debug(
                    '[DAEMON][SCANNER] Devices vus en mDNS (%d sur %d connus) :: %s',
                    len(scanned), len(myConfig.NETCAST_DEVICES),
                    '; '.join(
                        '%s (%s) @ %s:%s uuid:%s' % (d['friendly_name'], d['model_name'], d['host'], d['port'], d['uuid'])
                        for d in exported
                    ) or '(aucun)'
                )
                for data in exported:
                    # Envoi vers Jeedom
                    Comm.sendToJeedom.add_changes('devices::' + data['uuid'], data)  # type: ignore
            elif (_mode == "ScheduleMode"):
                # ScheduleMode
                currentTime = int(time.time())
                currentTimeStr = datetime.datetime.fromtimestamp(currentTime).strftime("%d/%m/%Y - %H:%M:%S")
                
                # Équipements actifs, par UUID : le nom de l'appareil (Google Home) peut différer de celui de la fiche Jeedom
                _gcast_uuids = list(myConfig.GCAST_UUID)

                chromecasts = [myConfig.NETCAST_DEVICES[u] for u in _gcast_uuids if u in myConfig.NETCAST_DEVICES]

                # Un seul log consolidé pour tout le cycle (au lieu d'une ligne par cast) — même détail, moins de bruit
                # " | " comme séparateur de champs : reste sur une seule ligne, lisible dans un fichier de log brut
                logging.debug(
                    '[DAEMON][SCANNER][SCHEDULE] Cycle de scan :: GCAST UUID (%d) | NetCast vs JeeCast = %s vs %s | Chromecasts scannés = %s',
                    len(_gcast_uuids),
                    len(myConfig.NETCAST_DEVICES), len(chromecasts),
                    ', '.join(cast.name for cast in chromecasts) or '(aucun)'
                )
                
                for cast in chromecasts: 
                    try:
                        if (cast.status is not None and cast.media_controller.status is not None):
                            castVolumeLevel = int(cast.status.volume_level * 100)
                            castAppDisplayName = cast.status.display_name if cast.status.display_name is not None else "N/A"
                            
                            castIsStandBy = '1' if cast.status.is_stand_by else '0'
                            castIsMuted = cast.status.volume_muted
                            castAppId = cast.status.app_id if cast.status.app_id is not None else "N/A"
                            castSessionId = cast.status.session_id if cast.status.session_id is not None else "N/A"
                            castStatusText = cast.status.status_text if cast.status.status_text is not None else "N/A"
                            if cast.socket_client.is_connected:
                                castIsOnline = '1'
                            else:
                                castIsOnline = '0'
                            
                            mediaLastUpdated = None
                            if (cast.media_controller.status.last_updated is not None):
                                last_updated = cast.media_controller.status.last_updated.replace(tzinfo=datetime.timezone.utc)
                                last_updated_local = last_updated.astimezone(tz=None)
                                mediaLastUpdated = last_updated_local.strftime("%d/%m/%Y - %H:%M:%S")
                            else:
                                mediaLastUpdated = "N/A"
                            
                            mediaIsIdle = '1' if cast.media_controller.status.player_is_idle or cast.media_controller.status.player_state == 'UNKNOWN' else '0'
                            mediaIsBusy = '1' if Functions.isMediaBusy(cast.media_controller.status) else '0'
                            mediaPlayerState = cast.media_controller.status.player_state if cast.media_controller.status.player_state is not None else "N/A"
                            mediaTitle = cast.media_controller.status.title if cast.media_controller.status.title is not None else "N/A"
                            mediaArtist = cast.media_controller.status.artist if cast.media_controller.status.artist is not None else "N/A"
                            mediaAlbumName = cast.media_controller.status.album_name if cast.media_controller.status.album_name is not None else "N/A"
                            mediaDuration = cast.media_controller.status.duration
                            mediaCurrentTime = cast.media_controller.status.current_time
                            
                            if cast.media_controller.status.images:
                                mediaImage = cast.media_controller.status.images[0].url
                            else:
                                mediaImage = ""
                            
                            mediaContentType = cast.media_controller.status.content_type if cast.media_controller.status.content_type is not None else "N/A"
                            mediaStreamType = cast.media_controller.status.stream_type if cast.media_controller.status.stream_type is not None else "N/A"
                            
                            castPlaybackOwner = Functions.computePlaybackOwner(
                                Functions.resolveCanonicalUUID(str(cast.uuid)),
                                cast.media_controller.status.media_session_id,
                                mediaIsBusy == '1',
                                cast.status.app_id
                            )
                            
                            data = {
                                'uuid': str(cast.uuid),
                                'lastschedule': currentTimeStr,
                                'lastschedulets': currentTime,
                                'volume_level': castVolumeLevel,
                                'display_name': castAppDisplayName,
                                'is_stand_by': castIsStandBy,
                                'is_idle': mediaIsIdle,
                                'is_busy': mediaIsBusy,
                                'playback_owner': castPlaybackOwner,
                                'volume_muted': castIsMuted,
                                'app_id': castAppId,
                                'session_id': castSessionId,
                                'status_text': castStatusText,
                                'player_state': mediaPlayerState,
                                'title': mediaTitle,
                                'artist': mediaArtist,
                                'duration': mediaDuration,
                                'current_time': mediaCurrentTime,
                                'image': mediaImage,
                                'album_name': mediaAlbumName,
                                'content_type': mediaContentType,
                                'stream_type': mediaStreamType,
                                'last_updated': mediaLastUpdated,
                                'schedule': 1,
                                'online': castIsOnline
                            }
                            castDiscovery = myCast.discoveryOf(cast)
                            if castDiscovery is not None:
                                data['discovery'] = castDiscovery
                            # Synchronisation de la fiche (adresse, nom, port…), appliquée par PHP seulement en cas de changement
                            data['sync'] = myCast.syncDataOf(cast)

                            # Envoi vers Jeedom
                            Comm.sendToJeedom.add_changes('casts::' + data['uuid'], data)  # type: ignore
                        else:
                            logging.warning('[DAEMON][SCANNER][SCHEDULE] Chromecast Status is KO :: %s', cast.name)
                    except Exception as e:
                        logging.error('[DAEMON][SCANNER][SCHEDULE] Exception :: %s', e)
                        logging.debug(traceback.format_exc())
                        
        except Exception as e:
            logging.error('[DAEMON][SCANNER] Exception on Scanner :: %s', e)
            logging.debug(traceback.format_exc())
            return False
        myConfig.ScanLastTime = int(time.time())
        myConfig.ScanPending = False
        return True

    @staticmethod
    def getResourcesUsage():
        if resource is not None and logging.getLogger().isEnabledFor(logging.INFO):
            resourcesUse = resource.getrusage(resource.RUSAGE_SELF)  # type: ignore
            try:
                uTime = getattr(resourcesUse, 'ru_utime')
                sTime = getattr(resourcesUse, 'ru_stime')
                maxRSS = getattr(resourcesUse, 'ru_maxrss')
                totalTime = uTime + sTime
                currentTime = int(time.time())
                timeDiff = currentTime - myConfig.ResourcesLastTime
                timeDiffTotal = currentTime - myConfig.ResourcesFirstTime
                logging.info('[DAEMON][RESOURCES] Total CPU Time used : %.3fs (%.2f%%) | Last %i sec : %.3fs (%.2f%%) | Memory : %s Mo', totalTime, totalTime / timeDiffTotal * 100, timeDiff, totalTime - myConfig.ResourcesLastUsed, (totalTime - myConfig.ResourcesLastUsed) / timeDiff * 100, int(round(maxRSS / 1024)))
                myConfig.ResourcesLastUsed = totalTime
                myConfig.ResourcesLastTime = currentTime
            except Exception:
                pass

    @staticmethod
    def purgeCache(nbDays='0'):
        if nbDays == '0':  # clean entire directory including containing folder
            logging.info('[DAEMON][PURGE-CACHE] Clean Cache :: ALL Files.')
            path = myConfig.ttsCacheFolderTmp
            try:
                if os.path.exists(path):
                    nbFiles = 0
                    for f in os.listdir(path):
                        os.remove(os.path.join(path, f))
                        nbFiles += 1
                    logging.info("[DAEMON][PURGE-CACHE] Clean Cache (OK) :: %s Files Deleted", str(nbFiles))
            except Exception as e:
                logging.error('[DAEMON][PURGE-CACHE] Error while cleaning all cache files :: %s', e)
                logging.debug(traceback.format_exc())
        else:  # clean only files older than X days
            logging.info('[DAEMON][PURGE-CACHE] Clean Cache :: Based on Files Age.')
            now = time.time()
            path = myConfig.ttsCacheFolderTmp
            try:
                if os.path.exists(path):
                    allFiles = os.listdir(path)
                    nbRemoved = 0
                    for f in allFiles:
                        fPath = os.path.join(path, f)
                        if os.stat(fPath).st_mtime < (now - (int(nbDays) * 86400)):
                            os.remove(fPath)
                            nbRemoved += 1
                    # Noms de fichiers = hash MD5, sans valeur informative individuelle — seul le compte importe
                    logging.info(
                        '[DAEMON][PURGE-CACHE] Clean Cache (OK) :: %d/%d fichier(s) supprimé(s) (> %s jours)',
                        nbRemoved, len(allFiles), nbDays
                    )
            except Exception as e:
                logging.error('[DAEMON][PURGE-CACHE] Error while cleaning cache based on files age :: %s', e)
                logging.debug(traceback.format_exc())

    @staticmethod
    def isURL(url):
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc, result.path])
        except Exception as e:
            logging.error('[DAEMON][isURL] Exception :: %s', e)
            return False
        
class myCast:

    # Sérialise l'inscription et la désactivation des listeners : castListeners est appelé depuis le thread des messages Jeedom (addcast)
    # et depuis celui de la découverte (castCallBack) — sans verrou, les deux pourraient inscrire chacun leurs listeners pour le même appareil
    _listenersLock = threading.RLock()
    _connectLock = threading.Lock()

    @staticmethod
    def castListeners(chromecast=None, uuid=None):
        """ Connect and Add Listener for Chromecast """
        with myCast._listenersLock:
            return myCast._castListeners(chromecast, uuid)

    @staticmethod
    def castRemove(chromecast=None, uuid=None):
        """ Remove Listener and Connection for Chromecast """
        with myCast._listenersLock:
            return myCast._castRemove(chromecast, uuid)

    @staticmethod
    def isStaleCast(chromecast):
        """ True si l'objet a été remplacé dans NETCAST_DEVICES (équipement désactivé / supprimé, cf. castRemove) : ses listeners, toujours inscrits, doivent se taire """
        return myConfig.NETCAST_DEVICES.get(chromecast.uuid) is not chromecast

    @staticmethod
    def castConnect(chromecast, timeout=None):
        """ Démarre la connexion du Chromecast si elle ne l'est pas déjà ; si timeout est fourni, attend qu'il soit prêt (lève RequestTimeout sinon) """
        # Verrou : deux diffusions simultanées peuvent viser le même membre de groupe non connecté (un thread ne démarre qu'une fois)
        with myCast._connectLock:
            if not chromecast.socket_client.is_alive():
                chromecast.start()
        if timeout is not None:
            chromecast.wait(timeout=timeout)

    @staticmethod
    def isActiveGroupMember(uuid):
        """ True si l'appareil (UUID) est membre d'au moins un groupe actif dans Jeedom """
        # Comparaison sur des UUID et non des chaînes : les appareils annoncent leurs membres avec ou sans tirets
        for mz in list(myConfig.NETCAST_GROUPS.values()):  # copie : modifié par la découverte / castRemove
            for member in mz.members:
                try:
                    if UUID(member) == uuid:
                        return True
                except ValueError:
                    continue
        return False

    @staticmethod
    def connectGroupMember(uuid):
        """ Connexion en amont (sans listeners) d'un membre de groupe actif non actif dans Jeedom, pour régler son volume lors des diffusions sur le groupe.
        Déclenchée par les événements (membre annoncé par le groupe, appareil découvert), jamais lors d'une diffusion : aucune latence ajoutée.
        Pas de déconnexion si l'appareil quitte le groupe (bascules internes de Google en rafale) : seule la désactivation dans Jeedom déconnecte. """
        if myConfig.IS_ENDING or uuid in myConfig.GCAST_UUID or not myCast.isActiveGroupMember(uuid):
            return  # arrêt du démon en cours, actif dans Jeedom (connecté avec ses listeners, cf. castListeners) ou membre d'aucun groupe actif
        chromecast = myConfig.NETCAST_DEVICES.get(uuid)
        if chromecast is None or chromecast.socket_client.is_alive():
            return  # pas encore découvert (castCallBack s'en chargera) ou déjà connecté
        try:
            myCast.castConnect(chromecast)
            logging.debug('[DAEMON][NETCAST][GroupMember] Chromecast with name :: %s :: Connection started (group member)', str(chromecast.name))
        except Exception as e:
            logging.error('[DAEMON][NETCAST][GroupMember] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())

    @staticmethod
    def releaseTestCast(uuid):
        """ Referme la connexion ouverte pour un TTS de test, si l'appareil n'est ni actif dans Jeedom ni membre d'un groupe actif
        (sinon elle resterait ouverte jusqu'au redémarrage du démon) """
        if uuid in myConfig.GCAST_UUID or myCast.isActiveGroupMember(uuid):
            return
        logging.debug('[DAEMON][Cast] Test terminé :: fermeture de la connexion ouverte pour le test (%s)', uuid)
        myCast.castRemove(uuid=uuid)

    # ── Découverte par IP ───────────────────────────────────────────────────────
    # Les adresses des équipements actifs (IP_HOSTS) sont interrogées par PyChromecast (HostBrowser) en complément du mDNS.
    # ipHostsApplied mémorise celles que nous lui avons transmises, pour ne retirer que les nôtres (il ajoute aussi lui-même les hôtes des groupes)
    ipHostsApplied = set()
    _ipHostsLock = threading.Lock()

    _hostnameLabel = re.compile(r'^(?!-)[a-z0-9-]{1,63}(?<!-)$')

    @staticmethod
    def normalizeHost(host):
        """ Adresse normalisée, ou None si invalide :
        - adresse IPv4 / IPv6 : crochets retirés, IPv6 mappée ramenée en IPv4 ; link-local (fe80::…, 169.254.x.x) refusées,
          car elles nécessitent l'interface réseau et ne sont pas stables
        - nom d'hôte (RFC 1123) : minuscules, point final retiré ; non résolu ici, le système le résout à chaque connexion.
          Une chaîne de chiffres et de points qui n'est pas une IP valide (faute de frappe probable) est refusée """
        if not host:
            return None
        value = str(host).strip().strip('[]')
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            name = value.lower().rstrip('.')
            if not name or len(name) > 253 or re.fullmatch(r'[0-9.]+', name):
                return None
            return name if all(myCast._hostnameLabel.match(label) for label in name.split('.')) else None
        if ip.version == 6 and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            return None
        return str(ip)

    @staticmethod
    def isIpAddress(host):
        """ True si l'adresse (normalisée) est une adresse IP, False si c'est un nom d'hôte """
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return False

    @staticmethod
    def ipHostsList():
        """ Adresses distinctes des équipements actifs (une adresse peut être partagée : appareil + groupes qu'il héberge) """
        return sorted(set(myConfig.IP_HOSTS.values()))

    @staticmethod
    def setIpHost(uuid, host):
        """ Enregistre (ou met à jour) l'adresse d'un équipement actif ; True si la table a changé """
        if not myConfig.ipDiscoveryEnabled:
            return False
        normalized = myCast.normalizeHost(host)
        previous = myConfig.IP_HOSTS.get(uuid)
        if normalized is None:
            logging.debug('[DAEMON][IPDISCOVERY] Adresse ignorée (invalide) pour %s :: %s', uuid, host)
            changed = myConfig.IP_HOSTS.pop(uuid, None) is not None
        else:
            changed = previous != normalized
            myConfig.IP_HOSTS[uuid] = normalized
            if previous is not None and changed:
                myCast._replaceHostService(uuid, previous, normalized)
        if changed:
            myCast.applyIpHosts()
        return changed

    @staticmethod
    def _replaceHostService(uuid, oldHost, newHost):
        """ Adresse modifiée (page de l'équipement, Scan, synchronisation) : met à jour le chemin d'accès par IP de l'appareil.
        L'ensemble des chemins (cast_info.services) est partagé avec sa connexion, qui le relit à chaque tentative de reconnexion.
        Si un chemin existe déjà pour la nouvelle adresse (ajouté par PyChromecast, avec le bon port : groupe déplacé sur une autre
        enceinte), l'ancien est seulement retiré. Sinon, il est recréé avec le port connu à cette adresse s'il y en a un (le navigateur
        peut déjà la connaître avant de l'avoir interrogée) : un ancien port ajouterait un chemin qui ne répond pas """
        chromecast = myConfig.NETCAST_DEVICES.get(uuid)
        if chromecast is None:
            return
        services = chromecast.cast_info.services
        hasNewHost = any(isinstance(s, HostServiceInfo) and myCast.normalizeHost(s.host) == newHost for s in list(services))
        info = myCast.castInfoOf(chromecast)
        knownPort = info.port if myCast.normalizeHost(info.host) == newHost else None
        replaced = False
        for service in list(services):
            if isinstance(service, HostServiceInfo) and myCast.normalizeHost(service.host) == oldHost:
                services.discard(service)
                replaced = True
                if not hasNewHost:
                    services.add(HostServiceInfo(newHost, knownPort or service.port))
                    hasNewHost = True
        if replaced:
            logging.info('[DAEMON][IPDISCOVERY] Chromecast with name :: %s :: Adresse modifiée %s -> %s', str(chromecast.name), oldHost, newHost)

    @staticmethod
    def removeIpHost(uuid):
        """ Retire l'adresse d'un équipement désactivé / supprimé ; True si la table a changé """
        if myConfig.IP_HOSTS.pop(uuid, None) is None:
            return False
        myCast.applyIpHosts()
        return True

    @staticmethod
    def applyIpHosts():
        """ Transmet les adresses à l'interrogation de PyChromecast : ajout des nouvelles, retrait de celles qui ne servent plus """
        browser = myConfig.NETCAST_BROWSER
        if browser is None:
            return  # navigateur pas encore créé : la liste lui sera transmise à sa création (mainLoop)
        with myCast._ipHostsLock:
            wanted = set(myCast.ipHostsList())
            hostBrowser = browser.host_browser
            added = sorted(wanted - myCast.ipHostsApplied)
            removed = myCast.ipHostsApplied - wanted
            if added:
                hostBrowser.add_hosts(added)
            if removed:
                # update_hosts retire tout hôte absent de la liste reçue : on lui passe les hôtes actuels (dont ceux ajoutés
                # par PyChromecast pour les groupes) moins les nôtres devenus inutiles
                current = set(getattr(hostBrowser, '_known_hosts', {}).keys())
                hostBrowser.update_hosts(sorted(current - removed))
            myCast.ipHostsApplied = wanted
            if added or removed:
                logging.debug('[DAEMON][IPDISCOVERY] Adresses interrogées :: %s | ajout = %s | retrait = %s',
                              ', '.join(sorted(wanted)) or '(aucune)', ', '.join(added) or '-', ', '.join(sorted(removed)) or '-')

    @staticmethod
    def castInfoOf(chromecast):
        """ Informations à jour de l'appareil (nom, adresse, port…) : chromecast.cast_info est figé à la création de l'objet, alors que
        le navigateur remplace son CastInfo à chaque annonce mDNS ou interrogation par IP. Repli sur cast_info si l'appareil n'est pas
        (encore) vu par le navigateur, ex. ajouté par la recherche par IP """
        browser = myConfig.NETCAST_BROWSER
        info = browser.devices.get(chromecast.uuid) if browser is not None else None
        return info if info is not None else chromecast.cast_info

    @staticmethod
    def scanDataOf(chromecast, lastscan):
        """ Données envoyées à Jeedom par le Scan, depuis les informations à jour (castInfoOf). Le type et le fabricant d'un modèle
        inconnu de PyChromecast ne sont connus que de l'objet (interrogation de l'appareil à sa création) : repli sur cast_info,
        comme pour un nom absent de l'annonce mDNS """
        info = myCast.castInfoOf(chromecast)
        initial = chromecast.cast_info
        return {
            'friendly_name': info.friendly_name or initial.friendly_name,
            'uuid': str(chromecast.uuid),
            'lastscan': lastscan,
            'model_name': info.model_name,
            'cast_type': info.cast_type or initial.cast_type,
            'manufacturer': info.manufacturer or initial.manufacturer,
            # Adresse utilisable uniquement ('' sinon, ex. IPv6 link-local annoncée passagèrement par le mDNS) : PHP conserve alors l'actuelle
            'host': myCast.normalizeHost(info.host) or '',
            'port': info.port,
            'scanmode': 1,
            'updatedBy': 'mdns'
        }

    @staticmethod
    def syncDataOf(chromecast):
        """ Synchronisation des fiches Jeedom (cycle ScheduleMode), appliquée par PHP champ par champ s'il a changé : le Scan en continu.
        Seuls le nom, l'adresse et le port sont synchronisés (ce qui change réellement) : modèle, fabricant et type n'ont pas la même
        source en mDNS et par IP, et basculeraient à chaque réécriture du navigateur.
        Adresse et port : là où l'appareil est actuellement vu (mDNS ou IP), donc toujours cohérents entre eux (groupe déplacé sur une
        autre enceinte, TV interrogée une seule fois…). Rien si l'appareil n'est plus vu ; adresse omise si elle n'est pas utilisable
        (IPv6 link-local fournie par le mDNS) """
        if (myCast.discoveryOf(chromecast) or 'Aucun') == 'Aucun':
            return {}
        info = myCast.castInfoOf(chromecast)
        sync = {'friendly_name': info.friendly_name or chromecast.cast_info.friendly_name}
        host = myCast.normalizeHost(info.host)
        if host is not None:  # le port n'est envoyé qu'avec l'adresse : seul, il pourrait ne pas correspondre à l'adresse de la fiche
            sync['host'] = host
            sync['port'] = info.port
        return sync

    @staticmethod
    def discoveryOf(chromecast):
        """ Chemins par lesquels l'appareil est actuellement vu : 'mDNS', 'IP', 'mDNS + IP' ou 'Aucun' (commande info « Découverte ») """
        try:
            services = None
            browser = myConfig.NETCAST_BROWSER
            if browser is not None:
                info = browser.devices.get(chromecast.uuid)
                if info is not None:
                    services = list(info.services)
            if services is None:  # appareil ajouté par la recherche par IP, pas encore vu par le navigateur
                services = list(chromecast.cast_info.services)
            paths = []
            if any(isinstance(s, MDNSServiceInfo) for s in services):
                paths.append('mDNS')
            if any(isinstance(s, HostServiceInfo) for s in services):
                paths.append('IP')
            return ' + '.join(paths) or 'Aucun'
        except Exception as e:  # services modifiés par un autre thread pendant la lecture : valeur rafraîchie au cycle suivant
            logging.debug('[DAEMON][IPDISCOVERY] discoveryOf (%s) :: %s', chromecast.name, e)
            return None

    @staticmethod
    def runHostSearch(inputs):
        """ Scan (IP), commande asynchrone : recherche dans un thread, puis envoi du résultat à Jeedom (rappel jeettscast.php), qui crée
        ou met à jour les équipements trouvés (même chemin que le Scan) et pousse le compte rendu à la fenêtre (événement ttscast::hostSearch) """
        try:
            result = myCast.searchHosts(inputs)
        except Exception as e:
            logging.error('[DAEMON][IPDISCOVERY] Exception :: %s', e)
            logging.debug(traceback.format_exc())
            result = {'error': 'exception', 'devices': [], 'errors': [], 'groupsNotAdded': []}
        Comm.sendToJeedom.send_change_immediate({'hostSearch': result})  # type: ignore

    @staticmethod
    def searchHosts(inputs):
        """ Scan (IP) : interroge les adresses saisies et retourne les appareils trouvés, ainsi que les groupes qu'ils hébergent
        (un groupe hébergé ailleurs n'est pas retenu : il est signalé, l'utilisateur peut saisir l'adresse de son hôte).
        Les appareils retenus sont ajoutés aussitôt aux appareils connus, pour être utilisables dès leur création dans Jeedom.
        Retourne {'devices': [...], 'errors': [...], 'groupsNotAdded': [...]} ('error': 'disabled' si l'option est désactivée) """
        if not myConfig.ipDiscoveryEnabled:
            return {'error': 'disabled', 'devices': [], 'errors': [], 'groupsNotAdded': []}

        errors = []
        hosts = []
        for raw in inputs:
            host = myCast.normalizeHost(raw)
            if host is None:
                errors.append({'input': str(raw), 'reason': 'invalid'})
            elif host not in hosts:
                hosts.append(host)
        logging.info('[DAEMON][IPDISCOVERY] Scan (IP) :: %s', ', '.join(hosts) or '(aucune adresse valide)')
        if not hosts:
            return {'devices': [], 'errors': errors, 'groupsNotAdded': []}

        context = get_ssl_context()
        found = {}         # { UUID: entrée } — dédoublonne un appareil saisi sous plusieurs adresses (IPv4 et IPv6)
        elsewhere = {}     # { UUID groupe: (nom, hôte) } — groupes hébergés par un appareil non saisi

        def probe(host):
            # Tout le réseau d'une adresse dans son thread (identification, puis groupes si multizone) : les résultats sont
            # triés ensuite dans ce thread-ci, sans accès concurrent à found / elsewhere
            # Nom d'hôte : résolution préalable, pour distinguer un nom introuvable d'un appareil qui ne répond pas
            if not myCast.isIpAddress(host):
                try:
                    socket.getaddrinfo(host, 8009, proto=socket.IPPROTO_TCP)
                except OSError:
                    return host, 'unresolved', None
            info = get_device_info(host, timeout=8, context=context)
            multizone = None
            if info is not None and info.uuid is not None and info.multizone_supported:
                multizone = get_multizone_status(host, timeout=8, context=context)
            return host, info, multizone

        with ThreadPoolExecutor(max_workers=min(16, len(hosts))) as executor:
            probes = list(executor.map(probe, hosts))

        for host, info, multizone in probes:
            if info == 'unresolved':
                errors.append({'input': host, 'reason': 'unresolved'})
                continue
            if info is None or info.uuid is None:
                errors.append({'input': host, 'reason': 'noDevice'})
                continue
            found.setdefault(info.uuid, {
                'type': 'device', 'uuid': info.uuid, 'friendly_name': info.friendly_name, 'model_name': info.model_name,
                'manufacturer': info.manufacturer, 'cast_type': info.cast_type, 'host': host, 'port': 8009
            })
            if multizone is None:
                continue
            for group in itertools.chain(multizone.dynamic_groups, multizone.groups):
                if group.uuid is None:
                    continue
                # PyChromecast ne donne le port que si l'appareil interrogé héberge lui-même le groupe (elected_leader = self) :
                # le groupe est alors joignable à l'adresse saisie (même nom d'hôte si un nom a été saisi), sur son propre port
                if group.port is not None:
                    found.setdefault(group.uuid, myCast._groupEntry(group, host))
                else:
                    groupHost = myCast.normalizeHost(group.host)
                    if groupHost is not None:  # sans hôte : paire stéréo, pilotée via son enceinte leader
                        elsewhere.setdefault(group.uuid, (group.friendly_name, groupHost))

        for entry in found.values():
            myCast._registerHostDevice(entry)

        devices = [dict(entry, uuid=str(entry['uuid']), updatedBy='ip') for entry in found.values()]
        groupsNotAdded = [{'uuid': str(u), 'friendly_name': name, 'host': host} for u, (name, host) in elsewhere.items() if u not in found]
        logging.info('[DAEMON][IPDISCOVERY] Scan (IP) terminé :: trouvés = %s | erreurs = %s | groupes hébergés ailleurs = %s',
                     '; '.join(f"{d['friendly_name']} ({d['host']}:{d['port']})" for d in devices) or '(aucun)',
                     '; '.join(f"{e['input']} ({e['reason']})" for e in errors) or '(aucune)',
                     '; '.join(f"{g['friendly_name']} ({g['host']})" for g in groupsNotAdded) or '(aucun)')
        return {'devices': devices, 'errors': errors, 'groupsNotAdded': groupsNotAdded}

    @staticmethod
    def _groupEntry(group, host):
        return {
            'type': 'group', 'uuid': group.uuid, 'friendly_name': group.friendly_name, 'model_name': 'Google Cast Group',
            'manufacturer': 'Google Inc.', 'cast_type': 'group', 'host': host, 'port': group.port
        }

    @staticmethod
    def _registerHostDevice(entry):
        """ Ajoute aux appareils connus un appareil trouvé par IP (s'il ne l'est pas déjà, par mDNS ou par une recherche précédente) """
        if entry['uuid'] in myConfig.NETCAST_DEVICES:
            return
        try:
            castInfo = CastInfo(
                {HostServiceInfo(entry['host'], entry['port'])}, entry['uuid'], entry['model_name'], entry['friendly_name'],
                entry['host'], entry['port'], entry['cast_type'], entry['manufacturer']
            )
            chromecast = pychromecast.get_chromecast_from_cast_info(castInfo, myConfig.NETCAST_ZCONF, tries=None, retry_wait=5, timeout=30)
            myCast.castCallBack(chromecast)
        except Exception as e:
            logging.error('[DAEMON][IPDISCOVERY] Exception (%s) :: %s', entry['friendly_name'], e)
            logging.debug(traceback.format_exc())

    @staticmethod
    def _castListeners(chromecast=None, uuid=None):
        if not chromecast:
            if uuid in myConfig.NETCAST_DEVICES:
                chromecast = myConfig.NETCAST_DEVICES[uuid]
                logging.info('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: Add Listeners', str(chromecast.name))
            else:
                logging.debug('[DAEMON][NETCAST][CastListeners] Pas encore découvert, connexion à sa découverte :: %s', uuid)
                return False

        # PyChromecast ne permet pas de désinscrire un listener receiver / média / connexion : ils sont liés à l'objet Chromecast,
        # remplacé par une copie neuve lorsque l'équipement est désactivé / supprimé (cf. castRemove), ce qui les retire avec lui.
        if uuid in myConfig.LISTENER_CAST:
            logging.debug('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: Listeners already active', str(chromecast.name))
            return True

        try:
            myConfig.LISTENER_CAST[uuid] = myCast.MyCastStatusListener(chromecast.name, chromecast)
            chromecast.register_status_listener(myConfig.LISTENER_CAST[uuid])
        except Exception as e:
            logging.error('[DAEMON][NETCAST][CastListeners][CastStatus] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())

        try:
            myConfig.LISTENER_MEDIA[uuid] = myCast.MyMediaStatusListener(chromecast.name, chromecast)
            chromecast.media_controller.register_status_listener(myConfig.LISTENER_MEDIA[uuid])
        except Exception as e:
            logging.error('[DAEMON][NETCAST][CastListeners][MediaStatus] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())

        try:
            myConfig.LISTENER_CONNECT[uuid] = myCast.MyConnectionStatusListener(chromecast.name, chromecast)
            chromecast.register_connection_listener(myConfig.LISTENER_CONNECT[uuid])
        except Exception as e:
            logging.error('[DAEMON][NETCAST][CastListeners][ConnectStatus] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())

        # Gestion Multizone, uniquement pour les groupes configurés dans Jeedom (retiré avec l'objet Chromecast dans castRemove)
        if chromecast.cast_info.cast_type == 'group':
            if uuid not in myConfig.NETCAST_GROUPS:
                try:
                    mz = MultizoneController(chromecast.uuid)
                    chromecast.register_handler(mz)
                    mz.register_listener(myCast.MyMultizoneStatusListener(chromecast.name, chromecast))
                    myConfig.NETCAST_GROUPS[uuid] = mz
                    logging.debug('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: MultizoneController added', str(chromecast.name))
                    # On force une update pour peupler la liste initialement
                    try:
                        mz.update_members()
                    except NotConnected:
                        # Groupe encore en cours de connexion : les membres seront lus à la connexion (MyConnectionStatusListener)
                        logging.debug('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: Group not connected yet, members will be read on connection', str(chromecast.name))
                except Exception as e:
                    logging.error('[DAEMON][NETCAST][CastListeners][Multizone] Exception (%s) :: %s', str(chromecast.name), e)
                    logging.debug(traceback.format_exc())
            else:
                logging.debug('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: MultizoneController already active', str(chromecast.name))

        # Déjà connecté en tant que membre d'un groupe actif (cf. connectGroupMember) : le statut CONNECTED a été émis avant l'inscription
        # des listeners, l'état courant est donc poussé ici (sinon Jeedom resterait hors ligne jusqu'au prochain scan programmé)
        if chromecast.socket_client.is_connected:
            Comm.sendToJeedom.add_changes('castsRT::' + str(uuid), {'uuid': str(uuid), 'realtime': 1, 'status_type': 'connect', 'online': '1'})  # type: ignore
            if chromecast.status is not None and uuid in myConfig.LISTENER_CAST:
                myConfig.LISTENER_CAST[uuid].new_cast_status(chromecast.status)
            logging.info('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: Already connected (group member)', str(chromecast.name))
            return True

        # Connexion lancée après l'inscription des listeners (le premier statut CONNECTED est ainsi reçu), sans attente :
        # un équipement injoignable (TV en veille) ne bloque rien, son état en ligne / hors ligne remonte via MyConnectionStatusListener
        try:
            myCast.castConnect(chromecast)
            logging.info('[DAEMON][NETCAST][CastListeners] Chromecast with name :: %s :: Connection started', str(chromecast.name))
        except Exception as e:
            logging.error('[DAEMON][NETCAST][CastListeners][Connect] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())
        return True

    @staticmethod
    def _castRemove(chromecast=None, uuid=None):
        if not chromecast:
            if uuid in myConfig.NETCAST_DEVICES:
                chromecast = myConfig.NETCAST_DEVICES[uuid]
            else:
                logging.debug('[DAEMON][NETCAST][CastRemove] Aucun Chromecast avec cet UUID :: %s', uuid)
                return False

        hadListeners = myConfig.LISTENER_CAST.pop(uuid, None) is not None
        myConfig.LISTENER_MEDIA.pop(uuid, None)
        myConfig.LISTENER_CONNECT.pop(uuid, None)
        groupMz = myConfig.NETCAST_GROUPS.pop(uuid, None)

        # Groupe désactivé / supprimé : ses membres connectés uniquement pour lui (ni actifs dans Jeedom, ni membres d'un autre
        # groupe actif) sont déconnectés. Le groupe est retiré de NETCAST_GROUPS avant ce test, il n'est donc plus compté
        if groupMz is not None:
            for member in list(groupMz.members):
                try:
                    memberUUID = UUID(member)
                except ValueError:
                    continue
                if memberUUID not in myConfig.GCAST_UUID and not myCast.isActiveGroupMember(memberUUID):
                    memberCast = myConfig.NETCAST_DEVICES.get(memberUUID)
                    if memberCast is not None and memberCast.socket_client.is_alive():
                        logging.debug('[DAEMON][NETCAST][CastRemove] Group %s removed :: disconnecting member %s (connected only for this group)', str(chromecast.name), str(memberCast.name))
                        myCast._castRemove(uuid=memberUUID)

        # Déconnexion réelle (sans attendre la fin du thread), puis remplacement par une copie neuve non connectée :
        # PyChromecast ne permet ni de redémarrer une connexion arrêtée ni de désinscrire ses listeners, la copie repart de zéro.
        # Elle reste dans NETCAST_DEVICES pour le scan, et peut être connectée à la demande si l'appareil est membre d'un groupe actif.
        isAlive = chromecast.socket_client.is_alive()
        if not (isAlive or hadListeners):
            logging.debug('[DAEMON][NETCAST][CastRemove] Chromecast with name :: %s :: Not connected, nothing to do', str(chromecast.name))
            return True
        try:
            if isAlive:
                chromecast.socket_client.disconnect()
            myConfig.NETCAST_DEVICES[uuid] = pychromecast.get_chromecast_from_cast_info(
                chromecast.cast_info, myConfig.NETCAST_ZCONF, tries=None, retry_wait=5, timeout=30
            )
            logging.info('[DAEMON][NETCAST][CastRemove] Chromecast with name :: %s :: Disconnected', str(chromecast.name))
        except Exception as e:
            logging.error('[DAEMON][NETCAST][CastRemove] Exception (%s) :: %s', str(chromecast.name), e)
            logging.debug(traceback.format_exc())

        # Rien n'est envoyé à Jeedom (le DISCONNECTED tardif de l'ancien objet est ignoré, cf. isStaleCast) : l'équipement peut déjà
        # être supprimé. Le passage hors ligne d'un équipement désactivé est fait côté PHP (disableCastToDaemon)

        # Toujours membre d'un groupe actif : la copie neuve est reconnectée sans listeners, pour le volume des diffusions sur le groupe
        myCast.connectGroupMember(uuid)
        return True

    @staticmethod
    def castCallBack(chromecast=None):
        """ Service CallBack de découverte des Google Cast """

        if chromecast is None:
            return

        if chromecast.uuid not in myConfig.NETCAST_DEVICES:
            myConfig.NETCAST_DEVICES[chromecast.uuid] = chromecast
            logging.debug('[DAEMON][NETCAST][CastCallBack] Chromecast with name :: %s :: Added to NETCAST_DEVICES (Nb :: %s)', str(chromecast.name), len(myConfig.NETCAST_DEVICES))
        else:
            logging.debug('[DAEMON][NETCAST][CastCallBack] Chromecast with name :: %s :: Already in NETCAST_DEVICES', str(chromecast.name))
            return

        # Connexion uniquement pour les équipements actifs dans Jeedom. Les autres restent connus (scan) sans connexion,
        # sauf s'ils sont membres d'un groupe actif : connexion en amont, sans listeners (cf. connectGroupMember)
        if chromecast.uuid in myConfig.GCAST_UUID:
            myCast.castListeners(chromecast=chromecast, uuid=chromecast.uuid)
        elif myCast.isActiveGroupMember(chromecast.uuid):
            # Découvert après son groupe : multizone_member_added a déjà été reçu sans pouvoir le connecter
            myCast.connectGroupMember(chromecast.uuid)
        else:
            logging.debug('[DAEMON][NETCAST][CastCallBack] Chromecast with name :: %s :: Not enabled in Jeedom (yet?), no connection for now', str(chromecast.name))

    class MyCastListener(pychromecast.discovery.AbstractCastListener):
        """Listener for discovering chromecasts."""

        def add_cast(self, uuid, _service):
            """Called when a new cast has been discovered."""
            # print(f"Found cast device '{myConfig.NETCAST_BROWSER.services[uuid].friendly_name}' with UUID {uuid}")
            logging.debug('[DAEMON][NETCAST][Add_Cast] Found Cast Device (Name/UUID) :: ' + myConfig.NETCAST_BROWSER.services[uuid].friendly_name + ' / ' + str(uuid))  # type: ignore
            # TODO Action lorsqu'un GoogleCast est ajouté
            """ if uuid in myConfig.NETCAST_DEVICES:
                chromecasts = [mycast for mycast in myConfig.NETCAST_DEVICES if mycast.uuid == uuid]
            else:
                chromecasts = None
            if not chromecasts:
                myConfig.NETCAST_DEVICES.append(pychromecast.get_chromecast_from_cast_info(myConfig.NETCAST_BROWSER.services[uuid], myConfig.NETCAST_ZCONF, 1, 10, 30))
                logging.debug('[DAEMON][NETCAST][Add_Cast] NETCAST_DEVICES Append :: ' + myConfig.NETCAST_BROWSER.services[uuid].friendly_name + ' / ' + str(uuid))
            else:
                logging.debug('[DAEMON][NETCAST][Add_Cast] NETCAST_DEVICES :: Device déjà présent') """
            # TODO myConfig.NETCAST_DEVICES add device ?

        def remove_cast(self, uuid, _service, cast_info):
            """Called when a cast has been lost (MDNS info expired or host down)."""
            # print(f"Lost cast device '{cast_info.friendly_name}' with UUID {uuid}")
            logging.debug('[DAEMON][NETCAST][Remove_Cast] Lost Cast Device (Name/UUID) :: ' + cast_info.friendly_name + ' / ' + str(uuid))
            # TODO Action lorsqu'un GoogleCast est supprimé
            # TODO myConfig.NETCAST_DEVICES remove device + Listener ?

        def update_cast(self, uuid, _service):
            """Called when a cast has been updated (MDNS info renewed or changed)."""
            # print(f"Updated cast device '{myConfig.NETCAST_BROWSER.services[uuid].friendly_name}' with UUID {uuid}")
            logging.debug('[DAEMON][NETCAST][Update_Cast] Updated Cast Device (Name/UUID) :: ' + myConfig.NETCAST_BROWSER.services[uuid].friendly_name + ' / ' + str(uuid))  # type: ignore
            # TODO Action lorsqu'un GoogleCast est mis à jour
            # TODO Est ce que cela remplace les autres listener notamment le média ? 

    class MyCastStatusListener(CastStatusListener):
        """Cast status listener"""

        def __init__(self, name, cast):
            self.name = name
            self.cast = cast

        def new_cast_status(self, status):
            if myCast.isStaleCast(self.cast):
                return
            logging.debug('[DAEMON][NETCAST][New_Cast_Status] ' + self.name + ' :: STATUS Chromecast change :: ' + str(status))
            try:
                castVolumeLevel = int(status.volume_level * 100)
                castAppDisplayName = status.display_name if status.display_name is not None else "N/A"
                castAppId = status.app_id if status.app_id is not None else "N/A"
                castSessionId = status.session_id if status.session_id is not None else "N/A"
                castStatusText = status.status_text if status.status_text is not None else "N/A"
                castIsStandBy = '1' if status.is_stand_by else '0'
                
                data = {
                    'uuid': str(self.cast.uuid),
                    'is_stand_by': castIsStandBy,
                    'volume_level': castVolumeLevel,
                    'volume_muted': status.volume_muted,
                    'display_name': castAppDisplayName,
                    'app_id': castAppId,
                    'session_id': castSessionId,
                    'status_text': castStatusText,
                    'realtime': 1,
                    'status_type': 'cast'
                }

                # IDLE forcé (UUID non résolu) uniquement sur app_id Backdrop/None, sinon la clé est omise.
                if status.app_id in (None, pychromecast.IDLE_APP_ID):
                    myConfig.pluginSessions.pop(str(self.cast.uuid), None)
                    data['playback_owner'] = 'IDLE'
                elif status.app_id == myConfig.dashCastAppId:
                    data['playback_owner'] = 'DASHCAST'

                # Envoi vers Jeedom
                Comm.sendToJeedom.add_changes('castsRT::' + data['uuid'], data)  # type: ignore
            except Exception as e:
                logging.error('[DAEMON][NETCAST][New_Cast_Status] Exception :: %s', e)
                logging.debug(traceback.format_exc())
                  
    class MyMediaStatusListener(MediaStatusListener):
        """Status media listener"""

        def __init__(self, name, cast):
            self.name = name
            self.cast = cast

        def new_media_status(self, status):
            if myCast.isStaleCast(self.cast):
                return
            logging.debug('[DAEMON][NETCAST][New_Media_Status] ' + self.name + ' :: STATUS Media change :: ' + str(status))
            try:
                mediaLastUpdated = None
                if (status.last_updated is not None):
                    last_updated = status.last_updated.replace(tzinfo=datetime.timezone.utc)
                    last_updated_local = last_updated.astimezone(tz=None)
                    mediaLastUpdated = last_updated_local.strftime("%d/%m/%Y - %H:%M:%S")
                else:
                    mediaLastUpdated = "N/A"
                
                """ if self.cast.socket_client.is_connected:
                    castIsOnline = '1'
                else:
                    castIsOnline = '0' """
                
                mediaIsIdle = '1' if status.player_is_idle or status.player_state == 'UNKNOWN' else '0'
                mediaIsBusy = '1' if Functions.isMediaBusy(status) else '0'
                
                mediaPlayerState = status.player_state if status.player_state is not None else "N/A"
                mediaTitle = status.title if status.title is not None else "N/A"
                mediaArtist = status.artist if status.artist is not None else "N/A"
                mediaAlbumName = status.album_name if status.album_name is not None else "N/A"
                mediaDuration = status.duration
                mediaCurrentTime = status.current_time
                
                if status.images:
                    mediaImage = status.images[0].url
                else:
                    mediaImage = ""
                    
                mediaContentType = status.content_type if status.content_type is not None else "N/A"
                mediaStreamType = status.stream_type if status.stream_type is not None else "N/A"

                castPlaybackOwner = Functions.computePlaybackOwner(
                    Functions.resolveCanonicalUUID(str(self.cast.uuid)),
                    self.cast.media_controller.status.media_session_id,
                    mediaIsBusy == '1',
                    self.cast.status.app_id
                )

                data = {
                    'uuid': str(self.cast.uuid),
                    'player_state': mediaPlayerState,
                    'is_idle': mediaIsIdle,
                    'is_busy': mediaIsBusy,
                    'playback_owner': castPlaybackOwner,
                    'title': mediaTitle,
                    'artist': mediaArtist,
                    'duration': mediaDuration,
                    'current_time': mediaCurrentTime,
                    'image': mediaImage,
                    'album_name': mediaAlbumName,
                    'content_type': mediaContentType,
                    'stream_type': mediaStreamType,
                    'last_updated': mediaLastUpdated,
                    'realtime': 1,
                    'status_type': 'media'
                }

                # Envoi vers Jeedom
                Comm.sendToJeedom.add_changes('castsRT::' + data['uuid'], data)  # type: ignore
                
            except Exception as e:
                logging.error('[DAEMON][NETCAST][New_Media_Status] Exception :: %s', e)
                logging.debug(traceback.format_exc())

        def load_media_failed(self, queue_item_id, error_code):
            if myCast.isStaleCast(self.cast):
                return
            myConfig.loadFailures[str(self.cast.uuid)] = (time.monotonic(), error_code)  # lu par waitPlaybackEnd : fin immédiate de l'attente
            logging.error('[DAEMON][NETCAST][Load_Media_Failed] %s :: échec du chargement du média (item %s) :: %s', self.name, queue_item_id, Functions.describeLoadError(error_code))

    class MyConnectionStatusListener(ConnectionStatusListener):
        """ConnectionStatusListener"""

        def __init__(self, name, cast):
            self.name = name
            self.cast = cast

        def new_connection_status(self, status) -> None:
            """Updated connection status."""
            if myCast.isStaleCast(self.cast):
                return
            logging.debug('[DAEMON][NETCAST][New_Connect_Status] ' + self.name + ' :: STATUS Connect change :: ' + str(status))
            try:
                # The socket connection is being setup
                # CONNECTION_STATUS_CONNECTING = "CONNECTING"
                # The socket connection was complete
                CONNECTION_STATUS_CONNECTED = "CONNECTED"
                # The socket connection has been disconnected
                # CONNECTION_STATUS_DISCONNECTED = "DISCONNECTED"
                # Connecting to socket failed (after a CONNECTION_STATUS_CONNECTING)
                # CONNECTION_STATUS_FAILED = "FAILED"
                # Failed to resolve service name
                # CONNECTION_STATUS_FAILED_RESOLVE = "FAILED_RESOLVE"
                # The socket connection was lost and needs to be retried
                # CONNECTION_STATUS_LOST = "LOST"
                
                if status.status in [CONNECTION_STATUS_CONNECTED]:
                    castIsOnline = '1'
                    # Groupe : (re)lecture des membres à chaque (re)connexion — PyChromecast ne le fait que via MultizoneManager, non utilisé ici
                    mz = myConfig.NETCAST_GROUPS.get(self.cast.uuid)
                    if mz is not None:
                        try:
                            mz.update_members()
                        except Exception as e:  # l'état "en ligne" doit être remonté à Jeedom même si la lecture des membres échoue
                            logging.warning('[DAEMON][NETCAST][New_Connect_Status] %s :: Lecture des membres du groupe impossible :: %s', self.name, e)
                else:
                    castIsOnline = '0'
                    # Device déconnecté : purge la session enregistrée (évite une entrée pluginSessions orpheline).
                    myConfig.pluginSessions.pop(str(self.cast.uuid), None)
                
                data = {
                    'uuid': str(self.cast.uuid),
                    'realtime': 1,
                    'status_type': 'connect',
                    'online': castIsOnline
                }

                # Envoi vers Jeedom
                Comm.sendToJeedom.add_changes('castsRT::' + data['uuid'], data)  # type: ignore
            except Exception as e:
                logging.error('[DAEMON][NETCAST][New_Connect_Status] Exception :: %s', e)
                logging.debug(traceback.format_exc())

    class MyMultizoneStatusListener(MultiZoneControllerListener):
        """Listener for Multizone Controller events."""

        def __init__(self, name, cast):
            self.name = name
            self.cast = cast

        def multizone_member_added(self, uuid):
            """Called when a member is added to the group."""
            if myCast.isStaleCast(self.cast):
                return
            logging.debug('[DAEMON][NETCAST][Multizone] %s :: Member Added :: %s', self.name, uuid)
            try:
                myCast.connectGroupMember(UUID(uuid))
            except ValueError:
                logging.warning('[DAEMON][NETCAST][Multizone] %s :: Invalid member UUID :: %s', self.name, uuid)

        def multizone_member_removed(self, uuid):
            """Called when a member is removed from the group."""
            logging.debug('[DAEMON][NETCAST][Multizone] %s :: Member Removed :: %s', self.name, uuid)

        def multizone_status_received(self):
            """Called when multizone status is received."""
            logging.debug('[DAEMON][NETCAST][Multizone] %s :: Status Received', self.name)

# ----------------------------------------------------------------------------

def handler(signum=None, frame=None):
    logging.debug("[DAEMON] Signal %i caught, exiting...", int(signum))  # type: ignore
    shutdown()

def shutdown(exitCode=0):
    logging.info("[DAEMON] Shutdown :: Begin...")
    myConfig.IS_ENDING = True  # type: ignore
    # Chaque étape a son propre try : l'échec de l'une n'empêche pas les suivantes
    # 1. Arrêt de la découverte en premier : aucune nouvelle connexion ne doit être lancée pendant l'arrêt
    try:
        if myConfig.NETCAST_BROWSER is not None:
            myConfig.NETCAST_BROWSER.stop_discovery()
        logging.info("[DAEMON] Shutdown :: Browser Stop :: OK")
    except Exception as e:
        logging.error('[DAEMON] Shutdown :: Browser Stop :: Exception :: %s', e)
        logging.debug(traceback.format_exc())

    # 2. Déconnexion demandée à tous les appareils, puis attente avec un délai global : un appareil en cours de reconnexion
    # (thread en attente entre deux tentatives) ne bloque pas les autres et ne fait plus échouer la suite de l'arrêt
    logging.info("[DAEMON] Shutdown :: Devices Disconnect :: Begin...")
    try:
        connected = [c for c in list(myConfig.NETCAST_DEVICES.values()) if c.socket_client.is_alive()]  # les autres n'ont jamais été connectés
        for chromecast in connected:
            try:
                chromecast.socket_client.disconnect()
            except Exception as e:
                logging.error('[DAEMON] Shutdown :: Disconnect (%s) :: Exception :: %s', chromecast.name, e)
        deadline = time.monotonic() + 6  # > délai entre deux tentatives de reconnexion (retry_wait = 5 s)
        for chromecast in connected:
            chromecast.socket_client.join(timeout=max(0.0, deadline - time.monotonic()))
        notStopped = [c.name for c in connected if c.socket_client.is_alive()]
        if notStopped:
            logging.warning('[DAEMON] Shutdown :: Devices Disconnect :: Connexions non terminées dans le délai :: %s', ', '.join(notStopped))
        else:
            logging.info("[DAEMON] Shutdown :: Devices Disconnect :: OK (%d)", len(connected))
    except Exception as e:
        logging.error('[DAEMON] Shutdown :: Devices Disconnect :: Exception :: %s', e)
        logging.debug(traceback.format_exc())

    # 3. Zeroconf fermé en dernier : il sert encore aux appareils pendant leur déconnexion
    try:
        if myConfig.NETCAST_ZCONF is not None:
            myConfig.NETCAST_ZCONF.close()
        logging.info("[DAEMON] Shutdown :: ZeroConf Close :: OK")
    except Exception as e:
        logging.error('[DAEMON] Shutdown :: ZeroConf Close :: Exception :: %s', e)
        logging.debug(traceback.format_exc())
    logging.debug("[DAEMON] Removing PID file %s", myConfig.pidFile)
    try:
        # Fichier d'un autre démon (démarrage refusé, port déjà pris) : laissé, sinon Jeedom croirait l'autre arrêté
        with open(myConfig.pidFile, encoding='ascii') as pidFile:
            owner = pidFile.read().strip()
        if owner == str(os.getpid()):
            os.remove(myConfig.pidFile)
            logging.debug("[DAEMON] PID file removed successfully")
    except FileNotFoundError:
        logging.debug("[DAEMON] PID file does not exist")
    except Exception as e:
        logging.error("[DAEMON] Error removing PID file: %s", e)
    try:
        if my_jeedom_socket is not None:  # arrêt possible avant sa création
            my_jeedom_socket.close()
    except Exception:
        pass
    logging.info("[DAEMON] Shutdown :: Exit %d", exitCode)
    sys.stdout.flush()
    os._exit(exitCode)

# ----------------------------------------------------------------------------

# ***** PROGRAMME PRINCIPAL *****

class PiperLogFilter(logging.Filter):
    """Préfixe les logs de la bibliothèque piper-tts (loggers piper_tts, piper_tts.voice, piper_tts.config…)."""
    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == 'piper_tts' or record.name.startswith('piper_tts.'):
            record.msg = '[PIPER] ' + str(record.msg)
        return True


class PatternRemapFilter(logging.Filter):
    """Remappe le niveau de log des records dont le message contient un pattern configuré."""

    _LEVEL_MAP = {
        'DEBUG':   logging.DEBUG,
        'INFO':    logging.INFO,
        'WARNING': logging.WARNING,
        'ERROR':   logging.ERROR,
    }

    def __init__(self, entries: list) -> None:
        super().__init__()
        self._rules = [
            (e['pattern'], e['level'].upper())
            for e in entries
            if e.get('enabled', True) and e.get('pattern', '').strip()
        ]

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pattern, level in self._rules:
            if pattern in msg:
                if level == 'DROP':
                    return False
                target = self._LEVEL_MAP.get(level)
                if target is not None:
                    record.levelno = target
                    record.levelname = level
                    # Le seuil du logger a été contrôlé avant ce filtre, sur le niveau d'origine : on le réapplique au nouveau niveau,
                    # sinon un message abaissé sous ce seuil resterait affiché (simplement réétiqueté) au lieu d'être masqué
                    return target >= logging.getLogger(record.name).getEffectiveLevel()
                return True
        return True


# Noms secrets, seuls ou en fin de nom composé : password, mqtt_password, accessToken, mqttPass…
_SECRET_NAMES = (r'\w*(?:(?:api|private|secret|access)[_-]?key|token|secret|password|passwd|passphrase|pwd|code_?verifier)'
                 r'|(?:\w*(?:_|(?-i:[a-z](?=P))))?pass')
_NAME = r'\b(?:' + _SECRET_NAMES + ')'
# Les plus courants, noms entiers : pour les écritures avec espaces (« password : abc »), où rien ne distingue un mot de passe d'une phrase
_COMMON_NAME = r'(?<!\[)\b(?:(?:access_?|refresh_?|mcp_?)?token|api[_-]?key|client_?secret|code_?verifier|password|passwd|passphrase|pass|pwd)'
_NOT_SECRET = r"""(?!(?:null|true|false|none)(?:[\s&,;)\]}"'\\]|$))"""
# Valeur sans guillemets, jusqu'à un séparateur ou un guillemet échappé ou non ; une suite de \ est lue d'un bloc (temps linéaire)
_VALUE = r"""(?:[^\s&,}\\"']|\\+(?![\\"']))++"""
# Début d'une URL, ancré en début de mot : sans cela, temps quadratique sur un long texte à points
_SCHEME = r'(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*:(?:\\?/){2}'


class SecretMaskFilter(logging.Filter):
    """Masque les secrets dans tous les logs, ceux du démon comme ceux des bibliothèques tierces (ex : urllib3 loguant l'URL
    complète d'une requête). Filet de sécurité : le démon ne loggue jamais un secret volontairement.
    - Par valeur, les secrets du démon (clés API) : masqués quel que soit le libellé ou le format qui les entoure.
    - Par motif, les secrets que le démon ne connaît pas d'avance, saisis par l'utilisateur dans l'URL d'un média ou une option (NAS,
      flux) : identifiants d'une URL, jeton « Bearer », valeur d'un paramètre ou d'un champ sensible (mêmes règles que
      ttscast::maskSecrets côté PHP)."""

    # Écarte les valeurs vides ou par défaut (ex : 'noKey'), qui masqueraient des mots ordinaires — une vraie clé est bien plus longue
    _MIN_SECRET_LENGTH = 8
    # Règles de masquage par motif, dans l'ordre ; {mask} est remplacé par le masque du filtre
    _PATTERNS = (
        # Identifiants dans une URL, y compris échappée en JSON : l'URL reste lisible (avant la règle des noms, « token:… » pouvant être un identifiant)
        (re.compile('(' + _SCHEME + r''')[^\s/?#"'@:\\]+:[^\s/?#"']*@''', re.IGNORECASE | re.ASCII), r'\1uSeR:{mask}@'),
        (re.compile('(' + _SCHEME + r''')[^\s/?#"':\\]+@''', re.IGNORECASE | re.ASCII), r'\1uSeR@'),
        (re.compile(r'(\bbearer\s+)' + _VALUE, re.IGNORECASE | re.ASCII), r'\1{mask}'),
        # Argument de la ligne de commande du démon
        (re.compile(r'''(--apikey\s+\\*["']?)''' + _VALUE, re.ASCII), r'\1{mask}'),
        # Un nom secret et sa valeur, selon la forme écrite. Chaîne : "password":"abc", 'password' => 'abc', {'password': 'abc'}, ou \"password\":\"abc\" dans un JSON
        # contenu dans un autre. \2 : échappement du guillemet ouvrant ; un \ ou un guillemet de la valeur s'écrit alors \2\2\ suivi de ce
        # caractère. Lue jusqu'au guillemet fermant, ou jusqu'à la fin d'un texte coupé
        (re.compile('(' + _NAME + r'''#?\\*["']?\s*(?::|=>?)\s*(\\*)(["']))(?=\S)(?:\2\2\\[\\"']|(?!\2\3).)++''', re.IGNORECASE | re.ASCII | re.DOTALL), r'\1{mask}'),
        # Nombre : "token":123, remplacé par une chaîne ; ni 0 ni 1 (oui ou non), ni une quantité ("maxToken":4096)
        (re.compile(r'(\b(?!(?:max|min|nb)(?-i:[_A-Z]))(?:' + _SECRET_NAMES + r''')#?(\\*["'])\s*:\s*)''' + _NOT_SECRET
                    + r'(?![01](?![\w.+-]))[\w.+-]+', re.IGNORECASE | re.ASCII), r'\1\2{mask}\2'),
        # Valeur collée, sans guillemets : pwd=abc, token: abc
        (re.compile('(' + _NAME + r'(?:=|:\s+))' + _NOT_SECRET + _VALUE, re.IGNORECASE | re.ASCII), r'\1{mask}'),
        # Autres écritures sans guillemets : password:abc, password : abc, password = abc ; ni « a::token::b », ni « == », ni du code ($x)
        (re.compile('(' + _COMMON_NAME + r'(?:\s*:(?!:)\s*|\s*=(?![=>])\s*))(?!\$)' + _NOT_SECRET + _VALUE, re.IGNORECASE | re.ASCII), r'\1{mask}'),
    )

    def __init__(self, secrets: list, mask: str) -> None:
        super().__init__()
        # Les plus longs d'abord : un secret qui en contient un autre est masqué en entier
        self._secrets = sorted({s for s in secrets if s and len(s) >= self._MIN_SECRET_LENGTH}, key=len, reverse=True)
        self._mask = mask
        self._replacements = [(pattern, replacement.format(mask=mask)) for pattern, replacement in self._PATTERNS]

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, self._mask)
        for pattern, replacement in self._replacements:
            text = pattern.sub(replacement, text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True  # Message mal formé : laissé au handler, qui signale l'erreur de formatage
        redacted = self._redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        if record.exc_info:
            # Le texte de l'exception (ex : l'URL complète d'une erreur requests) n'est produit qu'au formatage, après les filtres :
            # il est généré ici pour être masqué (le Formatter réutilise exc_text s'il est déjà renseigné)
            if not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = self._redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self._redact(record.stack_info)
        return True


def logUncaughtException(excType, excValue, excTraceback):
    """Journalise une exception non interceptée via logging (format habituel, secrets masqués) au lieu de l'écrire brute sur la sortie d'erreur."""
    if issubclass(excType, KeyboardInterrupt):
        sys.__excepthook__(excType, excValue, excTraceback)
        return
    logging.critical('[DAEMON] Exception non interceptée', exc_info=(excType, excValue, excTraceback))


def logUncaughtThreadException(args):
    """Équivalent de logUncaughtException pour les exceptions non interceptées d'un thread."""
    if args.exc_type is SystemExit:
        return
    logging.error('[DAEMON] Exception non interceptée dans le thread %s', args.thread.name if args.thread else '?',
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

# Instanciation de la configuration
myConfig = Config()

# Socket d'écoute des commandes de Jeedom (créé par main, utilisé par Loops.mainLoop et shutdown)
my_jeedom_socket = None


def main():
    """ Démarrage du démon : lecture des arguments, configuration des logs, puis boucle principale.
    Appelé uniquement quand le fichier est lancé par Jeedom (python3 ttscastd.py ...) : un import (tests) ne démarre pas le démon """
    global my_jeedom_socket

    parser = argparse.ArgumentParser(description='TTSCast Daemon for Jeedom plugin')
    parser.add_argument("--loglevel", help="Log Level for the daemon", type=str)
    parser.add_argument("--castloglevel", help="Log Level for Chromecast libraries (pychromecast, zeroconf)", type=str, default='daemon')
    parser.add_argument("--logfiltersenabled", help="Enable log filters", type=str, default='0')
    parser.add_argument("--ipdiscovery", help="Enable IP discovery (in addition to mDNS)", type=str, default='0')
    parser.add_argument("--iphosts", help="Active devices addresses for IP discovery, as JSON {\"uuid\": \"host\", ...}", type=str, default='{}')
    parser.add_argument("--pluginversion", help="Plugin Version", type=str)
    parser.add_argument("--callback", help="Callback", type=str)
    parser.add_argument("--apikey", help="ApiKey", type=str)
    parser.add_argument("--apittskey", help="ApiTTS Key", type=str)
    parser.add_argument("--gcloudapikey", help="Google Cloud TTS ApiKey", type=str)
    parser.add_argument("--gcloudaudioencoding", help="Google Cloud Audio Encoding", type=str, default='MP3')
    parser.add_argument("--voicerssapikey", help="Voice RSS ApiKey", type=str)
    parser.add_argument("--cyclefactor", help="Cycle Factor", type=str)
    parser.add_argument("--ttsweb", help="Jeedom Web Server", type=str)
    parser.add_argument("--ttsdisablecache", help="TTS Disable Cache", type=str)
    parser.add_argument("--appdisableding", help="App Disable Ding Parameter", type=str)
    parser.add_argument("--appconvertsinglequote", help="App Convert Single Quote Parameter", type=str)
    parser.add_argument("--cmdwaittimeout", help="Cmd Wait Timeout Parameter", type=str)
    parser.add_argument("--aimaxtimeout", help="AI Max Timeout Parameter (seconds)", type=str)
    parser.add_argument("--pid", help="Pid file", type=str)
    parser.add_argument("--socketport", help="Port for TTSCast server", type=str)
    parser.add_argument("--aienabled", help="Enable AI", type=str, default='0')
    parser.add_argument("--aidefault", help="AI Use By Default", type=str, default='0')
    parser.add_argument("--aiauthmode", help="AI Auth Mode", type=str, default='noMode')
    parser.add_argument("--aiprojectid", help="AI Project ID", type=str, default='noProjectId')
    parser.add_argument("--aiapikey", help="AI ApiKey", type=str, default='noKey')
    parser.add_argument("--aimodel", help="AI Model", type=str, default='noModel')
    parser.add_argument("--aiusecustomsysprompt", help="Use Custom System Prompt for AI", type=str, default='0')
    parser.add_argument("--aicustomsysprompt", help="Custom System Prompt for AI", type=str, default='NoCustomSysPrompt')
    parser.add_argument("--aidefaulttone", help="Default AI Tone", type=str, default='NoDefaultTone')
    parser.add_argument("--geminittsenabled", help="Enable Gemini TTS engine", type=str, default='0')
    parser.add_argument("--geminittsmodel", help="Gemini TTS Model", type=str, default='noModel')
    parser.add_argument("--geminittsdefault", help="Use Gemini TTS as default engine", type=str, default='0')
    parser.add_argument("--geminittsstyle", help="Default style for Gemini TTS", type=str, default='')
    parser.add_argument("--streamingdefault", help="Enable streaming TTS by default", type=str, default='0')
    parser.add_argument("--pipervoicename", help="Default Piper TTS voice key", type=str, default='')
    parser.add_argument("--piperspeakerid", help="Default Piper TTS speaker ID", type=str, default='0')
    parser.add_argument("--pipersentencesilence", help="Piper TTS silence between sentences (seconds)", type=float, default=None)

    args = parser.parse_args()
    if args.loglevel:
        myConfig.logLevel = args.loglevel
    if args.castloglevel:
        myConfig.castLogLevel = args.castloglevel
    if args.pluginversion:
        myConfig.pluginVersion = args.pluginversion
    if args.callback:
        myConfig.callBack = args.callback
    if args.apikey:
        myConfig.apiKey = args.apikey
    if args.apittskey:
        myConfig.apiTTSKey = args.apittskey
    if args.gcloudapikey:
        myConfig.gCloudApiKey = args.gcloudapikey
    if args.gcloudaudioencoding:
        if args.gcloudaudioencoding == "LINEAR16_48K":
            myConfig.gCloudAudioEncoding = "LINEAR16"
            myConfig.gCloudSampleRate = 48000
        elif args.gcloudaudioencoding == "LINEAR16_24K":
            myConfig.gCloudAudioEncoding = "LINEAR16"
            myConfig.gCloudSampleRate = 24000
        else:
            myConfig.gCloudAudioEncoding = args.gcloudaudioencoding
    if args.voicerssapikey:
        myConfig.apiRSSKey = args.voicerssapikey
    if args.ttsdisablecache:
        if (args.ttsdisablecache == '0'):
            myConfig.ttsDisableCache = False
        else:
            myConfig.ttsDisableCache = True
    if args.appdisableding:
        if (args.appdisableding == '0'):
            myConfig.appDisableDing = False
        else:
            myConfig.appDisableDing = True
    if args.appconvertsinglequote:
        if (args.appconvertsinglequote == '0'):
            myConfig.appConvertSingleQuote = False
        else:
            myConfig.appConvertSingleQuote = True
    if args.aienabled:
        if (args.aienabled == '0'):
            myConfig.aiEnabled = False
        else:
            myConfig.aiEnabled = True
    if args.aidefault:
        if (args.aidefault == '0'):
            myConfig.aiDefault = False
        else:
            myConfig.aiDefault = True
    if args.aiauthmode:
        myConfig.aiAuthMode = args.aiauthmode
    if args.aiprojectid and args.aiprojectid != 'noProjectId':
        myConfig.aiProjectID = args.aiprojectid
    if args.aiapikey and args.aiapikey != 'noKey':
        myConfig.aiApiKey = args.aiapikey
    if args.aimodel and args.aimodel != 'noModel':
        myConfig.aiModel = args.aimodel
    if args.aidefaulttone and args.aidefaulttone != 'NoDefaultTone':
        myConfig.aiDefaultTone = args.aidefaulttone
    if args.aiusecustomsysprompt:
        if (args.aiusecustomsysprompt == '0'):
            myConfig.aiUseCustomSysPrompt = False
        else:
            myConfig.aiUseCustomSysPrompt = True
    if args.aicustomsysprompt and args.aicustomsysprompt != 'NoCustomSysPrompt':
        myConfig.aiCustomSysPrompt = args.aicustomsysprompt
    if args.geminittsenabled:
        myConfig.geminiTTSEnabled = args.geminittsenabled != '0'
    if args.geminittsmodel and args.geminittsmodel != 'noModel':
        myConfig.geminiTTSModel = args.geminittsmodel
    if args.geminittsdefault:
        myConfig.geminiTTSDefault = args.geminittsdefault != '0'
    if args.geminittsstyle is not None:
        myConfig.geminiTTSStyle = args.geminittsstyle
    if args.streamingdefault:
        myConfig.streamingDefault = args.streamingdefault != '0'
    if args.pipervoicename and args.pipervoicename != '':
        myConfig.piperVoiceName = args.pipervoicename
    if args.piperspeakerid:
        myConfig.piperSpeakerId = int(args.piperspeakerid)
    if args.pipersentencesilence is not None:
        myConfig.piperSentenceSilence = args.pipersentencesilence
    if args.cmdwaittimeout:
        myConfig.cmdWaitTimeout = int(args.cmdwaittimeout)
    if args.aimaxtimeout:
        myConfig.aiMaxTimeout = int(args.aimaxtimeout)
    if args.pid:
        myConfig.pidFile = args.pid
    if args.cyclefactor:
        myConfig.cycleFactor = float(args.cyclefactor)
    if args.socketport:
        myConfig.socketPort = int(args.socketport)
    if args.ipdiscovery:
        myConfig.ipDiscoveryEnabled = args.ipdiscovery != '0'
    if args.ttsweb:
        # Normalize base URL once for all paths (supports Jeedom in subdirectories)
        ttsweb_base_url = args.ttsweb.rstrip('/')
        myConfig.ttsWebSrvCache = f'{ttsweb_base_url}/plugins/ttscast/core/php/ttscast.audio.proxy.php?type=tts&file='
        myConfig.ttsWebSrvMediaProxy = f'{ttsweb_base_url}/plugins/ttscast/core/php/ttscast.audio.proxy.php'
        myConfig.ttsWebSrvImages = f'{ttsweb_base_url}/plugins/ttscast/data/images/'
        myConfig.ttsWebSrvJeeTTS = f'{ttsweb_base_url}/core/api/'

    jeedom_utils.set_log_level(myConfig.logLevel)

    # Installé avant toute ligne de log, toujours actif (indépendant des filtres de logs configurables)
    _secret_filter = SecretMaskFilter([myConfig.apiKey, myConfig.apiTTSKey, myConfig.apiRSSKey, myConfig.aiApiKey], myConfig.secretMask)
    for _h in logging.root.handlers:
        _h.addFilter(_secret_filter)
    # Exceptions non interceptées (thread principal et threads) : via logging, pour passer par le filtre des secrets
    sys.excepthook = logUncaughtException
    threading.excepthook = logUncaughtThreadException

    if myConfig.castLogLevel != 'daemon':
        _cast_level = jeedom_utils.convert_log_level(myConfig.castLogLevel)
        logging.getLogger('pychromecast').setLevel(_cast_level)
        logging.getLogger('zeroconf').setLevel(_cast_level)

    _piper_filter = PiperLogFilter()
    for _h in logging.root.handlers:
        _h.addFilter(_piper_filter)

    if args.logfiltersenabled:
        myConfig.logFiltersEnabled = args.logfiltersenabled != '0'

    if myConfig.logFiltersEnabled:
        try:
            with open(myConfig.logFiltersFilePath, 'r', encoding='utf-8') as _f:
                myConfig.logFilters = json.load(_f)
        except FileNotFoundError:
            logging.warning('[DAEMON][LOGFILTERS] Fichier introuvable : %s', myConfig.logFiltersFilePath)
        except Exception as _e:
            logging.warning('[DAEMON][LOGFILTERS] Erreur lecture filtres : %s', _e)

    if myConfig.logFiltersEnabled and myConfig.logFilters:
        _remap_filter = PatternRemapFilter(myConfig.logFilters)
        for _handler in logging.root.handlers:
            _handler.addFilter(_remap_filter)
        _active_count = sum(1 for r in myConfig.logFilters if r.get('enabled', True))
        logging.info('[DAEMON][LOGFILTERS] %d filtre(s) actif(s) sur %d', _active_count, len(myConfig.logFilters))

    # Découverte par IP : adresses des équipements actifs transmises au lancement, pour être interrogées dès la création du navigateur
    if myConfig.ipDiscoveryEnabled and args.iphosts:
        try:
            _ipHosts = json.loads(args.iphosts)
            if not isinstance(_ipHosts, dict):
                raise ValueError('objet JSON attendu')
        except ValueError as _e:  # json.JSONDecodeError hérite de ValueError
            logging.error('[DAEMON][IPDISCOVERY] Liste des adresses illisible (ignorée) :: %s :: %s', _e, args.iphosts)
            _ipHosts = {}
        for _entryUUID, _entryHost in _ipHosts.items():
            try:
                myCast.setIpHost(UUID(str(_entryUUID)), str(_entryHost))
            except ValueError:
                logging.warning('[DAEMON][IPDISCOVERY] Entrée ignorée (UUID invalide) :: %s : %s', _entryUUID, _entryHost)

    if myConfig.cycleFactor == 0:
        myConfig.cycleMain = 2.0
        myConfig.cycleComm = 0.5
        myConfig.cycleEvent = 0.5
    elif myConfig.cycleFactor < 0.5:
        myConfig.cycleMain = 1.0
        myConfig.cycleComm = 0.25
        myConfig.cycleEvent = float(myConfig.cycleEvent * myConfig.cycleFactor)
    else:
        myConfig.cycleMain = float(myConfig.cycleMain * myConfig.cycleFactor)
        myConfig.cycleComm = float(myConfig.cycleComm * myConfig.cycleFactor)
        myConfig.cycleEvent = float(myConfig.cycleEvent * myConfig.cycleFactor)

    logging.info('[DAEMON][MAIN] Start Daemon')
    logging.info('[DAEMON][MAIN] Plugin Version: %s', myConfig.pluginVersion)
    logging.info('[DAEMON][MAIN] Python Version: %s', sys.version)
    logging.info('[DAEMON][MAIN] Log level: %s', myConfig.logLevel)
    logging.info('[DAEMON][MAIN] Cast log level: %s', myConfig.castLogLevel)
    logging.info('[DAEMON][MAIN] Log filters enabled: %s | rules: %d', myConfig.logFiltersEnabled, len(myConfig.logFilters))
    logging.info('[DAEMON][MAIN] IP discovery enabled: %s | hosts: %s', myConfig.ipDiscoveryEnabled, ', '.join(myCast.ipHostsList()) or '(aucun)')
    logging.info('[DAEMON][MAIN] Socket port: %s', myConfig.socketPort)
    logging.info('[DAEMON][MAIN] Socket host: %s', myConfig.socketHost)
    logging.info('[DAEMON][MAIN] CycleFactor: %s', myConfig.cycleFactor)

    if myConfig.cycleFactor == 0:
        logging.warning('[DAEMON][MAIN][CYCLE] CycleFactor à 0 => Main à 2.0 / Comm à 0.5 / Event à 0.5')
    elif myConfig.cycleFactor < 0.5:
        logging.warning('[DAEMON][MAIN][CYCLE] CycleFactor < 0.5 => Main à 1.0 / Comm à 0.25')

    logging.info('[DAEMON][MAIN] CycleMain: %s', myConfig.cycleMain)
    logging.info('[DAEMON][MAIN] CycleComm: %s', myConfig.cycleComm)
    logging.info('[DAEMON][MAIN] CycleEvent: %s', myConfig.cycleEvent)
    logging.info('[DAEMON][MAIN] PID file: %s', myConfig.pidFile)
    logging.info('[DAEMON][MAIN] ApiKey: %s', myConfig.secretMask if myConfig.apiKey else "N/A")
    logging.info('[DAEMON][MAIN] ApiTTSKey: %s', myConfig.secretMask if myConfig.apiTTSKey else "N/A")
    logging.info('[DAEMON][MAIN] Google Cloud ApiKey: %s', myConfig.gCloudApiKey)
    logging.info('[DAEMON][MAIN] Google Cloud Audio Encoding: %s', myConfig.gCloudAudioEncoding)
    logging.info('[DAEMON][MAIN] Google Cloud Sample Rate (Linear16 only): %s', myConfig.gCloudSampleRate)
    logging.info('[DAEMON][MAIN] VoiceRSS ApiKey: %s', myConfig.secretMask if myConfig.apiRSSKey else "N/A")
    logging.info('[DAEMON][MAIN] TTS Disable Cache: %s', str(myConfig.ttsDisableCache))
    logging.info('[DAEMON][MAIN] App Disable Ding: %s', str(myConfig.appDisableDing))
    logging.info('[DAEMON][MAIN] App Convert Single Quote: %s', str(myConfig.appConvertSingleQuote))
    logging.info('[DAEMON][MAIN] AI Enabled: %s', str(myConfig.aiEnabled))
    logging.info('[DAEMON][MAIN] AI Default: %s', str(myConfig.aiDefault))
    logging.info('[DAEMON][MAIN] AI Auth Mode: %s', myConfig.aiAuthMode)
    logging.info('[DAEMON][MAIN] AI Project ID: %s', myConfig.aiProjectID)
    logging.info('[DAEMON][MAIN] AI ApiKey: %s', myConfig.secretMask if myConfig.aiApiKey else "N/A")
    logging.info('[DAEMON][MAIN] AI Model: %s', myConfig.aiModel)
    logging.info('[DAEMON][MAIN] AI Use Custom System Prompt: %s', str(myConfig.aiUseCustomSysPrompt))
    logging.info('[DAEMON][MAIN] AI Custom System Prompt: %s', myConfig.aiCustomSysPrompt)
    logging.info('[DAEMON][MAIN] AI Default Tone: %s', myConfig.aiDefaultTone)
    logging.info('[DAEMON][MAIN] Gemini TTS Enabled: %s', str(myConfig.geminiTTSEnabled))
    logging.info('[DAEMON][MAIN] Gemini TTS Model: %s', myConfig.geminiTTSModel)
    logging.info('[DAEMON][MAIN] Gemini TTS Default: %s', str(myConfig.geminiTTSDefault))
    logging.info('[DAEMON][MAIN] Gemini TTS Style: %s', myConfig.geminiTTSStyle if myConfig.geminiTTSStyle else 'N/A')
    logging.info('[DAEMON][MAIN] Gemini TTS Streaming Default: %s', str(myConfig.streamingDefault))
    if myConfig.cmdWaitTimeout < myConfig.cmdWaitTimeoutMin:
        logging.warning('[DAEMON][MAIN] Timeout sans progression trop court (%ss) : %ss appliqués', myConfig.cmdWaitTimeout, myConfig.cmdWaitTimeoutMin)
        myConfig.cmdWaitTimeout = myConfig.cmdWaitTimeoutMin
    logging.info('[DAEMON][MAIN] Cmd Wait Timeout: %s', str(myConfig.cmdWaitTimeout))
    logging.info('[DAEMON][MAIN] AI Timeout: %s s (max: %s s)', str(myConfig.aiBaseTimeout), str(myConfig.aiMaxTimeout))
    logging.info('[DAEMON][MAIN] Piper TTS Voice: %s', myConfig.piperVoiceName if myConfig.piperVoiceName else 'N/A')
    logging.info('[DAEMON][MAIN] Piper TTS Speaker ID: %s', str(myConfig.piperSpeakerId))
    logging.info('[DAEMON][MAIN] Piper TTS Sentence Silence: %s s', str(myConfig.piperSentenceSilence))
    logging.info('[DAEMON][MAIN] Piper TTS Available: %s', str(_PIPER_AVAILABLE))
    logging.info('[DAEMON][MAIN] CallBack: %s', myConfig.callBack)
    logging.info('[DAEMON][MAIN] Jeedom WebSrvCache: %s', myConfig.ttsWebSrvCache)
    logging.info('[DAEMON][MAIN] Jeedom WebSrvMediaProxy: %s', myConfig.ttsWebSrvMediaProxy)
    logging.info('[DAEMON][MAIN] Jeedom WebSrvImages: %s', myConfig.ttsWebSrvImages)
    logging.info('[DAEMON][MAIN] Jeedom WebSrvJeeTTS: %s', myConfig.ttsWebSrvJeeTTS)

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)

    try:
        # Ordre commun aux démons des plugins : port ouvert (déjà pris : exception), Jeedom vérifié, fichier PID écrit (Jeedom voit alors le
        # démon démarré), puis démarrage annoncé par la boucle principale
        my_jeedom_socket = jeedom_socket(port=myConfig.socketPort, address=myConfig.socketHost)
        jeedom_socket_handler.expected_apikey = myConfig.apiKey
        jeedom_socket_handler.sync_command_handlers['aiReformat'] = TTSCast.handleAiReformat
        jeedom_socket_handler.sync_command_handlers['getDefaultPrompt'] = TTSCast.handleGetDefaultPrompt
        my_jeedom_socket.open()
        Comm.sendToJeedom = jeedom_com(apikey=myConfig.apiKey, url=myConfig.callBack, cycle=myConfig.cycleComm)  # type: ignore
        if not Comm.sendToJeedom.test():  # type: ignore
            logging.error('[DAEMON][JEEDOMCOM] sendToJeedom :: Network communication ERROR (Daemon to Jeedom)')
            shutdown(1)
        logging.info('[DAEMON][JEEDOMCOM] sendToJeedom :: Network communication OK (Daemon to Jeedom)')
        jeedom_utils.write_pid(str(myConfig.pidFile))
        Loops.mainLoop(myConfig.cycleMain)  # type: ignore
    except Exception as e:
        logging.error('[DAEMON][MAIN] Fatal error: %s', e)
        logging.info(traceback.format_exc())
        shutdown(1)


if __name__ == '__main__':
    main()
