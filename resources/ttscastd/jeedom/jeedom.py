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
#

import json
import secrets
import logging
# import threading
from threading import Thread
import requests
# import datetime
import time
from collections.abc import Mapping
import os
from queue import Queue
import socketserver
from socketserver import (TCPServer, StreamRequestHandler)
import traceback
import unicodedata

# ------------------------------------------------------------------------------

class jeedom_com():
	def __init__(self, apikey='', url='', cycle=0.5, retry=3):
		self._apikey = apikey
		self._url = url
		self._cycle = cycle
		self._retry = retry
		self._changes = {}
		if self._cycle > 0 :
			Thread(target=self.__thread_changes_async, daemon=True).start()
		logging.info('[DAEMON][COM] Init request module v%s', requests.__version__)

	def __thread_changes_async(self):
		if self._cycle <= 0:
			return
		logging.info('[DAEMON][COM] Start thread changes async')
		while True:
			try:
				time.sleep(self._cycle)
				if len(self._changes) == 0:
					continue
				changes = self._changes
				self._changes = {}
				self.__post_change(changes)
				logging.debug('[DAEMON][COM] Send to jeedom: %s', changes)
			except Exception as error:
				logging.error('[DAEMON][COM] Critical error on __thread_changes_async :: %s', error)

	def add_changes(self, key: str, value):
		if key.find('::') != -1:
			tmp_changes = {}
			changes = value
			for k in reversed(key.split('::')):
				if k not in tmp_changes:
					tmp_changes[k] = {}
				tmp_changes[k] = changes
				changes = tmp_changes
				tmp_changes = {}
			if self._cycle <= 0:
				self.send_change_immediate(changes)
			else:
				self.merge_dict(self._changes, changes)
		else:
			if self._cycle <= 0:
				self.send_change_immediate({key: value})
			else:
				self._changes[key] = value

	def send_change_immediate(self, change):
		Thread(target=self.__post_change, args=(change,)).start()

	def __post_change(self, change):
		logging.debug('[DAEMON][COM] Send to jeedom : %s', change)
		for i in range(self._retry):
			try:
				r = requests.post(self._url, json=change, headers={'X-Api-Key': self._apikey}, timeout=(0.5, 120), verify=False)
				if r.status_code == requests.codes.ok:
					return True
				else:
					logging.warning('[DAEMON][COM] Error on send request to jeedom, return code %s', r.status_code)
			except Exception as error:
				logging.error('[DAEMON][COM] Error on send request to jeedom "%s" retry : %i/%i', error, i, self._retry)
			time.sleep(0.5)
		return False

	def set_change(self, changes):
		self._changes = changes

	def get_change(self):
		return self._changes

	def merge_dict(self, d1, d2):
		for k, v2 in d2.items():
			v1 = d1.get(k)  # returns None if v1 has no value for this key
			if isinstance(v1, Mapping) and isinstance(v2, Mapping):
				self.merge_dict(v1, v2)
			else:
				d1[k] = v2

	def test(self):
		try:
			response = requests.post(self._url, json={'test': 1}, headers={'X-Api-Key': self._apikey}, timeout=10, verify=False)
			if response.status_code != requests.codes.ok:
				logging.error('[DAEMON][COM][TEST] Callback error "%s" :: %s. Please check your network configuration page', response.status_code, response.text)
				return False
		except Exception as error:
			logging.error('[DAEMON][COM][TEST] Callback result as a unknown error :: %s. Please check your network configuration page', error)
			return False
		return True

# ------------------------------------------------------------------------------

class jeedom_utils():
	
	@staticmethod
	def convert_log_level(level='error'):
		LEVELS = {'debug': logging.DEBUG, 'info': logging.INFO, 'notice': logging.WARNING, 'warning': logging.WARNING, 'error': logging.ERROR, 'critical': logging.CRITICAL, 'none': logging.CRITICAL}
		return LEVELS.get(level, logging.CRITICAL)

	@staticmethod
	def set_log_level(level='error'):
		FORMAT = '[%(asctime)-15s][%(levelname)s] : %(message)s'
		logging.basicConfig(level=jeedom_utils.convert_log_level(level), format=FORMAT, datefmt="%Y-%m-%d %H:%M:%S")

	@staticmethod
	def stripped(str):
		return "".join([i for i in str if ord(i) in range(32, 127)])

	@staticmethod
	def ByteToHex(byteStr):
		return byteStr.hex()

	@staticmethod
	def dec2bin(x, width=8):
		return ''.join(str((x >> i) & 1) for i in range(width - 1, -1, -1))

	@staticmethod
	def dec2hex(dec):
		if dec is None:
			return '0x00'
		return "0x{:02X}".format(dec)

	@staticmethod
	def testBit(int_type, offset):
		mask = 1 << offset
		return (int_type & mask)

	@staticmethod
	def clearBit(int_type, offset):
		mask = ~(1 << offset)
		return (int_type & mask)

	@staticmethod
	def split_len(seq, length):
		return [seq[i:i + length] for i in range(0, len(seq), length)]

	@staticmethod
	def write_pid(path):
		pid = str(os.getpid())
		logging.debug("[DAEMON][UTILS] Writing PID %s to %s", pid, path)
		# En une fois : Jeedom ne lit jamais un fichier incomplet
		temporary = '%s.%s' % (path, pid)
		with open(temporary, 'w', encoding='ascii') as file:
			file.write("%s\n" % pid)
		os.replace(temporary, path)

	@staticmethod
	def remove_accents(input_str):
		nkfd_form = unicodedata.normalize('NFKD', str(input_str))
		return u"".join([c for c in nkfd_form if not unicodedata.combining(c)])

	@staticmethod
	def printHex(hex):
		return ' '.join([hex[i:i + 2] for i in range(0, len(hex), 2)])

