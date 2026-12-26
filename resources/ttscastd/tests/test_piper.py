""" Piper TTS : filtre des logs de la bibliothèque, locuteur (option "speaker"), configuration de synthèse, nom du fichier en cache.
La bibliothèque piper-tts n'est pas nécessaire : la voix et la configuration de synthèse sont simulées. """

import io
import json
import logging
import os
import tempfile
import types as pytypes
import unittest
import wave
from unittest import mock

import ttscastd
from ttscastd import PiperLogFilter, PiperModelManager, TTSCast, myConfig

CATALOG = {
    'fr_FR-upmc-medium': {'num_speakers': 2},
    'fr_FR-siwis-medium': {'num_speakers': 1},
}


def logRecord(name):
    return logging.LogRecord(name, logging.INFO, __file__, 1, 'message', None, None)


class PiperLogFilterTest(unittest.TestCase):
    """ Seuls les loggers de la bibliothèque (piper_tts et ses sous-loggers) sont préfixés """

    def test_libraryLoggersPrefixed(self):
        for name in ('piper_tts', 'piper_tts.voice', 'piper_tts.phoneme_ids'):
            record = logRecord(name)
            self.assertTrue(PiperLogFilter().filter(record))
            self.assertEqual(record.msg, '[PIPER] message', name)

    def test_otherLoggersUntouched(self):
        for name in ('piper', 'pipertts', 'piper_ttsx', 'root'):
            record = logRecord(name)
            self.assertTrue(PiperLogFilter().filter(record))
            self.assertEqual(record.msg, 'message', name)


class ResolvePiperSpeakerTest(unittest.TestCase):
    """ Option "speaker" : un locuteur de la voix, sinon ignorée (warning) au profit du locuteur par défaut de la voix :
    l'ID Locuteur de la configuration pour la voix de la configuration, le premier locuteur (0) pour une autre voix """

    def setUp(self):
        patchers = (
            mock.patch.object(PiperModelManager, '_catalog', CATALOG),
            mock.patch.object(myConfig, 'piperVoiceName', 'fr_FR-upmc-medium'),
            mock.patch.object(myConfig, 'piperSpeakerId', 1),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def resolve(self, requested, voiceKey='fr_FR-upmc-medium'):
        return TTSCast.resolvePiperSpeaker(requested, voiceKey, '[TEST]')

    def test_noOptionUsesConfiguration(self):
        self.assertEqual(self.resolve(None), 1)

    def test_validOption(self):
        for requested, expected in ((0, 0), (1, 1), ('1', 1), (' 0 ', 0)):
            self.assertEqual(self.resolve(requested), expected, repr(requested))

    def test_invalidOptionIgnored(self):
        for requested in (2, -1, 'pierre', True, 1.5, '1.0', '²', ''):
            with self.assertLogs(level='WARNING') as logs:
                self.assertEqual(self.resolve(requested), 1, repr(requested))
            self.assertIn('Option "speaker" ignorée', logs.output[0])
            self.assertIn('(0 à 1)', logs.output[0])
            self.assertIn('Locuteur par défaut utilisé : 1', logs.output[0])

    def test_otherVoiceUsesFirstSpeaker(self):
        """ Voix demandée par l'option "voice" : l'ID Locuteur de la configuration (celui de sa voix) n'est pas repris """
        with mock.patch.object(myConfig, 'piperVoiceName', 'fr_FR-mls-medium'), mock.patch.object(myConfig, 'piperSpeakerId', 50):
            self.assertEqual(self.resolve(None), 0)
            self.assertEqual(self.resolve(1), 1)
            with self.assertLogs(level='WARNING') as logs:
                self.assertEqual(self.resolve(5), 0)
            self.assertIn('Locuteur par défaut utilisé : 0', logs.output[0])

    def test_singleSpeakerVoice(self):
        self.assertEqual(self.resolve(0, 'fr_FR-siwis-medium'), 0)
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.resolve(1, 'fr_FR-siwis-medium'), 0)
        self.assertIn('(un seul locuteur : 0)', logs.output[0])

    def test_voiceMissingFromCatalog(self):
        """ Nombre de locuteurs inconnu : tout numéro positif ou nul est accepté """
        self.assertEqual(self.resolve(7, 'xx_XX-inconnue-medium'), 7)
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.resolve(-1, 'xx_XX-inconnue-medium'), 0)
        self.assertNotIn('(0 à', logs.output[0])