# ------------------------------------------------------------------------------

JEEDOM_SOCKET_MESSAGE = Queue()

class jeedom_socket_handler(StreamRequestHandler):
	# Commandes synchrones (request/response) : {cmd_name: callable(message) -> dict}
	sync_command_handlers = {}
	# Apikey attendue — à initialiser depuis le démon : jeedom_socket_handler.expected_apikey = myConfig.apiKey
	expected_apikey = ''
	# Délai de lecture d'un message (secondes) : les connexions sont lues une à une, une connexion muette retarde les suivantes
	timeout = 5

	def setup(self):
		super().setup()
		self.answeredInThread = False  # True : la connexion est fermée par le thread de la commande synchrone

	def handle(self):
		logging.debug("[DAEMON][HANDLER] Client connected to [%s:%d]", self.client_address[0], self.client_address[1])
		try:
			lg = self.rfile.readline()
		except OSError as error:
			logging.warning("[DAEMON][HANDLER] Message non reçu de [%s:%d], connexion fermée :: %s", self.client_address[0], self.client_address[1], error)
			return

		try:
			msg = json.loads(lg.strip())
			# The apikey is masked by SecretMaskFilter (ttscastd.py). Écrit en texte, pas en octets : leur affichage (b'…') double les \, et la fin d'un
			# mot de passe contenant un guillemet ne serait plus masquée
			logging.debug("[DAEMON][HANDLER] Message read from socket :: %s", json.dumps(msg))
		except Exception as error:
			logging.error("[DAEMON][HANDLER] JSON Exception :: %s", error)
			logging.debug("[DAEMON][HANDLER] Message read from socket :: %s", lg.strip().decode('utf-8', 'replace'))
			logging.debug("[DAEMON][HANDLER] Client disconnected from [%s:%d]", self.client_address[0], self.client_address[1])
			return
		if not isinstance(msg, dict):
			logging.error("[DAEMON][HANDLER] Message ignoré : objet JSON attendu")
			return

		# Commande synchrone : réponse écrite sur la connexion par un thread, les connexions suivantes sont lues sans l'attendre
		cmd = msg.get('cmd', '')
		if cmd in jeedom_socket_handler.sync_command_handlers:
			# Octets : avec du texte, compare_digest lève une erreur sur un caractère accentué au lieu de refuser
			if not secrets.compare_digest(str(msg.get('apikey', '')).encode(), jeedom_socket_handler.expected_apikey.encode()):
				logging.error("[DAEMON][HANDLER] Invalid apikey in sync command — rejected")
				return
			try:
				Thread(target=self.server.answerSync, args=(self.request, self.client_address, jeedom_socket_handler.sync_command_handlers[cmd], msg)).start()
				self.answeredInThread = True
			except Exception as error:
				logging.error("[DAEMON][HANDLER] Commande synchrone \"%s\" non traitée (thread non démarré) :: %s", cmd, error)
			return

		JEEDOM_SOCKET_MESSAGE.put(lg)
		logging.debug("[DAEMON][HANDLER] Client disconnected from [%s:%d]", self.client_address[0], self.client_address[1])

class jeedom_socket_server(TCPServer):
	""" Connexions lues une à une, dans leur ordre d'arrivée : les commandes envoyées coup sur coup par Jeedom sont déposées
	dans JEEDOM_SOCKET_MESSAGE dans l'ordre d'envoi. Seules les commandes synchrones sont traitées dans un thread """
	allow_reuse_address = True
	request_queue_size = 64  # connexions en attente de lecture (rafale de commandes de plusieurs scénarios)

	def process_request(self, request, client_address):
		handler = self.RequestHandlerClass(request, client_address, self)
		if not handler.answeredInThread:
			self.shutdown_request(request)

	def answerSync(self, request, client_address, handlerFn, message):
		""" Thread d'une commande synchrone : calcule la réponse, l'écrit sur la connexion puis la ferme """
		try:
			response = handlerFn(message)
			request.sendall(json.dumps(response).encode('utf-8'))
		except Exception as error:
			logging.error("[DAEMON][HANDLER] Sync handler error :: %s", error)
		finally:
			self.shutdown_request(request)
			logging.debug("[DAEMON][HANDLER] Client disconnected from [%s:%d]", client_address[0], client_address[1])

	def handle_error(self, request, client_address):
		""" Erreur imprévue sur une connexion (fermée ensuite par socketserver) : écrite dans le log du démon, le serveur continue """
		logging.error("[DAEMON][SOCKET] Erreur sur la connexion de [%s:%d] :: %s", client_address[0], client_address[1], traceback.format_exc())

class jeedom_socket():

	def __init__(self, address='localhost', port=55000):
		self.address = address
		self.port = port
		socketserver.TCPServer.allow_reuse_address = True

	def open(self):
		self.netAdapter = jeedom_socket_server((self.address, self.port), jeedom_socket_handler)
		if self.netAdapter:
			logging.info("[DAEMON][SOCKET] Socket interface started")
			Thread(target=self.loopNetServer).start()
		else:
			logging.error("[DAEMON][SOCKET] Cannot start socket interface")

	def loopNetServer(self):
		logging.info("[DAEMON][SOCKET] LoopNetServer Thread started")
		logging.info("[DAEMON][SOCKET] Listening on: [%s:%d]", self.address, self.port)
		self.netAdapter.serve_forever()
		logging.info("[DAEMON][SOCKET] LoopNetServer Thread stopped")

	def close(self):
		self.netAdapter.shutdown()

# ------------------------------------------------------------------------------
# END
# ------------------------------------------------------------------------------