class FakePiperVoice:
    """ Voix Piper simulée : synthesize_wav règle le format et écrit une seconde de silence, en mémorisant la configuration reçue """

    def __init__(self):
        self.config = pytypes.SimpleNamespace(sample_rate=22050)
        self.synConfigs = []

    def synthesize_wav(self, text, wavFile, syn_config=None):
        self.synConfigs.append(syn_config)
        wavFile.setframerate(self.config.sample_rate)
        wavFile.setsampwidth(2)
        wavFile.setnchannels(1)
        wavFile.writeframes(b'\x00\x00' * self.config.sample_rate)


class PiperTTSTest(unittest.TestCase):
    """ piperTTS : locuteur toujours transmis (0 = premier locuteur) et pause de la configuration, WAV complet renvoyé """

    def setUp(self):
        self.voice = FakePiperVoice()
        patchers = (
            mock.patch.object(ttscastd, '_PIPER_AVAILABLE', True),
            mock.patch.object(ttscastd, 'PiperVoice', mock.Mock(load=mock.Mock(return_value=self.voice))),
            mock.patch.object(ttscastd, 'SynthesisConfig', lambda **kwargs: pytypes.SimpleNamespace(**kwargs)),
            mock.patch.object(PiperModelManager, 'ensureModel', return_value=('voix.onnx', 'voix.onnx.json')),
            mock.patch.object(myConfig, 'piperVoiceCache', {'key': None, 'model': None}),
            mock.patch.object(myConfig, 'piperSentenceSilence', 0.3),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_speakerZeroAndSilencePassed(self):
        audio = TTSCast.piperTTS('Bonjour. Bonsoir.', 'fr_FR-upmc-medium', 0)
        synConfig = self.voice.synConfigs[-1]
        self.assertEqual(synConfig.speaker_id, 0, 'locuteur 0 transmis tel quel, pas remplacé par le locuteur par défaut de la voix')
        self.assertEqual(synConfig.sentence_silence, 0.3)
        with wave.open(io.BytesIO(audio), 'rb') as wav:
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()), (1, 2, 22050, 22050))

    def test_speakerPassed(self):
        TTSCast.piperTTS('Bonjour.', 'fr_FR-upmc-medium', 1)
        self.assertEqual(self.voice.synConfigs[-1].speaker_id, 1)


class PiperCacheNameTest(unittest.TestCase):
    """ Nom du fichier en cache : la pause et le locuteur réellement utilisé en font partie """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.piperTTS = mock.Mock(return_value=b'RIFF-audio')
        self.cast = mock.Mock(return_value=True)
        patchers = (
            mock.patch.object(myConfig, 'ttsCacheFolderTmp', os.path.join(tmp.name, 'cache')),
            mock.patch.object(myConfig, 'ttsCacheFolderWeb', os.path.join(tmp.name, 'web')),
            mock.patch.object(myConfig, 'ttsWebSrvCache', 'http://jeedom/cache?file='),
            mock.patch.object(myConfig, 'ttsDisableCache', False),
            mock.patch.object(myConfig, 'geminiTTSDefault', False),
            mock.patch.object(myConfig, 'aiEnabled', False),
            mock.patch.object(myConfig, 'streamingDefault', False),
            mock.patch.object(myConfig, 'piperVoiceName', 'fr_FR-upmc-medium'),
            mock.patch.object(myConfig, 'piperSpeakerId', 0),
            mock.patch.object(myConfig, 'piperSentenceSilence', 0.2),
            mock.patch.object(PiperModelManager, '_catalog', CATALOG),
            mock.patch.object(TTSCast, 'piperTTS', self.piperTTS),
            mock.patch.object(TTSCast, 'castToGoogleHome', self.cast),
            mock.patch.object(TTSCast, '_sendTTSResult'),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def notificationUrl(self, options=None):
        TTSCast.getTTS('Bonjour. Bonsoir.', 'uuid', 'voix', 'voix', 'Achird', 'fr-FR', 'pipertts', '', '1.0', '0', options)
        return self.cast.call_args.kwargs['urltoplay']

    def pageTestUrl(self):
        TTSCast.generateTestTTS('Bonjour. Bonsoir.', 'Salon', 'voix', 'voix', 'Achird', '', 'fr-FR', 'pipertts', '')
        return self.cast.call_args.args[0]

    def test_silenceInNotificationCacheName(self):
        first = self.notificationUrl()
        self.assertEqual(self.notificationUrl(), first, 'même pause : fichier en cache réutilisé')
        self.assertEqual(self.piperTTS.call_count, 1)
        with mock.patch.object(myConfig, 'piperSentenceSilence', 0.5):
            self.assertNotEqual(self.notificationUrl(), first)
        self.assertEqual(self.piperTTS.call_count, 2)

    def test_silenceInTestCacheName(self):
        first = self.pageTestUrl()
        with mock.patch.object(myConfig, 'piperSentenceSilence', 0.5):
            self.assertNotEqual(self.pageTestUrl(), first)

    def test_speakerOptionInCacheName(self):
        default = self.notificationUrl()
        self.assertNotEqual(self.notificationUrl('"speaker": 1'), default)
        self.assertEqual(self.piperTTS.call_args.args[2], 1)

    def test_voiceOptionUsesFirstSpeaker(self):
        """ Option "voice" sans "speaker" : premier locuteur de cette voix, pas l'ID Locuteur de la configuration """
        with mock.patch.object(myConfig, 'piperSpeakerId', 1):
            self.notificationUrl('"voice": "fr_FR-siwis-medium"')
            self.assertEqual(self.piperTTS.call_args.args[1:], ('fr_FR-siwis-medium', 0))
            self.notificationUrl()
            self.assertEqual(self.piperTTS.call_args.args[1:], ('fr_FR-upmc-medium', 1))

    def test_invalidSpeakerOptionUsesConfiguration(self):
        default = self.notificationUrl()
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.notificationUrl('"speaker": 5'), default, 'option ignorée : même fichier que sans option')
        self.assertEqual(self.piperTTS.call_count, 1)


class ModelDownloadTest(unittest.TestCase):
    """ Téléchargement d'une voix : un fichier dont la taille n'est pas celle du catalogue (vide, incomplet) est refusé, jamais
    enregistré comme une voix valide ; il est donc retéléchargé à la demande suivante. Serveur simulé. """

    KEY = 'fr_FR-test-medium'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.bodies = {'.onnx': b'modele', '.onnx.json': b'{}'}
        files = {f'fr/{self.KEY}{suffix}': {'size_bytes': len(body)} for suffix, body in self.bodies.items()}
        self.files = files
        for patcher in (
            mock.patch.object(PiperModelManager, '_catalog', {self.KEY: {'files': files}}),
            mock.patch.object(ttscastd.requests, 'get', side_effect=self.answer),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def answer(self, url, **options):
        body = self.bodies['.onnx.json' if url.endswith('.json') else '.onnx']
        response = mock.MagicMock()
        response.__enter__.return_value.iter_content.return_value = [body] if body else []
        return response

    def ensure(self):
        return PiperModelManager.ensureModel(self.KEY, self.folder, 'catalog.json')

    def downloadFromPage(self):
        PiperModelManager.downloadModelWithProgress(self.KEY, self.folder, 'catalog.json', self.folder)
        with open(os.path.join(self.folder, f'piper_download_{self.KEY}.json'), encoding='utf-8') as f:
            return json.load(f)

    def models(self):
        return sorted(name for name in os.listdir(self.folder) if name.startswith(self.KEY))

    def test_completeFilesAreKept(self):
        self.assertEqual(self.ensure(), tuple(os.path.join(self.folder, self.KEY + suffix) for suffix in self.bodies))
        self.assertEqual(self.models(), [f'{self.KEY}.onnx', f'{self.KEY}.onnx.json'])

    def test_wrongSizeIsRefusedThenDownloadedAgain(self):
        for body in (b'', b'mod'):
            with self.subTest(body=body):
                self.bodies['.onnx'] = body
                with self.assertRaisesRegex(RuntimeError, f'{len(body)} octets reçus, 6 attendus'):
                    self.ensure()
                self.assertEqual(self.models(), [])
        self.bodies['.onnx'] = b'modele'
        self.ensure()
        self.assertEqual(self.models(), [f'{self.KEY}.onnx', f'{self.KEY}.onnx.json'])

    def test_sizeMissingFromTheCatalog(self):
        self.files[f'fr/{self.KEY}.onnx'].clear()
        self.ensure()
        for name in self.models():
            os.remove(os.path.join(self.folder, name))
        self.bodies['.onnx'] = b''
        with self.assertRaisesRegex(RuntimeError, '0 octets reçus'):
            self.ensure()

    def test_downloadFromThePage(self):
        self.bodies['.onnx'] = b''
        progress = self.downloadFromPage()
        self.assertEqual(progress['status'], 'error')
        self.assertIn('0 octets reçus, 6 attendus', progress['message'])
        self.assertEqual(self.models(), [])
        self.bodies['.onnx'] = b'modele'
        self.assertEqual(self.downloadFromPage()['status'], 'done')
        self.assertEqual(self.models(), [f'{self.KEY}.onnx', f'{self.KEY}.onnx.json'])


if __name__ == '__main__':
    unittest.main()
