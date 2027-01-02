<?php
/* This file is part of Jeedom.
 * 
 * Jeedom is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * Jeedom is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with Jeedom. If not, see <http://www.gnu.org/licenses/>.
*/

/* ***************************Includes********************************* */
require_once __DIR__  . '/../../../../core/php/core.inc.php';

class ttscast extends eqLogic
{
    /* ************************** Variables Globales ****************************** */

    const PYTHON3_PATH = __DIR__ . '/../../resources/venv/bin/python3';
    const PYENV_PATH = '/opt/pyenv/bin/pyenv';
    /** Port du démon par défaut (ordres de Jeedom) */
    const SOCKET_PORT = '61111';
    /** Limite d'attente du démarrage du démon, en secondes */
    private const DAEMON_START_TIMEOUT = 20;

    /* ************************** Attributs ****************************** */

    /*
     * Permet de définir les possibilités de personnalisation du widget (en cas d'utilisation de la fonction 'toHtml' par exemple)
     * Tableau multidimensionnel - exemple: array('custom' => true, 'custom::layout' => false) */
    public static $_widgetPossibility = array('custom' => true);

    /*
     * Permet de crypter/décrypter automatiquement des champs de configuration du plugin
     * Exemple : "param1" & "param2" seront cryptés mais pas "param3"
     */
    public static $_encryptConfigKey = array('voiceRSSAPIKey', 'ttsAIAPIKey');

    /* ************************ Méthodes statiques : Démon & Dépendances *************************** */

    public static function backupExclude() {
        return [
            'resources/venv',
            'resources/pyenv',
            'data/models',
        ];
    }

    public static function tts($_filename, $_text) {
        try {
            log::add('ttscast', 'debug', '[generateTTS] TTS API :: ' . $_filename . ' :: ' . $_text);
            if (config::byKey('ttsEngine', 'ttscast', 'gtranslatetts') != 'jeedomtts') {
                ttscast::generateTTS($_filename, $_text);
            
                $timeout = config::byKey('ttsGenTimeout', 'ttscast', 30); // Maximum time to wait in seconds
                $start = time(); // Start time
            
                // Wait for the file to be created
                while (!file_exists($_filename)) {
                    // Check if the maximum timeout has been reached
                    if (time() - $start > $timeout) {
                        throw new \Exception('Timeout: File not created');
                    }
                
                    // Sleep for a short period before checking again
                    usleep(250000); // 250 milliseconds
                }
            
                log::add('ttscast', 'debug', '[generateTTS] File created: ' . $_filename);
                return true;
            } else {
                // file_put_contents($_filename, '');
                log::add('ttscast', 'error', '[generateTTS] Conflit de configuration : le moteur sélectionné est "Jeedom TTS", mais TTSCast est lui-même appelé par l\'API TTS de Jeedom — cela créerait une boucle infinie. Sélectionnez un autre moteur TTS dans la configuration du plugin.');
                return false;
            }
            
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[generateTTS] ' . $e->getMessage());
            return false;
        }
    }
    
    public static function dependancy_install() {
        log::remove(__CLASS__ . '_update');
        
        // debug options for install script
        $script_sysUpdates = 0;
        $script_restorePyEnv = 0;
        $script_restoreVenv = 0;

        if (config::byKey('debugInstallUpdates', 'ttscast') == '1') {
            $script_sysUpdates = 1;
            config::save('debugInstallUpdates', '0', 'ttscast');
        }
        if (config::byKey('debugRestorePyEnv', 'ttscast') == '1') {
            $script_restorePyEnv = 1;
            config::save('debugRestorePyEnv', '0', 'ttscast');
        }
        if (config::byKey('debugRestoreVenv', 'ttscast') == '1') {
            $script_restoreVenv = 1;
            config::save('debugRestoreVenv', '0', 'ttscast');
        }

        // Piper TTS : passer PIPER_ENABLED=1 si le moteur actif est pipertts
        $script_piperEnabled = (config::byKey('ttsEngine', 'ttscast', 'gtranslatetts') === 'pipertts') ? 1 : 0;

        return array('script' => __DIR__ . '/../../resources/install_#stype#.sh ' . jeedom::getTmpFolder(__CLASS__) . '/dependency' . ' ' . $script_sysUpdates . ' ' . $script_restorePyEnv . ' ' . $script_restoreVenv . ' ' . $script_piperEnabled, 'log' => log::getPathToLog(__CLASS__ . '_update'));
    }

    public static function dependancy_info() {
        $return = array();
        $return['log'] = log::getPathToLog(__CLASS__ . '_update');
        $return['progress_file'] = jeedom::getTmpFolder(__CLASS__) . '/dependency';

        if (file_exists(jeedom::getTmpFolder(__CLASS__) . '/dependency')) {
            $return['state'] = 'in_progress';
        } else {
            if (exec(system::getCmdSudo() . system::get('cmd_check') . '-Ec "python3\-requests|python3\-setuptools|python3\-dev|python3\-venv"') < 4) {
                $return['state'] = 'nok';
                log::add(__CLASS__, 'debug', '[Python-Dep] System packages missing (python3-requests, python3-setuptools, python3-dev, or python3-venv)');
            } elseif (!file_exists(self::PYTHON3_PATH)) {
                $return['state'] = 'nok';
                log::add(__CLASS__, 'debug', '[Python-Dep] Python venv executable not found at: ' . self::PYTHON3_PATH);
            } else {
                $expectedCount = config::byKey('pythonDepNum', 'ttscast', 0, true);
                $pythonDepString = config::byKey('pythonDepString', 'ttscast', '', true);

                $cmd = self::PYTHON3_PATH . ' -m pip --no-cache-dir freeze | grep -Ewci "' . $pythonDepString . '"';
                $foundCount = exec($cmd);

                if ((int)$foundCount < (int)$expectedCount) {
                    $return['state'] = 'nok';
                    log::add(__CLASS__, 'debug', '[Python-Dep] Missing Dependencies. Found: ' . $foundCount . ' / Expected: ' . $expectedCount);
                    log::add(__CLASS__, 'debug', '[Python-Dep] Regex used: ' . $pythonDepString);
                    // Log actual pip freeze content for debugging
                    $pipFreeze = shell_exec(self::PYTHON3_PATH . ' -m pip --no-cache-dir freeze');
                    log::add(__CLASS__, 'debug', '[Python-Dep] Pip Freeze Output: ' . str_replace(PHP_EOL, ' | ', trim($pipFreeze)));
                } else {
                    $return['state'] = 'ok';
                    log::add(__CLASS__, 'debug', '[Python-Dep] Dependencies installed. State : OK');
                }
            }
        }
        return $return;
    }

    private static function daemonPidFile(): string {
        return jeedom::getTmpFolder(__CLASS__) . '/deamon.pid'; // ne PAS modifier
    }

    /**
     * Numéro du démon démarré (son fichier PID est écrit une fois le démarrage réussi), 0 s'il ne tourne pas.
     */
    private static function daemonPid(): int {
        $pid = (int)@file_get_contents(self::daemonPidFile());
        return $pid > 0 && @posix_getsid($pid) !== false ? $pid : 0;
    }

    /**
     * Clé API du plugin envoyée par le démon dans l'en-tête X-Api-Key.
     */
    public static function checkCallbackApiKey(): bool {
        return jeedom::apiAccess($_SERVER['HTTP_X_API_KEY'] ?? '', __CLASS__);
    }

    /**
     * Lit l'état du démon, sans rien modifier.
     */
    public static function deamon_info() {
        return ['log' => __CLASS__, 'state' => self::daemonPid() > 0 ? 'ok' : 'nok', 'launchable' => 'ok'];
    }

    public static function deamon_start() {
        // Toujours, même si le démon est vu arrêté : un démon sans fichier PID garderait le port, et aucun autre ne pourrait démarrer
        self::deamon_stop();

        try {
            self::getPyEnvVersion();
            self::getPythonVersion();
        }
        catch (Exception $e) {
            log::add('ttscast', 'error', '[DAEMON][START][PyVersions] Exception :: ' . $e->getMessage());
        }

        log::add(__CLASS__, 'info', 'Lancement du démon');
        $launched = (int)exec(self::daemonCommand() . ' & echo $!');
        $deadline = microtime(true) + self::DAEMON_START_TIMEOUT;
        while (self::daemonPid() === 0) {
            // Démon déjà terminé : échec, ou port pris par un autre lancé au même moment, qui finit de démarrer
            if (@posix_getsid($launched) === false) {
                $deadline = min($deadline, microtime(true) + 5);
            }
            if (microtime(true) >= $deadline) {
                $conflict = self::portConflict();
                log::add(__CLASS__, 'error', $conflict ?? __('Impossible de lancer le démon, vérifiez le log', __FILE__),
                    $conflict === null ? 'unableStartDeamon' : 'unableStartDeamon::port');
                return false;
            }
            usleep(200000);
        }
        message::removeAll(__CLASS__, 'unableStartDeamon', true);
        config::save('scanState', '0', 'ttscast');
        return true;
    }

    /**
     * Port du démon déjà pris par un autre plugin ou un autre programme : message qui donne son nom, jamais sa ligne de commande, qui peut
     * contenir un secret. null si le port n'est pas en cause.
     */
    private static function portConflict(): ?string {
        $port = (int)config::byKey('socketport', __CLASS__, self::SOCKET_PORT);
        // Même ouverture que celle du démon
        $socket = socket_create(AF_INET, SOCK_STREAM, SOL_TCP);
        if ($socket === false) {
            return null;
        }
        socket_set_option($socket, SOL_SOCKET, SO_REUSEADDR, 1);
        $inUse = !@socket_bind($socket, '127.0.0.1', $port) && socket_last_error($socket) === SOCKET_EADDRINUSE;
        socket_close($socket);
        if (!$inUse) {
            return null;
        }
        // Seuls les numéros des processus sont écrits sur la sortie, le premier suffit
        $pid = (int)exec(system::getCmdSudo() . 'fuser ' . $port . '/tcp 2>/dev/null');
        if (preg_match('~/plugins/([\w-]+)/~', (string)@file_get_contents('/proc/' . $pid . '/cmdline'), $match) === 1) {
            if ($match[1] === __CLASS__) {
                return null; // démon lancé au même moment, encore en cours de démarrage
            }
            return sprintf(__("Le port %s est déjà utilisé par le plugin « %s » : changez le port de l'un des deux plugins", __FILE__), $port, $match[1]);
        }
        $program = trim((string)@file_get_contents('/proc/' . $pid . '/comm'));
        if ($program !== '') {
            return sprintf(__("Le port %s est déjà utilisé par le programme « %s » : changez le port de l'un des deux", __FILE__), $port, $program);
        }
        return sprintf(__("Le port %s est déjà utilisé par un autre programme : changez le port de l'un des deux", __FILE__), $port);
    }

    /**
     * Commande de lancement du démon, sa sortie écrite dans son log. Contient des secrets : jamais journalisée.
     */
    private static function daemonCommand(): string {
        $path = realpath(__DIR__ . '/../../resources/ttscastd');
        $cmd = self::PYTHON3_PATH . " {$path}/ttscastd.py";
        $cmd .= ' --loglevel ' . log::convertLogLevel(log::getLogLevel(__CLASS__));
        $cmd .= ' --castloglevel ' . config::byKey('castLogLevel', __CLASS__, 'daemon');
        $cmd .= ' --logfiltersenabled ' . (config::byKey('logFiltersEnabled', __CLASS__, '0') ? '1' : '0');
        $ipDiscovery = config::byKey('ipDiscoveryEnabled', __CLASS__, '1');
        $cmd .= ' --ipdiscovery ' . $ipDiscovery;
        $cmd .= ' --iphosts ' . escapeshellarg(($ipDiscovery == '1') ? self::getIpHostsArg() : '{}');
        $cmd .= ' --pluginversion ' . config::byKey('pluginVersion', __CLASS__, '0.0.0');
        $cmd .= ' --socketport ' . config::byKey('socketport', __CLASS__, self::SOCKET_PORT);
        $cmd .= ' --cyclefactor ' . config::byKey('cyclefactor', __CLASS__, '1');
        $cmd .= ' --callback ' . network::getNetworkAccess('internal', 'http:127.0.0.1:port:comp') . '/plugins/ttscast/core/php/jeettscast.php'; // chemin du callback
        if (config::byKey('ttsUseExtAddr', 'ttscast') == 1) {
            $cmd .= ' --ttsweb ' . network::getNetworkAccess('external');
        } else {
            $cmd .= ' --ttsweb ' . network::getNetworkAccess('internal');
        }
        $cmd .= ' --apikey ' . jeedom::getApiKey(__CLASS__);
        $cmd .= ' --apittskey ' . jeedom::getApiKey("apitts");
        $cmd .= ' --gcloudapikey ' . config::byKey('gCloudAPIKey', __CLASS__, 'noKey');
        $cmd .= ' --gcloudaudioencoding ' . config::byKey('gCloudAudioEncoding', __CLASS__, 'MP3');
        $cmd .= ' --voicerssapikey ' . config::byKey('voiceRSSAPIKey', __CLASS__, 'noKey');
        $cmd .= ' --ttsdisablecache ' . config::byKey('ttsDisableCache', __CLASS__, '0');
        $cmd .= ' --appdisableding ' . config::byKey('appDisableDing', __CLASS__, '0');
        $cmd .= ' --appconvertsinglequote ' . config::byKey('appConvertSingleQuote', __CLASS__, '0');
        $cmd .= ' --cmdwaittimeout ' . config::byKey('cmdWaitTimeout', __CLASS__, '60');
        $cmd .= ' --aimaxtimeout ' . config::byKey('ttsAIMaxTimeout', __CLASS__, '60');
        $cmd .= ' --aienabled ' . config::byKey('ttsAIEnable', __CLASS__, '0');
        $cmd .= ' --aidefault ' . config::byKey('ttsAIDefault', __CLASS__, '0');
        $cmd .= ' --aiauthmode ' . config::byKey('ttsAIAuthMode', __CLASS__, 'noMode');
        $cmd .= ' --aiprojectid ' . config::byKey('ttsAIProjectID', __CLASS__, 'noProjectID');
        $cmd .= ' --aiapikey ' . config::byKey('ttsAIAPIKey', __CLASS__, 'noKey');
        $cmd .= ' --aimodel ' . config::byKey('ttsAIModel', __CLASS__, 'noModel');
        $cmd .= ' --aidefaulttone "' . config::byKey('ttsAIDefaultTone', __CLASS__, 'NoDefaultTone') . '"';
        $cmd .= ' --aiusecustomsysprompt ' . config::byKey('ttsAIUseCustomSysPrompt', __CLASS__, '0');
        $cmd .= ' --aicustomsysprompt "' . config::byKey('ttsAICustomSysPrompt', __CLASS__, 'NoCustomSysPrompt') . '"';
        $cmd .= ' --geminittsenabled ' . config::byKey('geminiTTSEnabled', __CLASS__, '0');
        $cmd .= ' --geminittsmodel ' . config::byKey('geminiTTSModel', __CLASS__, 'noModel');
        $cmd .= ' --geminittsdefault ' . config::byKey('geminiTTSDefault', __CLASS__, '0');
        $cmd .= ' --geminittsstyle "' . config::byKey('geminiTTSStyle', __CLASS__, '') . '"';
        $cmd .= ' --streamingdefault ' . config::byKey('streamingDefault', __CLASS__, '0');
        $cmd .= ' --pipervoicename "' . config::byKey('piperVoiceName', __CLASS__, '') . '"';
        $cmd .= ' --piperspeakerid ' . config::byKey('piperSpeakerId', __CLASS__, '0');
        $cmd .= ' --pipersentencesilence ' . escapeshellarg(config::byKey('piperSentenceSilence', __CLASS__, '0.3'));

        $cmd .= ' --pid ' . self::daemonPidFile();
        return $cmd . ' >> ' . log::getPathToLog('ttscast_daemon') . ' 2>&1';
    }

    public static function deamon_stop() {
        $pid = self::daemonPid();
        if ($pid > 0) {
            system::kill($pid, false); // SIGTERM seul, sans SIGKILL immédiat : le démon s'arrête proprement
            for ($i = 0; $i < 30 && @posix_getsid($pid) !== false; $i++) {
                usleep(100000); // Attend max 3s que le processus meure
            }
        }
        @unlink(self::daemonPidFile());
        system::kill('ttscastd.py'); // Démon bloqué, en cours de démarrage ou sans fichier PID
    }

    public static function sendToDaemon($params) {
        try {
            $deamon_info = self::deamon_info();
            if ($deamon_info['state'] != 'ok') {
                throw new Exception("Le Démon n'est pas démarré !");
            }
            $params['apikey'] = jeedom::getApiKey(__CLASS__);
            $payLoad = json_encode($params);
            $socket = socket_create(AF_INET, SOCK_STREAM, 0);
            socket_connect($socket, '127.0.0.1', config::byKey('socketport', __CLASS__, self::SOCKET_PORT));
            socket_write($socket, $payLoad, strlen($payLoad));
            socket_close($socket);
            return true;
        } catch (\Exception $e) {
            log::add('ttscast', 'error', '[SOCKET][SendToDaemon] Exception :: ' . $e->getMessage());
            /* event::add('jeedom::alert', array(
                'level' => 'warning',
                'page' => 'ttscast',
                'message' => __('[sendToDaemon] Exception :: ' . $e->getMessage(), __FILE__),
            )); */
            return false;
        }
    }

    // Découverte par IP : adresses des équipements actifs, en JSON {"uuid": "adresse", ...}, interrogées par le démon dès son lancement
    public static function getIpHostsArg() {
        $hosts = array();
        foreach (self::byType(__CLASS__, true) as $eqLogic) {
            if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                continue;
            }
            $host = trim($eqLogic->getConfiguration('host', ''));
            if ($eqLogic->getLogicalId() != '' && $host != '') {
                $hosts[$eqLogic->getLogicalId()] = $host;
            }
        }
        return json_encode((object) $hosts);  // objet même vide : {} (un tableau PHP vide donnerait [])
    }

    // Adresse normalisée, sinon false (même règles que normalizeHost du démon) :
    // - adresse IPv4 / IPv6 (crochets IPv6 acceptés) en forme canonique (minuscules, zéros compressés), IPv6 mappée ramenée en IPv4 ;
    //   link-local (169.254.x.x, fe80::/10), adresse non spécifiée (0.0.0.0, ::) et multicast refusées
    // - nom d'hôte (RFC 1123) en minuscules, point final retiré ; une chaîne de chiffres et de points qui n'est pas une IP valide est refusée
    public static function normalizeHostAddress($_host) {
        $host = trim(trim((string) $_host), '[]');
        if ($host === '') {
            return false;
        }
        if (filter_var($host, FILTER_VALIDATE_IP) !== false) {
            // Forme canonique, identique à celle du démon : une même adresse ne doit pas être vue comme un changement
            $host = inet_ntop(inet_pton($host));
            if (stripos($host, '::ffff:') === 0 && filter_var(substr($host, 7), FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) !== false) {
                $host = substr($host, 7);
            }
            if (strpos($host, '169.254.') === 0 || preg_match('/^fe[89ab][0-9a-f]:/i', $host)
                || $host === '0.0.0.0' || $host === '::'
                || preg_match('/^(22[4-9]|23[0-9])\./', $host) || preg_match('/^ff[0-9a-f]{2}:/i', $host)) {
                return false;
            }
            return $host;
        }
        $name = rtrim(strtolower($host), '.');
        if ($name === '' || strlen($name) > 253 || preg_match('/^[0-9.]+$/', $name)) {
            return false;
        }
        foreach (explode('.', $name) as $label) {
            if (!preg_match('/^(?!-)[a-z0-9-]{1,63}(?<!-)$/', $label)) {
                return false;
            }
        }
        return $name;
    }

    // Fenêtre « Scan (IP) », étape 1 : envoie les adresses saisies au démon et rend la main aussitôt (la recherche peut prendre
    // plusieurs secondes). Les adresses sont contrôlées par le démon ; le compte rendu revient par hostSearchResult()
    public static function startHostSearch($_input) {
        if (config::byKey('ipDiscoveryEnabled', __CLASS__, '1') != '1') {
            throw new Exception(__('La découverte par IP est désactivée dans la configuration du plugin', __FILE__));
        }
        $inputs = array_values(array_unique(array_filter(preg_split('/[\s,;]+/', (string) $_input))));
        if (count($inputs) == 0) {
            throw new Exception(__('Aucune adresse ou nom d\'hôte saisi', __FILE__));
        }
        if (count($inputs) > 50) {
            throw new Exception(__('Trop d\'adresses (50 maximum par recherche)', __FILE__));
        }
        log::add(__CLASS__, 'info', '[IPDISCOVERY] Scan (IP) :: ' . implode(', ', $inputs));
        if (!self::sendToDaemon(array('cmd' => 'searchhosts', 'hosts' => $inputs))) {
            throw new Exception(__('Le démon n\'est pas démarré', __FILE__));
        }
    }

    // Fenêtre « Scan (IP) », étape 2 (rappel du démon) : crée ou met à jour les équipements trouvés, comme le Scan, puis pousse le
    // compte rendu à la fenêtre (événement ttscast::hostSearch)
    public static function hostSearchResult($_result) {
        $report = array(
            'error' => isset($_result['error']) ? $_result['error'] : '',
            'devices' => array(),
            'errors' => isset($_result['errors']) && is_array($_result['errors']) ? $_result['errors'] : array(),
            'groupsNotAdded' => isset($_result['groupsNotAdded']) && is_array($_result['groupsNotAdded']) ? $_result['groupsNotAdded'] : array()
        );
        $devices = isset($_result['devices']) && is_array($_result['devices']) ? $_result['devices'] : array();
        foreach ($devices as $data) {
            if (!isset($data['uuid'])) {
                continue;
            }
            $exists = is_object(self::byLogicalId($data['uuid'], __CLASS__));
            try {
                $eqLogic = self::createAndUpdCastFromScan(array_merge($data, array('lastscan' => date('d/m/Y - H:i:s'))));
            } catch (Exception $e) {  // un équipement en échec ne doit pas priver la fenêtre du compte rendu des autres
                log::add(__CLASS__, 'error', '[IPDISCOVERY] Scan (IP) :: ' . $data['uuid'] . ' :: ' . $e->getMessage());
                $eqLogic = false;
            }
            $report['devices'][] = array(
                'status' => !is_object($eqLogic) ? 'failed' : ($exists ? 'updated' : 'created'),
                'type' => isset($data['type']) ? $data['type'] : 'device',
                'friendly_name' => isset($data['friendly_name']) ? $data['friendly_name'] : $data['uuid'],
                'host' => isset($data['host']) ? $data['host'] : '',
                'port' => isset($data['port']) ? $data['port'] : '',
                'eqName' => is_object($eqLogic) ? $eqLogic->getHumanName() : ''
            );
        }
        log::add(__CLASS__, 'info', '[IPDISCOVERY] Scan (IP) terminé :: ' . count($report['devices']) . ' équipement(s) ajouté(s) / mis à jour'
            . ' | ' . count($report['errors']) . ' adresse(s) en erreur | ' . count($report['groupsNotAdded']) . ' groupe(s) non ajouté(s)'
            . ($report['error'] != '' ? ' | erreur : ' . $report['error'] : ''));
        event::add('ttscast::hostSearch', $report);
    }

    /**
     * Envoie un message sur le socket et attend la réponse (synchrone).
     * Utilisé pour les commandes request/response comme aiReformat.
     */
    public static function sendToDaemonSync($params, $timeout = 30) {
        try {
            $deamon_info = self::deamon_info();
            if ($deamon_info['state'] != 'ok') {
                throw new Exception("Le Démon n'est pas démarré !");
            }
            $params['apikey'] = jeedom::getApiKey(__CLASS__);
            $payLoad = json_encode($params);
            $socket = socket_create(AF_INET, SOCK_STREAM, 0);
            socket_set_option($socket, SOL_SOCKET, SO_RCVTIMEO, ['sec' => $timeout, 'usec' => 0]);
            socket_connect($socket, '127.0.0.1', config::byKey('socketport', __CLASS__, self::SOCKET_PORT));
            socket_write($socket, $payLoad, strlen($payLoad));
            socket_shutdown($socket, 1); // SHUT_WR : signale EOF au démon
            $response = '';
            while (($chunk = socket_read($socket, 4096)) !== false && $chunk !== '') {
                $response .= $chunk;
            }
            socket_close($socket);
            if ($response === '') {
                return null;
            }
            return json_decode($response, true);
        } catch (\Exception $e) {
            log::add('ttscast', 'error', '[SOCKET][SendToDaemonSync] Exception :: ' . $e->getMessage());
            return null;
        }
    }

    /* ************************ Méthodes static : PLUGIN *************************** */

    public static function testExternalAddress($useExternal=NULL)
    {
        if (is_null($useExternal)) {
            // log::add('ttscast', 'debug', '[testExternalAddress] useExternal is NULL :: ' . $useExternal);
            $useExternal = config::byKey('ttsUseExtAddr', 'ttscast');
        }

        $testAddress = '';
        // log::add('ttscast', 'debug', '[testExternalAddress] useExternal :: ' . $useExternal);
        if ($useExternal === 1 || $useExternal === true || $useExternal === 'true') {
            // log::add('ttscast', 'debug', '[testExternalAddress] useExternal :: YES');
            $testAddress .= network::getNetworkAccess('external');
        } else {
            // log::add('ttscast', 'debug', '[testExternalAddress] useExternal :: NO');
            $testAddress .= network::getNetworkAccess('internal');
        }
        return $testAddress . "/plugins/ttscast/data/media/bigben1.mp3";
    }

    public static function purgeTTSCache($days="0") {
        $value = array('cmd' => 'purgettscache', 'days' => $days);
        self::sendToDaemon($value);
    }

    public static function playTestTTS() {
        $ttsText = config::byKey('ttsTestFileGen', 'ttscast', '');
        $ttsGoogleName = config::byKey('ttsTestGoogleName', 'ttscast', '');
        $ttsVoiceName = config::byKey('gCloudTTSVoice', 'ttscast', 'fr-FR-Standard-A');
        $ttsRSSVoiceName = config::byKey('voiceRSSTTSVoice', 'ttscast', 'fr-fr-Bette');
        $ttsRSSSpeed = config::byKey('voiceRSSTTSSpeed', 'ttscast', '0');
        $ttsEngine = config::byKey('ttsEngine', 'ttscast', 'gtranslatetts');  // jeedomtts | gtranslatetts | gcloudtts | voicersstts
        $ttsLang = config::byKey('ttsLang', 'ttscast', 'fr-FR');
        $ttsSpeed = config::byKey('gCloudTTSSpeed', 'ttscast', '1.0');
        $ttsSSML = config::byKey('ttsTestSSML', 'ttscast', '0');
        $ttsAI = config::byKey('ttsTestAI', 'ttscast', '0');
        $ttsTestGemini = config::byKey('ttsTestGemini', 'ttscast', '0');
        $ttsGeminiVoiceName = config::byKey('geminiTTSVoice', 'ttscast', 'Aoede');
        $ttsGeminiStyle = config::byKey('ttsTestGeminiStyle', 'ttscast', '');
        $ttsTestStreaming = ($ttsTestGemini == '1') ? config::byKey('ttsTestStreaming', 'ttscast', '0') : '0';
        $ttsPiperVoiceName = config::byKey('piperVoiceName', 'ttscast', '');
        $value = array('cmd' => 'action', 'cmd_action' => 'ttstest', 'ttsEngine' => $ttsEngine, 'ttsLang' => $ttsLang, 'ttsSpeed' => $ttsSpeed, 'ttsText' => $ttsText, 'ttsGoogleName' => $ttsGoogleName, 'ttsVoiceName' => $ttsVoiceName, 'ttsRSSVoiceName' => $ttsRSSVoiceName, 'ttsGeminiVoiceName' => $ttsGeminiVoiceName, 'ttsGeminiStyle' => $ttsGeminiStyle, 'ttsRSSSpeed' => $ttsRSSSpeed, 'ttsSSML' => $ttsSSML, 'ttsAI' => $ttsAI, 'ttsGemini' => $ttsTestGemini, 'ttsStreaming' => $ttsTestStreaming, 'ttsPiperVoiceName' => $ttsPiperVoiceName);
        self::sendToDaemon($value);
    }

    public static function generateTTS($file=null, $message=null, $options=null) {
        $ttsFile = $file;
        $ttsText = $message;
        $ttsVoiceName = config::byKey('gCloudTTSVoice', 'ttscast', 'fr-FR-Standard-A');
        $ttsRSSVoiceName = config::byKey('voiceRSSTTSVoice', 'ttscast', 'fr-fr-Bette');
        $ttsRSSSpeed = config::byKey('voiceRSSTTSSpeed', 'ttscast', '0');
        $ttsEngine = config::byKey('ttsEngine', 'ttscast', 'gtranslatetts');  // jeedomtts | gtranslatetts | gcloudtts
        $ttsLang = config::byKey('ttsLang', 'ttscast', 'fr-FR');
        $ttsSpeed = config::byKey('gCloudTTSSpeed', 'ttscast', '1.0');
        $ttsGeminiVoiceName = config::byKey('geminiTTSVoice', 'ttscast', 'Aoede');

        $ttsOptions = $options;
        $engineOverride = null;
        if (!empty($ttsOptions)) {
            $parsedOptions = json_decode('{' . $ttsOptions . '}', true);
            if (is_array($parsedOptions) && isset($parsedOptions['engine'])) {
                $engineOverride = $parsedOptions['engine'];
            }
        }
        $logEngine = $engineOverride !== null ? $ttsEngine . ' → ' . $engineOverride . ' (override options)' : $ttsEngine;
        log::add('ttscast', 'info', '[GenerateTTS] Moteur: ' . $logEngine . ' | Fichier: ' . $ttsFile . ' | Texte: ' . mb_strimwidth($ttsText, 0, 50, '...', 'UTF-8'));
        $ttsPiperVoiceName = config::byKey('piperVoiceName', 'ttscast', '');
        $value = array('cmd' => 'action', 'cmd_action' => 'generatetts', 'ttsLang' => $ttsLang, 'ttsEngine' => $ttsEngine, 'ttsSpeed' => $ttsSpeed, 'ttsOptions' => $ttsOptions, 'ttsText' => $ttsText, 'ttsFile' => $ttsFile, 'ttsVoiceName' => $ttsVoiceName, 'ttsRSSVoiceName' => $ttsRSSVoiceName, 'ttsRSSSpeed' => $ttsRSSSpeed, 'ttsGeminiVoiceName' => $ttsGeminiVoiceName, 'ttsPiperVoiceName' => $ttsPiperVoiceName);
        self::sendToDaemon($value);
    }

    public static function playTTS($gHome=null, $message=null, $options=null, $cmdNotificationId=0) {
        $ttsText = $message;
        $ttsGoogleUUID = $gHome;
        $ttsVoiceName = config::byKey('gCloudTTSVoice', 'ttscast', 'fr-FR-Standard-A');
        $ttsRSSVoiceName = config::byKey('voiceRSSTTSVoice', 'ttscast', 'fr-fr-Bette');
        $ttsRSSSpeed = config::byKey('voiceRSSTTSSpeed', 'ttscast', '0');
        $ttsEngine = config::byKey('ttsEngine', 'ttscast', 'gtranslatetts');  // jeedomtts | gtranslatetts | gcloudtts
        $ttsLang = config::byKey('ttsLang', 'ttscast', 'fr-FR');
        $ttsSpeed = config::byKey('gCloudTTSSpeed', 'ttscast', '1.0');
        $ttsGeminiVoiceName = config::byKey('geminiTTSVoice', 'ttscast', 'Aoede');
        
        $ttsOptions = $options;
        $engineOverride = null;
        if (!empty($ttsOptions)) {
            $parsedOptions = json_decode('{' . $ttsOptions . '}', true);
            if (is_array($parsedOptions) && isset($parsedOptions['engine'])) {
                $engineOverride = $parsedOptions['engine'];
            }
        }
        $logEngine = $engineOverride !== null ? $ttsEngine . ' → ' . $engineOverride . ' (override options)' : $ttsEngine;
        log::add('ttscast', 'info', self::maskSecrets('[PlayTTS] Moteur: ' . $logEngine . ' | UUID: ' . $ttsGoogleUUID . ' | Texte: ' . mb_strimwidth($ttsText, 0, 50, '...', 'UTF-8')));
        $ttsPiperVoiceName = config::byKey('piperVoiceName', 'ttscast', '');
        $value = array('cmd' => 'action', 'cmd_action' => 'tts', 'ttsLang' => $ttsLang, 'ttsEngine' => $ttsEngine, 'ttsSpeed' => $ttsSpeed, 'ttsOptions' => $ttsOptions, 'ttsText' => $ttsText, 'ttsGoogleUUID' => $ttsGoogleUUID, 'ttsVoiceName' => $ttsVoiceName, 'ttsRSSVoiceName' => $ttsRSSVoiceName, 'ttsRSSSpeed' => $ttsRSSSpeed, 'ttsGeminiVoiceName' => $ttsGeminiVoiceName, 'cmdNotificationId' => $cmdNotificationId, 'ttsPiperVoiceName' => $ttsPiperVoiceName, 'callerPid' => getmypid());
        self::sendToDaemon($value);
    }

    /**
     * Masque les secrets d'un texte écrit dans les logs du plugin, saisis par l'utilisateur dans l'URL d'un média ou une option (NAS,
     * flux) : identifiants d'une URL (y compris échappée en JSON), jeton « Bearer », valeur d'un paramètre ou d'un champ sensible.
     * Mêmes règles que SecretMaskFilter côté démon. À appliquer à tout log qui reprend un contenu saisi (options, URL,
     * commande personnalisée).
     */
    public static function maskSecrets($text) {
        static $patterns = null;
        if ($patterns === null) {
            // Noms secrets, seuls ou en fin de nom composé : password, mqtt_password, accessToken, mqttPass…
            $names = '\w*(?:(?:api|private|secret|access)[_-]?key|token|secret|password|passwd|passphrase|pwd|code_?verifier)|(?:\w*(?:_|(?-i:[a-z](?=P))))?pass';
            $name = '\b(?:' . $names . ')';
            // Les plus courants, noms entiers : pour les écritures avec espaces (« password : abc »), où rien ne distingue un mot de passe d'une phrase
            $commonName = '(?<!\[)\b(?:(?:access_?|refresh_?|mcp_?)?token|api[_-]?key|client_?secret|code_?verifier|password|passwd|passphrase|pass|pwd)';
            $notSecret = '(?!(?:null|true|false|none)(?:[\s&,;)\]}"\'\\\\]|$))';
            // Valeur sans guillemets, jusqu'à un séparateur ou un guillemet échappé ou non ; une suite de \ est lue d'un bloc (temps linéaire)
            $value = '(?:[^\s&,}\\\\"\']|\\\\+(?![\\\\"\']))++';
            // Début d'une URL, ancré en début de mot : sans cela, temps quadratique sur un long texte à points
            $scheme = '(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*:(?:\\\\?/){2}';
            $patterns = [
                // Identifiants dans une URL, y compris échappée en JSON : l'URL reste lisible (avant la règle des noms, « token:… » pouvant être un identifiant)
                '~(' . $scheme . ')[^\s/?#"\'@:\\\\]+:[^\s/?#"\']*@~i',
                '~(' . $scheme . ')[^\s/?#"\':\\\\]+@~i',
                '/(\bbearer\s+)' . $value . '/i',
                // Argument de la ligne de commande du démon
                '/(--apikey\s+\\\\*["\']?)' . $value . '/',
                // Un nom secret et sa valeur, selon la forme écrite. Chaîne : "password":"abc", 'password' => 'abc', {'password': 'abc'}, ou \"password\":\"abc\" dans un JSON
                // contenu dans un autre. \2 : échappement du guillemet ouvrant ; un \ ou un guillemet de la valeur s'écrit alors \2\2\ suivi de ce
                // caractère. Lue jusqu'au guillemet fermant, ou jusqu'à la fin d'un texte coupé
                '/(' . $name . '#?\\\\*["\']?\s*(?::|=>?)\s*(\\\\*)(["\']))(?=\S)(?:\2\2\\\\[\\\\"\']|(?!\2\3).)++/is',
                // Nombre : "token":123, remplacé par une chaîne ; ni 0 ni 1 (oui ou non), ni une quantité ("maxToken":4096)
                '/(\b(?!(?:max|min|nb)(?-i:[_A-Z]))(?:' . $names . ')#?(\\\\*["\'])\s*:\s*)' . $notSecret . '(?![01](?![\w.+-]))[\w.+-]+/i',
                // Valeur collée, sans guillemets : pwd=abc, token: abc
                '/(' . $name . '(?:=|:\s+))' . $notSecret . $value . '/i',
                // Autres écritures sans guillemets : password:abc, password : abc, password = abc ; ni « a::token::b », ni « == », ni du code ($x)
                '/(' . $commonName . '(?:\s*:(?!:)\s*|\s*=(?![=>])\s*))(?!\$)' . $notSecret . $value . '/i',
            ];
        }
        return preg_replace(
            $patterns,
            ['$1uSeR:sEcReT@', '$1uSeR@', '$1sEcReT', '$1sEcReT', '$1sEcReT', '$1$2sEcReT$2', '$1sEcReT', '$1sEcReT'],
            strval($text)
        ) ?? '[contenu masqué : filtrage impossible]';
    }

    public static function actionGCast($gHomeUUID=null, $action=null, $message=null) {
        log::add('ttscast', 'info', self::maskSecrets('[ActionGCast] Infos :: ' . $gHomeUUID . ' / ' . $action . " / " . $message));
        $value = array('cmd' => 'action', 'cmd_action' => $action, 'value' => $message, 'googleUUID' => $gHomeUUID);
        log::add('ttscast', 'debug', self::maskSecrets('[ActionGCast] ArrayToSend :: ' . json_encode($value)));
        self::sendToDaemon($value);
    }

    public static function mediaGCast($gHomeUUID=null, $action=null, $message=null, $options=null) {
        log::add('ttscast', 'info', self::maskSecrets('[MediaGCast] Infos :: ' . $gHomeUUID . ' / ' . $action . " / " . $message . " / " . $options));
        $value = array('cmd' => 'action', 'cmd_action' => $action, 'value' => $message, 'googleUUID' => $gHomeUUID, 'options' => $options, 'callerPid' => getmypid());
        log::add('ttscast', 'debug', self::maskSecrets('[MediaGCast] ArrayToSend :: ' . json_encode($value)));
        self::sendToDaemon($value);
    }

    public static function customCmdDecoder($customCmd=null) {
        log::add('ttscast', 'debug', self::maskSecrets('[customCmdDecoder] CustomCmd :: ' . $customCmd));
        try {
            $data = json_decode("{" . $customCmd . "}", true);
            log::add('ttscast', 'debug', self::maskSecrets('[customCmdDecoder] CustomCmd Data :: ' . json_encode($data)));
            $resAction = '';
            $resCmd = array();
            $resOptions = array();

            # Commande et Valeur
            if (array_key_exists('action', $data)) {
                $resAction = $data['action'];
            }
            if (array_key_exists('value', $data)) {
                if (in_array($resAction, ["radios", "customradios", "sounds", "customsounds"])) {
                    $resCmd['select'] = $data['value'];
                }
                elseif (in_array($resAction, ["volumeset"])) {
                    $resCmd['slider'] = $data['value'];
                }
                else {
                    $resCmd['message'] = $data['value'];
                }
            }

            # Options
            $optionKeys = [
                'force', 'force_display', 'reload_seconds', 'quit_app', 'playlist', 'enqueue', 'volume',
                'ding', 'wait', 'type', 'ssml', 'markup', 'style', 'genai', 'before', 'voice', 'aitone', 'aisysprompt', 'aimodel', 'aithinking', 'ttsmodel',
                'engine', 'streaming', 'speaker', 'app'
            ];
            foreach ($optionKeys as $key) {
                if (array_key_exists($key, $data)) {
                    $resOptions[$key] = $data[$key];
                }
            }

            $resCmd['title'] = substr(json_encode($resOptions), 1, -1);
            log::add('ttscast', 'debug', self::maskSecrets('[customCmdDecoder] CustomCmd Title :: ' . $resCmd['title']));
            return [$resAction, $resCmd];
        }
        catch (Exception $e) {
            log::add('ttscast', 'error', '[customCmdDecoder] CustomCmd Decoder Exception :: ' . $e->getMessage());
            return null;
        }
    }

    public static function getPluginVersion() {
        $pluginVersion = '0.0.0';
        try {
            if (!file_exists(dirname(__FILE__) . '/../../plugin_info/info.json')) {
                log::add('ttscast', 'warning', '[Plugin-Version] fichier info.json manquant');
                return $pluginVersion;
            }
            $data = json_decode(file_get_contents(dirname(__FILE__) . '/../../plugin_info/info.json'), true);
            if (!is_array($data)) {
                log::add('ttscast', 'warning', '[Plugin-Version] Impossible de décoder le fichier info.json');
                return $pluginVersion;
            }
            try {
                $pluginVersion = $data['pluginVersion'];
                // $pluginVersion .= " (" . update::byLogicalId('ttscast')->getLocalVersion() . ")";
            } catch (\Exception $e) {
                log::add('ttscast', 'warning', '[Plugin-Version] Impossible de récupérer la version du plugin');
            }
        }
        catch (\Exception $e) {
            log::add('ttscast', 'warning', '[Plugin-Version] Get ERROR :: ' . $e->getMessage());
        }
        log::add('ttscast', 'info', '[Plugin-Version] PluginVersion :: ' . $pluginVersion);
        return $pluginVersion;
    }

    public static function getPythonDepFromRequirements() {
        $pythonDepString = '';
        $pythonDepNum = 0;
        try {
            if (!file_exists(dirname(__FILE__) . '/../../resources/requirements.txt')) {
                log::add('ttscast', 'error', '[Python-Dep] Fichier requirements.txt manquant');
                config::save('pythonDepString', $pythonDepString, 'ttscast');
                config::save('pythonDepNum', $pythonDepNum, 'ttscast');
                return false;
            }
            $data = file_get_contents(dirname(__FILE__) . '/../../resources/requirements.txt');
            if (!is_string($data)) {
                log::add('ttscast', 'error', '[Python-Dep] Impossible de lire le fichier requirements.txt');
                config::save('pythonDepString', $pythonDepString, 'ttscast');
                config::save('pythonDepNum', $pythonDepNum, 'ttscast');
                return false;
            }
            $lines = explode("\n", $data);
            $nonEmptyLines = array_filter($lines, function($line) {
                return trim($line) !== '';
            });
            $pythonDepString = join("|", $nonEmptyLines);
            $pythonDepNum = count($nonEmptyLines);

            // Piper TTS : intégrer piper-tts si le moteur actif est pipertts
            if (config::byKey('ttsEngine', 'ttscast', 'gtranslatetts') === 'pipertts') {
                $piperReqFile = dirname(__FILE__) . '/../../resources/requirements-piper.txt';
                if (file_exists($piperReqFile)) {
                    $piperData = file_get_contents($piperReqFile);
                    if (is_string($piperData)) {
                        $piperLines = array_filter(explode("\n", $piperData), function($line) { return trim($line) !== ''; });
                        if (!empty($piperLines)) {
                            $pythonDepString = ($pythonDepString !== '') ? $pythonDepString . '|' . join('|', $piperLines) : join('|', $piperLines);
                            $pythonDepNum += count($piperLines);
                        }
                    }
                }
            }
        }
        catch (\Exception $e) {
            log::add('ttscast', 'warning', '[Python-Dep] Get requirements.txt ERROR :: ' . $e->getMessage());
        }
        log::add('ttscast', 'debug', '[Python-Dep] PythonDepString / PythonDepNum :: ' . $pythonDepString . " / " . $pythonDepNum);
        config::save('pythonDepString', $pythonDepString, 'ttscast');
        config::save('pythonDepNum', $pythonDepNum, 'ttscast');
        return true;
    }

    public static function getPythonVersion() {
        $pythonVersion = '0.0.0';
        try {
            if (file_exists(self::PYTHON3_PATH)) {
               $pythonVersion = exec(system::getCmdSudo() . self::PYTHON3_PATH . " --version | awk '{ print $2 }'");
               config::save('pythonVersion', $pythonVersion, 'ttscast');
            }
            else {
                log::add('ttscast', 'error', '[Python-Version] Python File (venv) :: KO');
            }
        }
        catch (\Exception $e) {
            log::add('ttscast', 'error', '[Python-Version] Exception :: ' . $e->getMessage());
        }
        log::add('ttscast', 'info', '[Python-Version] PythonVersion (venv) :: ' . $pythonVersion);
        return $pythonVersion;
    }

    public static function createLogFiltersFile() {
        $path = dirname(__FILE__) . '/../../data/filters/logfilters.json';
        if (!file_exists($path)) {
            file_put_contents($path, '[]');
        }
    }

    public static function getLogFiltersFileContent() {
        $path = dirname(__FILE__) . '/../../data/filters/logfilters.json';
        if (!file_exists($path)) {
            return array();
        }
        return json_decode(file_get_contents($path), true) ?: array();
    }

    public static function saveLogFilters($filters) {
        $path = dirname(__FILE__) . '/../../data/filters/logfilters.json';
        if (file_put_contents($path, json_encode($filters, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE)) === false) {
            throw new Exception(__('Impossible d\'enregistrer le fichier logfilters.json', __FILE__));
        }
    }

    public static function getPyEnvVersion() {
        $pyenvVersion = '0.0.0';
        try {
            if (file_exists(self::PYENV_PATH)) {
               $pyenvVersion = exec(system::getCmdSudo() . self::PYENV_PATH . " --version | awk '{ print $2 }'");
               config::save('pyenvVersion', $pyenvVersion, 'ttscast');
            }
            elseif (file_exists(self::PYTHON3_PATH)) {
                $pythonPyEnvInUse = (exec(system::getCmdSudo() . 'dirname $(readlink ' . self::PYTHON3_PATH . ') | grep -Ewc "opt/pyenv"') == 1) ? true : false;
                if (!$pythonPyEnvInUse) {
                    $pyenvVersion = "-";
                    config::save('pyenvVersion', $pyenvVersion, 'ttscast');
                }
            }
            else {
                log::add('ttscast', 'error', '[PyEnv-Version] PyEnv File :: KO');
            }
        }
        catch (\Exception $e) {
            log::add('ttscast', 'error', '[PyEnv-Version] Exception :: ' . $e->getMessage());
        }
        log::add('ttscast', 'info', '[PyEnv-Version] PyEnvVersion :: ' . $pyenvVersion);
        return $pyenvVersion;
    }

    public static function removeNonUTF8chars($string) {
        return mb_convert_encoding($string, 'UTF-8', 'UTF-8');
    }

    public static function changeScanState($_scanState)
    {
        if ($_scanState == "scanOn") {
            $value = array('cmd' => 'scanOn');
            self::sendToDaemon($value);
        } else {
            $value = array('cmd' => 'scanOff');
            self::sendToDaemon($value);
        }
    }

    public static function createAndUpdCastFromScan($_data)
    {
        if (!isset($_data['uuid'])) {
            log::add('ttscast', 'error', '[CREATEFROMSCAN] Information manquante (UUID) pour créer l\'équipement');
            event::add('jeedom::alert', array(
                'level' => 'danger',
                'page' => 'ttscast',
                'message' => __('[KO] Information manquante (UUID) pour créer l\'équipement', __FILE__),
            ));
            return false;
        }
        
        // Adresse fournie par le démon, si elle est utilisable : une IPv6 link-local (que peut annoncer le mDNS, passagèrement) est
        // refusée par preSave, ce qui ferait échouer la sauvegarde. Non utilisable : équipement créé sans adresse, ou adresse actuelle conservée
        $host = isset($_data['host']) ? self::normalizeHostAddress($_data['host']) : false;

        // « Mis à jour via » (updatedBy) : type de Scan, fourni par le démon ('mdns' : Scan, 'ip' : Scan (IP))
        $updatedBy = (isset($_data['updatedBy']) && in_array($_data['updatedBy'], array('mdns', 'ip'))) ? $_data['updatedBy'] : null;
        $alertPrefix = ($updatedBy == 'ip') ? '[SCAN IP]' : '[SCAN]';

        $newttscast = ttscast::byLogicalId($_data['uuid'], 'ttscast');
        if (!is_object($newttscast)) {
            $eqLogic = new ttscast();
            $eqLogic->setLogicalId($_data['uuid']);
            $eqLogic->setIsEnable(1);
            $eqLogic->setIsVisible(1);
            $eqLogic->setName($_data['friendly_name']);
            $eqLogic->setEqType_name('ttscast');
            $eqLogic->setCategory('multimedia','1');
            $eqLogic->setConfiguration('friendly_name', $_data['friendly_name']);
            $eqLogic->setConfiguration('model_name', $_data['model_name']);
            $eqLogic->setConfiguration('manufacturer', $_data['manufacturer']);
            $eqLogic->setConfiguration('cast_type', $_data['cast_type']);
            if ($host !== false) {
                $eqLogic->setConfiguration('host', $host);
            }
            $eqLogic->setConfiguration('port', $_data['port']);
            $eqLogic->setConfiguration('lastscan', $_data['lastscan']);
            if ($updatedBy !== null) {
                $eqLogic->setConfiguration('updatedBy', $updatedBy);
            }
            $eqLogic->save();

            event::add('jeedom::alert', array(
                'level' => 'success',
                'page' => 'ttscast',
                'message' => $alertPrefix . ' ' . __('TTSCast AJOUTE :: ', __FILE__) . $_data['friendly_name'],
            ));
            return $eqLogic;
        }
        else {
            $newttscast->setConfiguration('friendly_name', $_data['friendly_name']);
            $newttscast->setConfiguration('model_name', $_data['model_name']);
            $newttscast->setConfiguration('manufacturer', $_data['manufacturer']);
            $newttscast->setConfiguration('cast_type', $_data['cast_type']);
            // Le Scan met à jour l'adresse IP, mais conserve un nom d'hôte saisi par l'utilisateur (choix explicite, résolu à chaque connexion)
            $currentHost = $newttscast->getConfiguration('host', '');
            if ($host !== false && ($currentHost == '' || filter_var(trim($currentHost, '[]'), FILTER_VALIDATE_IP) !== false)) {
                $newttscast->setConfiguration('host', $host);
            }
            $newttscast->setConfiguration('port', $_data['port']);
            $newttscast->setConfiguration('lastscan', $_data['lastscan']);
            if ($updatedBy !== null) {
                $newttscast->setConfiguration('updatedBy', $updatedBy);
            }
            $newttscast->save();

            event::add('jeedom::alert', array(
                'level' => 'success',
                'page' => 'ttscast',
                'message' => $alertPrefix . ' ' . __('TTSCast MAJ :: ', __FILE__) . $_data['friendly_name'],
            ));
            return $newttscast;
        }
    }

    public static function scheduleUpdateCast($_data)
    {
        if (!isset($_data['uuid'])) {
            log::add('ttscast', 'warning', '[SCHEDULE][CAST] Information manquante (UUID) pour mettre à jour l\'équipement');
            return false;
        }
        /** @var ttscast $updttscast */
        $updttscast = ttscast::byLogicalId($_data['uuid'], 'ttscast');
        if (!is_object($updttscast)) {
            log::add('ttscast', 'warning', '[SCHEDULE][CAST] Équipement introuvable dans Jeedom (UUID : ' . $_data['uuid'] . ') — il a peut-être été supprimé. Relancez un scan pour mettre à jour la liste des équipements.');
            return false;
        }
        else {
            $updatedFields = array();
            foreach($updttscast->getCmd('info') as $cmd) {
                $logicalId = $cmd->getLogicalId();
                if (key_exists($logicalId, $_data)) {
                    $cmd->event($_data[$logicalId]);
                    $updatedFields[] = $logicalId . '=' . $_data[$logicalId];
                } else {
                    continue;       
                }
            }
            log::add('ttscast', 'debug', '[SCHEDULE][CAST] ' . $_data['uuid'] . ' :: ' . implode(', ', $updatedFields));
            if (isset($_data['sync']) && is_array($_data['sync'])) {
                try {
                    $updttscast->applySync($_data['sync']);
                } catch (Exception $e) {  // une fiche en erreur ne doit pas interrompre la mise à jour des autres équipements
                    log::add('ttscast', 'error', '[SYNC] ' . $updttscast->getHumanName() . ' :: ' . $e->getMessage());
                }
            }
        }
    }

    // Synchronisation de la fiche par le démon (cycle ScheduleMode) : met à jour le nom, l'adresse et le port s'ils ont changé, sans
    // toucher à « Mis à jour via », au dernier Scan ni au nom de l'équipement. Sauvegarde uniquement en cas de changement, tracé
    // dans « Dernière synchronisation » (lastSync), et dans le centre de messages selon les options du plugin
    public function applySync($_sync) {
        $labels = array(
            'friendly_name' => __('nom', __FILE__),
            'host' => __('adresse', __FILE__),
            'port' => __('port', __FILE__)
        );
        // L'adresse et le port sont mis à jour ensemble ou pas du tout : quand un groupe est déplacé sur une autre enceinte, les deux
        // changent, et un port seul ne correspondrait pas à l'adresse de la fiche. L'adresse suit la même règle que le Scan : une
        // adresse IP est remplacée, un nom d'hôte saisi par l'utilisateur est conservé (et le port avec lui)
        $currentHost = (string) $this->getConfiguration('host', '');
        $newHost = isset($_sync['host']) ? self::normalizeHostAddress($_sync['host']) : false;
        $applyAddress = $newHost !== false && ($currentHost == '' || filter_var(trim($currentHost, '[]'), FILTER_VALIDATE_IP) !== false);
        $changes = array();
        foreach ($labels as $key => $label) {
            if (!isset($_sync[$key]) || $_sync[$key] === '') {
                continue;
            }
            if (($key == 'host' || $key == 'port') && !$applyAddress) {
                continue;
            }
            $current = (string) $this->getConfiguration($key, '');
            $new = ($key == 'host') ? $newHost : (string) $_sync[$key];
            if ($current === $new) {
                continue;
            }
            $this->setConfiguration($key, $new);
            $changes[] = $label . ' ' . ($current === '' ? __('(vide)', __FILE__) : $current) . ' → ' . $new;
        }
        if (count($changes) == 0) {
            return false;
        }
        $this->setConfiguration('lastSync', date('d/m/Y - H:i:s'));
        $this->save();
        $text = $this->getHumanName() . ' : ' . implode(', ', $changes);
        log::add(__CLASS__, 'info', '[SYNC] ' . $text);
        // Par défaut sans message pour un groupe : Google change régulièrement l'enceinte qui l'héberge
        $isGroup = ($this->getConfiguration('cast_type', '') == 'group');
        if (config::byKey($isGroup ? 'syncMessageGroups' : 'syncMessageDevices', __CLASS__, $isGroup ? '0' : '1') == '1') {
            message::add(__CLASS__, '[Synchro] ' . $text);
        }
        return true;
    }

    public static function realtimeUpdateCast($_data)
    {
        if (!isset($_data['uuid'])) {
            log::add('ttscast', 'warning', '[REALTIME][CAST] Information manquante (UUID) pour mettre à jour l\'équipement');
            return false;
        }
        if (!isset($_data['status_type'])) {
            log::add('ttscast', 'warning', '[REALTIME][CAST] Information manquante (Status_Type) pour mettre à jour l\'équipement');
            return false;
        }
        $rtcast = ttscast::byLogicalId($_data['uuid'], 'ttscast');
        if (!is_object($rtcast)) {
            log::add('ttscast', 'warning', '[REALTIME][CAST] Équipement introuvable dans Jeedom (UUID : ' . $_data['uuid'] . ') — il a peut-être été supprimé. Relancez un scan pour mettre à jour la liste des équipements.');
            return false;
        }
        else {
            $updatedFields = array();
            foreach($rtcast->getCmd('info') as $cmd) {
                $logicalId = $cmd->getLogicalId();
                if (key_exists($logicalId, $_data)) {
                    $cmd->event($_data[$logicalId]);
                    $updatedFields[] = $logicalId . '=' . $_data[$logicalId];
                } else {
                    continue;
                }
            }
            log::add('ttscast', 'debug', '[REALTIME][CAST] ' . $_data['uuid'] . ' (' . $_data['status_type'] . ') :: ' . implode(', ', $updatedFields));
        }
    }

    public static function sendOnStartCastToDaemon()
    {
        log::add('ttscast', 'info', '[SendOnStart] Envoi équipements TTSCast actifs');
        $i = 0;
        while ($i < 10) {
            $deamon_info = self::deamon_info();
            if ($deamon_info['state'] == 'ok') {
                break;
            }
            sleep(1);
            $i++;
        }
        if ($i >= 10) {
            log::add('ttscast', 'error', '[SendOnStart] Démon non lancé (>10s) :: KO');
            return false;
        }
        foreach(self::byType('ttscast', false) as $eqLogic) {
            // Ignorer les équipements virtuels IA
            if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                continue;
            }
            
            if ($eqLogic->getIsEnable()) {
                /** @var ttscast $eqLogic */
                $eqLogic->enableCastToDaemon();
            }
            else {
                /** @var ttscast $eqLogic */
                $eqLogic->disableCastToDaemon();
            }   
        }
    }

    public function enableCastToDaemon()
    {
        if (in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
            return;
        }
        if ($this->getLogicalId() != '') {
            $value = array(
                'cmd' => 'addcast',
                'uuid' => $this->getLogicalId(),
                'host' => $this->getConfiguration('host'),
                'friendly_name' => $this->getConfiguration('friendly_name')
            );
            self::sendToDaemon($value);
        }

    }

    public function disableCastToDaemon($_setOffline = true)
    {
        if (in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
            return;
        }
        if ($this->getLogicalId() != '') {
            $value = array(
                'cmd' => 'removecast',
                'uuid' => $this->getLogicalId(),
                'host' => $this->getConfiguration('host'),
                'friendly_name' => $this->getConfiguration('friendly_name')
            );
            self::sendToDaemon($value);
        }
        // Équipement désactivé : le démon le déconnecte, et cron5 ne traite que les équipements actifs -> passage hors ligne ici.
        // Inutile à la suppression ($_setOffline = false depuis preRemove).
        if ($_setOffline) {
            $cmd = $this->getCmd('info', 'online');
            if (is_object($cmd)) {
                $cmd->event('0');
            }
        }
    }

    public function getRadioList()
    {
        $radiosReturn = '';
        try {
            if (!file_exists(dirname(__FILE__) . '/../../data/radios/radios.json')) {
                log::add('ttscast', 'error', '[getRadioList] Radios File Missing :: KO');
                return $radiosReturn;
            }
            $radiosJson = json_decode(file_get_contents(dirname(__FILE__) . "/../../data/radios/radios.json"), true);
            if (!is_array($radiosJson)) {
                log::add('ttscast', 'error', '[getRadioList] Impossible de décoder le fichier radios.json :: KO');
                return $radiosReturn;
            }

            $radiosArray = array();
            foreach ($radiosJson as $radioId => $radioData) {
                $radiosArray[$radioId] = $radioData['title'];
            }
            ksort($radiosArray);

            foreach ($radiosArray as $radioId => $radioTitle) {
                $radiosReturn .= $radioId . '|' . $radioTitle . ';';
            }
            $radiosReturn = trim($radiosReturn, ";");

        } catch (Exception $e) {
            log::add('ttscast', 'error', '[getRadioList] Radio Listing ERROR :: ' . $e->getMessage());
        }
        return $radiosReturn;
    }

    public function getCustomRadioList()
    {
        $customRadiosReturn = '';
        try {
            if (!file_exists(dirname(__FILE__) . '/../../data/radios/custom/radios.json')) {
                log::add('ttscast', 'warning', '[getCustomRadioList] Custom Radios :: No Custom File');
                return $customRadiosReturn;
            }
            $customRadiosJson = json_decode(file_get_contents(dirname(__FILE__) . "/../../data/radios/custom/radios.json"), true);
            if (!is_array($customRadiosJson)) {
                log::add('ttscast', 'error', '[getCustomRadioList] Impossible de décoder le fichier radios.json :: KO');
                return $customRadiosReturn;
            }

            $customRadiosArray = array();
            foreach ($customRadiosJson as $radioId => $radioData) {
                $customRadiosArray[$radioId] = $radioData['title'];
            }
            ksort($customRadiosArray);

            foreach ($customRadiosArray as $radioId => $radioTitle) {
                $customRadiosReturn .= $radioId . '|' . $radioTitle . ';';
            }
            $customRadiosReturn = trim($customRadiosReturn, ";");

        } catch (Exception $e) {
            log::add('ttscast', 'error', '[getCustomRadioList] Custom Radios Listing ERROR :: ' . $e->getMessage());
        }
        return $customRadiosReturn;
    }

    public function getSoundList()
    {
        $filesReturn = '';
        try {
            $filesArray = array();
            foreach (glob(dirname(__FILE__) . '/../../data/media/*.{mp3,wav,ogg,opus,flac}', GLOB_BRACE) as $fileName) {
                $filesArray[pathinfo($fileName, PATHINFO_BASENAME)] = ucwords(str_replace(["_", "-"], " ", pathinfo($fileName, PATHINFO_FILENAME)));
            }
            natsort($filesArray);
            foreach ($filesArray as $filePath => $fileName) {
                $filesReturn .= $filePath . '|' . $fileName . ';';
            }
            $filesReturn = trim($filesReturn, ";");
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[getSoundList] Sound Listing ERROR :: ' . $e->getMessage());
        }
        return $filesReturn;
    }

    public function getCustomSoundList()
    {
        $filesReturn = '';
        try {
            $filesArray = array();
            foreach (glob(dirname(__FILE__) . '/../../data/media/custom/*.{mp3,wav,ogg,opus,flac}', GLOB_BRACE) as $fileName) {
                $filesArray[pathinfo($fileName, PATHINFO_BASENAME)] = ucwords(str_replace(["_", "-"], " ", pathinfo($fileName, PATHINFO_FILENAME)));
            }
            natsort($filesArray);
            foreach ($filesArray as $filePath => $fileName) {
                $filesReturn .= $filePath . '|' . $fileName . ';';
            }
            $filesReturn = trim($filesReturn, ";");
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[getCustomSoundList] Custom Sound Listing ERROR :: ' . $e->getMessage());
        }
        return $filesReturn;
    }

    public static function updateRadioList()
    {
        try {
            foreach(self::byType('ttscast', false) as $eqLogic) {
                // Ignorer les équipements virtuels IA
                if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                    continue;
                }
                $cmd = $eqLogic->getCmd(null, 'radios');
                if (is_object($cmd)) {
                    /** @var ttscast $eqLogic */
                    $radioList = $eqLogic->getRadioList();
                    $cmd->setConfiguration('listValue', $radioList);
                    $cmd->save();
                }
            }
            log::add('ttscast', 'info', '[updateRadioList] Radio List Update :: OK ');
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[updateRadioList] Radio Update ERROR :: ' . $e->getMessage());
        }
    }

    public static function updateCustomRadioList()
    {
        try {
            foreach(self::byType('ttscast', false) as $eqLogic) {
                // Ignorer les équipements virtuels IA
                if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                    continue;
                }
                $cmd = $eqLogic->getCmd(null, 'customradios');
                if (is_object($cmd)) {
                    /** @var ttscast $eqLogic */
                    $customRadioList = $eqLogic->getCustomRadioList();
                    $cmd->setConfiguration('listValue', $customRadioList);
                    $cmd->save();
                }
            }
            log::add('ttscast', 'info', '[updateCustomRadioList] CustomRadio List Update :: OK ');
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[updateCustomRadioList] CustomRadio Update ERROR :: ' . $e->getMessage());
        }
    }

    public static function updateSoundList()
    {
        try {
            foreach(self::byType('ttscast', false) as $eqLogic) {
                // Ignorer les équipements virtuels IA
                if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                    continue;
                }
                $cmd = $eqLogic->getCmd(null, 'sounds');
                if (is_object($cmd)) {
                    /** @var ttscast $eqLogic */
                    $soundList = $eqLogic->getSoundList();
                    $cmd->setConfiguration('listValue', $soundList);
                    $cmd->save();
                }
            }
            log::add('ttscast', 'info', '[updateSoundList] Sound List Update :: OK ');
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[updateSoundList] Sound Update ERROR :: ' . $e->getMessage());
        }
    }

    public static function updateCustomSoundList()
    {
        try {
            foreach(self::byType('ttscast', false) as $eqLogic) {
                // Ignorer les équipements virtuels IA
                if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                    continue;
                }
                $cmd = $eqLogic->getCmd(null, 'customsounds');
                if (is_object($cmd)) {
                    /** @var ttscast $eqLogic */
                    $customSoundList = $eqLogic->getCustomSoundList();
                    $cmd->setConfiguration('listValue', $customSoundList);
                    $cmd->save();
                }
            }
            log::add('ttscast', 'info', '[updateCustomSoundList] Custom Sound List Update :: OK ');
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[updateCustomSoundList] Custom Sound Update ERROR :: ' . $e->getMessage());
        }
    }

    public function cleanupFileName($name)
    {
        $name = trim(strtolower($name));
        $name = sanitizeAccent($name);
        $name = str_replace([' ', '-'], '_', $name);
        $name = preg_replace('/[^a-z0-9_]/i', '', $name);
        return $name;
    }

    public function getImage()
    {
        // Icône spécifique pour les équipements virtuels IA
        if (in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
            if (file_exists(__DIR__ . "/../../data/images/ai_stats.png")) {
                return 'plugins/ttscast/data/images/ai_stats.png';
            }
            return parent::getImage();
        }
        
        $model = $this->getConfiguration('model_name');
        if ($model != '') {
            $model = ttscast::cleanupFileName($model);
            if (file_exists(__DIR__ . "/../../data/images/models/{$model}.png")) {
                return "plugins/ttscast/data/images/models/{$model}.png";
            }
            log::add(__CLASS__, 'info', "[GetImage] No Image available for {$model}");
        }
        return parent::getImage();
    }

    /* ************************ Static Methods : JEEDOM *************************** */

    /*
     * Fonction exécutée automatiquement toutes les minutes par Jeedom
    public static function cron() {}
    */

    
    // * Fonction exécutée automatiquement toutes les 5 minutes par Jeedom
    public static function cron5() {
        $currentTime = time();
        foreach(self::byType('ttscast', true) as $eqLogic) {
            // Ignorer les équipements virtuels IA
            if (in_array($eqLogic->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
                continue;
            }
            
            $lastSchedule = $eqLogic->getCmd('info', 'lastschedulets');
            if (!is_object($lastSchedule)) {
                continue;
            }
            
            if ($currentTime - intval($lastSchedule->execCmd()) >= 180) {
                log::add('ttscast', 'debug', '[CRON5][ONLINE] TTSCast :: ' . $eqLogic->getConfiguration('friendly_name') . ' is OFFLINE');
                $cmd = $eqLogic->getCmd('info', 'online');
                if (is_object($cmd)) {
                    $cmd->event('0');
                }
                // TODO Envoyer l'event au démon pour désactiver ce cast   
            }
        }   

    }
    

    /*
     * Fonction exécutée automatiquement toutes les 10 minutes par Jeedom
    public static function cron10() {}
    */

    /*
     * Fonction exécutée automatiquement toutes les 15 minutes par Jeedom
    public static function cron15() {}
    */

    /*
     * Fonction exécutée automatiquement toutes les 30 minutes par Jeedom
    public static function cron30() {}
    */

    /*
     * Fonction exécutée automatiquement toutes les heures par Jeedom
    public static function cronHourly() {}
    */

    // Fonction exécutée automatiquement tous les jours par Jeedom
    public static function cronDaily() {
        try {
            $nbdays = config::byKey('ttsPurgeCacheDays', 'ttscast', '10');
            if ($nbdays != '') {
                ttscast::purgeTTSCache($nbdays);
            }
        } catch (Exception $e) {
            log::add('ttscast', 'error', '[Cron Daily] Purge Cache ERROR :: ' . $e->getMessage());
        }
    }

    /*
     * Permet de déclencher une action avant modification d'une variable de configuration du plugin
     * Exemple avec la variable "param3"
    public static function preConfig_param3( $value ) {
        // do some checks or modify on $value
        return $value;
    }
    */

    /*
     * Permet de déclencher une action après modification d'une variable de configuration du plugin
     * Exemple avec la variable "param3"
    public static function postConfig_param3($value) {
        // no return value
    }
    */

    // Mise à jour des dépendances Python attendues lors du changement de moteur TTS
    public static function postConfig_ttsEngine($value) {
        self::getPythonDepFromRequirements();
        // Invalider le cache Jeedom du badge dépendances pour forcer un rechargement réel
        $cache = cache::byKey('dependancy' . __CLASS__);
        $cache->remove();
    }

    /**
     * Gère l'équipement virtuel TTSCast AI Stats en fonction de l'activation de l'IA
     */
    public static function manageAIEquipments() {
        $aiEnabled = config::byKey('ttsAIEnable', 'ttscast', '0');

        // --- TTSCast_AI_Stats (métriques tokens) ---
        $statsEq = self::byLogicalId('TTSCast_AI_Stats', 'ttscast');
        
        if ($aiEnabled == '1') {
            // L'IA est activée, créer ou mettre à jour l'équipement de stats
            if (!is_object($statsEq)) {
                log::add('ttscast', 'info', '[AI Stats] Création de l\'équipement virtuel TTSCast AI Stats');
                $statsEq = new ttscast();
                $statsEq->setLogicalId('TTSCast_AI_Stats');
                $statsEq->setName('TTSCast - Stats IA');
                $statsEq->setEqType_name('ttscast');
                $statsEq->setIsEnable(1);
                $statsEq->setIsVisible(1);
                $statsEq->save();
            }
            
            // Créer/mettre à jour les commandes de tokens
            $orderCmd = 1;
            
            // Configuration display commune pour les commandes de tokens
            $tokenDisplayConfig = [
                'showNameOndashboard' => '1',
                'showNameOnmobile' => '1',
                'showIconAndNamedashboard' => '1',
                'showIconAndNamemobile' => '1',
                'showStatsOndashboard' => '1',
                'showStatsOnmobile' => '1',
                'graphType' => 'column',
                'groupingType' => '',
                'graphDerive' => '0',
                'graphStep' => '0'
            ];
            
            // Configuration commune pour les commandes de tokens
            $tokenConfig = [
                'historizeMode' => 'none',
                'history::smooth' => '-1',
                'historyPurge' => '-6 month',
                'repeatEventManagement' => 'always'
            ];
            
            // Commande: Tokens d'entrée
            $cmd = $statsEq->getCmd(null, 'ai_tokens_input');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Tokens IA Entrée', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_tokens_input');
                $cmd->setType('info');
                $cmd->setSubType('numeric');
                $cmd->setUnite('Tokens');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-arrow-circle-down"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Tokens de sortie
            $cmd = $statsEq->getCmd(null, 'ai_tokens_output');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Tokens IA Sortie', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_tokens_output');
                $cmd->setType('info');
                $cmd->setSubType('numeric');
                $cmd->setUnite('Tokens');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-arrow-circle-up"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Tokens de réflexion (thinking)
            $cmd = $statsEq->getCmd(null, 'ai_tokens_thoughts');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Tokens IA Réflexion', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_tokens_thoughts');
                $cmd->setType('info');
                $cmd->setSubType('numeric');
                $cmd->setUnite('Tokens');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-brain"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Recherches Google (grounding), facturées à part par Google
            $cmd = $statsEq->getCmd(null, 'ai_google_searches');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Recherches Google IA', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_google_searches');
                $cmd->setType('info');
                $cmd->setSubType('numeric');
                $cmd->setUnite('Recherches');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-search"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Tokens total
            $cmd = $statsEq->getCmd(null, 'ai_tokens_total');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Tokens IA Total', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_tokens_total');
                $cmd->setType('info');
                $cmd->setSubType('numeric');
                $cmd->setUnite('Tokens');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-calculator"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Tokens cache
            // $cmd = $statsEq->getCmd(null, 'ai_cache_tokens');
            // if (!is_object($cmd)) {
            //     $cmd = new ttscastCmd();
            //     $cmd->setName(__('Tokens Cache', __FILE__));
            //     $cmd->setEqLogic_id($statsEq->getId());
            //     $cmd->setLogicalId('ai_cache_tokens');
            //     $cmd->setType('info');
            //     $cmd->setSubType('numeric');
            //     $cmd->setUnite('Tokens');
            //     $cmd->setIsVisible(1);
            //     $cmd->setIsHistorized(1);
            //     
            //     foreach ($tokenDisplayConfig as $key => $value) {
            //         $cmd->setDisplay($key, $value);
            //     }
            //     $cmd->setDisplay('icon', '<i class="fas fa-database"></i>');
            //     
            //     foreach ($tokenConfig as $key => $value) {
            //         $cmd->setConfiguration($key, $value);
            //     }
            //     
            //     $cmd->setTemplate('dashboard', 'core::tile');
            //     $cmd->setTemplate('mobile', 'core::tile');
            //     $cmd->setOrder($orderCmd++);
            //     $cmd->save();
            // }
            
            // Commande: Tokens outils
            // $cmd = $statsEq->getCmd(null, 'ai_tool_tokens');
            // if (!is_object($cmd)) {
            //     $cmd = new ttscastCmd();
            //     $cmd->setName(__('Tokens Outils', __FILE__));
            //     $cmd->setEqLogic_id($statsEq->getId());
            //     $cmd->setLogicalId('ai_tool_tokens');
            //     $cmd->setType('info');
            //     $cmd->setSubType('numeric');
            //     $cmd->setUnite('Tokens');
            //     $cmd->setIsVisible(1);
            //     $cmd->setIsHistorized(1);
            //     
            //     foreach ($tokenDisplayConfig as $key => $value) {
            //         $cmd->setDisplay($key, $value);
            //     }
            //     $cmd->setDisplay('icon', '<i class="fas fa-wrench"></i>');
            //     
            //     foreach ($tokenConfig as $key => $value) {
            //         $cmd->setConfiguration($key, $value);
            //     }
            //     
            //     $cmd->setTemplate('dashboard', 'core::tile');
            //     $cmd->setTemplate('mobile', 'core::tile');
            //     $cmd->setOrder($orderCmd++);
            //     $cmd->save();
            // }
            
            // Commande: Tokens réflexion
            // $cmd = $statsEq->getCmd(null, 'ai_thoughts_tokens');
            // if (!is_object($cmd)) {
            //     $cmd = new ttscastCmd();
            //     $cmd->setName(__('Tokens Réflexion', __FILE__));
            //     $cmd->setEqLogic_id($statsEq->getId());
            //     $cmd->setLogicalId('ai_thoughts_tokens');
            //     $cmd->setType('info');
            //     $cmd->setSubType('numeric');
            //     $cmd->setUnite('Tokens');
            //     $cmd->setIsVisible(1);
            //     $cmd->setIsHistorized(1);
            //     
            //     foreach ($tokenDisplayConfig as $key => $value) {
            //         $cmd->setDisplay($key, $value);
            //     }
            //     $cmd->setDisplay('icon', '<i class="fas fa-brain"></i>');
            //     
            //     foreach ($tokenConfig as $key => $value) {
            //         $cmd->setConfiguration($key, $value);
            //     }
            //     
            //     $cmd->setTemplate('dashboard', 'core::tile');
            //     $cmd->setTemplate('mobile', 'core::tile');
            //     $cmd->setOrder($orderCmd++);
            //     $cmd->save();
            // }
            
            // Commande: Raison de fin
            $cmd = $statsEq->getCmd(null, 'ai_finish_reason');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Msg Retour IA', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_finish_reason');
                $cmd->setType('info');
                $cmd->setSubType('string');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(0);
                
                $cmd->setDisplay('showNameOndashboard', 1);
                $cmd->setDisplay('showNameOnmobile', 1);
                $cmd->setDisplay('icon', '<i class="fas fa-flag-checkered"></i>');
                
                $cmd->setTemplate('dashboard', 'core::tile');
                $cmd->setTemplate('mobile', 'core::tile');
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            // Commande: Score de confiance moyen
            // $cmd = $statsEq->getCmd(null, 'ai_avg_logprobs');
            // if (!is_object($cmd)) {
            //     $cmd = new ttscastCmd();
            //     $cmd->setName(__('Confiance IA', __FILE__));
            //     $cmd->setEqLogic_id($statsEq->getId());
            //     $cmd->setLogicalId('ai_avg_logprobs');
            //     $cmd->setType('info');
            //     $cmd->setSubType('numeric');
            //     $cmd->setIsVisible(1);
            //     $cmd->setIsHistorized(1);
            //     
            //     foreach ($tokenDisplayConfig as $key => $value) {
            //         $cmd->setDisplay($key, $value);
            //     }
            //     $cmd->setDisplay('icon', '<i class="fas fa-chart-line"></i>');
            //     
            //     foreach ($tokenConfig as $key => $value) {
            //         $cmd->setConfiguration($key, $value);
            //     }
            //     
            //     $cmd->setTemplate('dashboard', 'core::tile');
            //     $cmd->setTemplate('mobile', 'core::tile');
            //     $cmd->setOrder($orderCmd++);
            //     $cmd->save();
            // }
            
            // Commande: Sécurité bloquée
            $cmd = $statsEq->getCmd(null, 'ai_safety_blocked');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Réponse IA Bloquée', __FILE__));
                $cmd->setEqLogic_id($statsEq->getId());
                $cmd->setLogicalId('ai_safety_blocked');
                $cmd->setType('info');
                $cmd->setSubType('binary');
                $cmd->setIsVisible(1);
                $cmd->setIsHistorized(1);
                
                foreach ($tokenDisplayConfig as $key => $value) {
                    $cmd->setDisplay($key, $value);
                }
                $cmd->setDisplay('icon', '<i class="fas fa-shield-alt"></i>');
                
                foreach ($tokenConfig as $key => $value) {
                    $cmd->setConfiguration($key, $value);
                }
                
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            }
            
            log::add('ttscast', 'debug', '[AI Stats] Équipement virtuel TTSCast AI Stats configuré');
        } else {
            if (is_object($statsEq)) {
                log::add('ttscast', 'info', '[AI] Désactivation TTSCast_AI_Stats (IA désactivée)');
                $statsEq->setIsEnable(0);
                $statsEq->save();
            }
        }

        // --- TTSCast_AI (équipement reformulation) ---
        $aiEq = self::byLogicalId('TTSCast_AI', 'ttscast');

        if ($aiEnabled == '1') {
            if (!is_object($aiEq)) {
                log::add('ttscast', 'info', '[AI] Création de l\'équipement virtuel TTSCast_AI');
                $aiEq = new ttscast();
                $aiEq->setLogicalId('TTSCast_AI');
                $aiEq->setName('TTSCast - IA');
                $aiEq->setEqType_name('ttscast');
                $aiEq->setIsEnable(1);
                $aiEq->setIsVisible(1);
                $aiEq->save();
            } elseif (!$aiEq->getIsEnable()) {
                $aiEq->setIsEnable(1);
                $aiEq->save();
            }

            $orderCmd = 1;

            // ai_reformat (action/message)
            $cmd = $aiEq->getCmd(null, 'ai_reformat');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Reformuler IA', __FILE__));
                $cmd->setEqLogic_id($aiEq->getId());
                $cmd->setLogicalId('ai_reformat');
                $cmd->setType('action');
                $cmd->setSubType('message');
                $cmd->setIsVisible(1);
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }

            // ai_reformat_message (info/string)
            $cmd = $aiEq->getCmd(null, 'ai_reformat_message');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Message IA', __FILE__));
                $cmd->setEqLogic_id($aiEq->getId());
                $cmd->setLogicalId('ai_reformat_message');
                $cmd->setType('info');
                $cmd->setSubType('string');
                $cmd->setIsVisible(1);
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }

            // ai_reformat_input (info/string)
            $cmd = $aiEq->getCmd(null, 'ai_reformat_input');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Message pré-IA', __FILE__));
                $cmd->setEqLogic_id($aiEq->getId());
                $cmd->setLogicalId('ai_reformat_input');
                $cmd->setType('info');
                $cmd->setSubType('string');
                $cmd->setIsVisible(1);
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }

            log::add('ttscast', 'debug', '[AI] Équipement virtuel TTSCast_AI configuré');
        } else {
            if (is_object($aiEq)) {
                log::add('ttscast', 'info', '[AI] Désactivation TTSCast_AI (IA désactivée)');
                $aiEq->setIsEnable(0);
                $aiEq->save();
            }
        }
    }

    /**
     * Action après modification de la configuration ttsAIEnable
     */
    public static function postConfig_ttsAIEnable($value) {
        self::manageAIEquipments();
    }

    /*
   * Permet d'indiquer des éléments supplémentaires à remonter dans les informations de configuration
   * lors de la création semi-automatique d'un post sur le forum community
   public static function getConfigForCommunity() {
      return "les infos essentiel de mon plugin";
   }
   */

    /*     * *********************Méthodes d'instance************************* */

    // Fonction exécutée automatiquement avant la création de l'équipement
    public function preInsert() {
    }

    // Fonction exécutée automatiquement après la création de l'équipement
    public function postInsert() {
    }

    // Fonction exécutée automatiquement avant la mise à jour de l'équipement
    public function preUpdate() {
    }

    // Fonction exécutée automatiquement après la mise à jour de l'équipement
    public function postUpdate() {
    }

    // Fonction exécutée automatiquement avant la sauvegarde (création ou mise à jour) de l'équipement
    public function preSave() {
        if (in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
            return;
        }
        // Adresse modifiable sur la page de l'équipement : contrôlée uniquement si elle a changé (les adresses issues du scan sont toujours valides)
        $host = trim($this->getConfiguration('host', ''));
        $previous = ($this->getId() != '') ? eqLogic::byId($this->getId()) : null;
        if ($host != '' && (!is_object($previous) || $previous->getConfiguration('host', '') != $host)) {
            $normalized = self::normalizeHostAddress($host);
            if ($normalized === false) {
                throw new Exception(__('Adresse invalide (adresse IP ou nom d\'hôte attendu ; les adresses link-local ne sont pas acceptées)', __FILE__) . ' : ' . $host);
            }
            $this->setConfiguration('host', $normalized);
        }
    }

    // Fonction exécutée automatiquement après la sauvegarde (création ou mise à jour) de l'équipement
    public function postSave() {
        // Ignorer les équipements virtuels IA (leurs commandes sont gérées dans manageAIEquipments)
        if (in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI'])) {
            // Bloquer la réactivation manuelle de TTSCast_AI si l'IA est désactivée
            if ($this->getLogicalId() === 'TTSCast_AI' && $this->getIsEnable() == 1) {
                $aiEnabled = config::byKey('ttsAIEnable', 'ttscast', '0');
                if ($aiEnabled != '1') {
                    \DB::Prepare('UPDATE eqLogic SET `isEnable`=:enable WHERE `id`=:id', ['enable' => 0, 'id' => $this->getId()], \DB::FETCH_TYPE_ROW);
                    message::add('ttscast', __('TTSCast - IA ne peut pas être activé manuellement. Activez l\'IA dans la configuration du plugin (IA Générative).', __FILE__));
                }
            }
            return;
        }
        
        $orderCmd = 1;

        $cmd = $this->getCmd(null, 'refresh');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Rafraîchir', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('refresh');
            $cmd->setType('action');
            $cmd->setSubType('other');    
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }
        
        $cmd = $this->getCmd(null, 'refreshcast');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Rafraîchir Cast', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('refreshcast');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'online');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('En Ligne', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('online');
            $cmd->setType('info');
            $cmd->setSubType('binary');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }
        
        $cmd = $this->getCmd(null, 'is_idle');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Idle', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('is_idle');
            $cmd->setType('info');
            $cmd->setSubType('binary');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'is_busy');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Busy', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('is_busy');
            $cmd->setType('info');
            $cmd->setSubType('binary');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'volume_level');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Volume', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('volume_level');
            $cmd->setType('info');
            $cmd->setSubType('numeric');
            $cmd->setUnite('%');
            $cmd->setConfiguration('minValue', 0);
            $cmd->setConfiguration('maxValue', 100);
            $cmd->setTemplate('dashboard', 'core::tile');
            $cmd->setTemplate('mobile', 'core::tile');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }
        $volumeLevelId = $cmd->getId();

        $cmd = $this->getCmd(null, 'volumeset');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Volume Set', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('volumeset');
            $cmd->setType('action');
            $cmd->setSubType('slider');
            $cmd->setIsVisible(1);
            $cmd->setTemplate('dashboard', 'core::value');
            $cmd->setTemplate('mobile', 'core::value');
            $cmd->setValue($volumeLevelId);
            $cmd->setConfiguration('minValue', 0);
            $cmd->setConfiguration('maxValue', 100);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'volume_muted');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Mute', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('volume_muted');
            $cmd->setType('info');
            $cmd->setSubType('binary');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }
        $mute_cmd_id = $cmd->getId();

        $cmd = $this->getCmd(null, 'mute_on');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Mute On', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('mute_on');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-volume-mute"></i>');
            $cmd->setValue($mute_cmd_id);
            $cmd->setIsVisible(1);
            $cmd->setTemplate('dashboard', 'core::toggle');
            $cmd->setTemplate('mobile', 'core::toggle');
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'mute_off');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Mute Off', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('mute_off');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-volume-off"></i>');
            $cmd->setValue($mute_cmd_id);
            $cmd->setIsVisible(1);
            $cmd->setTemplate('dashboard', 'core::toggle');
            $cmd->setTemplate('mobile', 'core::toggle');
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'volumedown');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Volume Down', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('volumedown');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-volume-down"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'volumeup');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Volume Up', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('volumeup');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-volume-up"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_previous');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Previous', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_previous');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-step-backward"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_rewind');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Rewind', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_rewind');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-backward"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_play');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Play', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_play');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-play"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_pause');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Pause', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_pause');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-pause"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_stop');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Stop', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_stop');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-stop"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_next');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Next', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_next');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-step-forward"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'media_quit');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media Quit', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media_quit');
            $cmd->setType('action');
            $cmd->setSubType('other');
            $cmd->setDisplay('icon', '<i class="fas fa-eject"></i>');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'lastschedule');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Schedule LastTime', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('lastschedule');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'lastschedulets');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Schedule LastTime (TS)', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('lastschedulets');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'player_state');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media State', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('player_state');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'playback_owner');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Playback Owner', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('playback_owner');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'display_name');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast App Name', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('display_name');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'app_id');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast App Id', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('app_id');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'session_id');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Session Id', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('session_id');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'status_text');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Status Text', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('status_text');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        // Commandes IA (créées uniquement si l'IA est activée globalement)
        if (config::byKey('ttsAIEnable', 'ttscast', '0') == '1') {
            $cmd = $this->getCmd(null, 'tts_last_message');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('TTS Last Message', __FILE__));
                $cmd->setEqLogic_id($this->getId());
                $cmd->setLogicalId('tts_last_message');
                $cmd->setType('info');
                $cmd->setSubType('string');
                $cmd->setDisplay('forceReturnLineBefore', '1');
                $cmd->setDisplay('forceReturnLineAfter', '1');
                $cmd->setIsVisible(0);
                $cmd->setIsHistorized(0);
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }
        }

        $cmd = $this->getCmd(null, 'title');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Title', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('title');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'artist');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Artist', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('artist');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'album_name');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Album', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('album_name');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'duration');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Duration', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('duration');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'current_time');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media CurrentTime', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('current_time');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'content_type');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Type', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('content_type');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'stream_type');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Stream Type', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('stream_type');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'last_updated');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Updated', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('last_updated');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'image');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Cast Media Image', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('image');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setTemplate('dashboard', 'ttscast::cast-image');
            $cmd->setTemplate('mobile', 'ttscast::cast-image');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setDisplay('showNameOndashboard', '0');
            $cmd->setDisplay('showNameOnmobile', '0');
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'tts');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('TTS', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('tts');
            $cmd->setType('action');
            $cmd->setSubType('message');
            $cmd->setIsVisible(1);
            $cmd->setDisplay('parameters', array("title_placeholder" => "Options", "message_placeholder" => "TTS"));
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        if ($this->getConfiguration('cast_type', '') == 'cast') {
            $cmd = $this->getCmd(null, 'youtube');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('YouTube', __FILE__));
                $cmd->setEqLogic_id($this->getId());
                $cmd->setLogicalId('youtube');
                $cmd->setType('action');
                $cmd->setSubType('message');
                $cmd->setIsVisible(0);
                $cmd->setDisplay('parameters', array("title_placeholder" => "Options", "message_placeholder" => "Vidéo Id"));
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }

            $cmd = $this->getCmd(null, 'dashcast');
            if (!is_object($cmd)) {
                $cmd = new ttscastCmd();
                $cmd->setName(__('Web', __FILE__));
                $cmd->setEqLogic_id($this->getId());
                $cmd->setLogicalId('dashcast');
                $cmd->setType('action');
                $cmd->setSubType('message');
                $cmd->setIsVisible(0);
                $cmd->setDisplay('parameters', array("title_placeholder" => "Options", "message_placeholder" => "Page Web (URL)"));
                $cmd->setOrder($orderCmd++);
                $cmd->save();
            } else {
                $orderCmd++;
            }
        }

        $cmd = $this->getCmd(null, 'media');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Media', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('media');
            $cmd->setType('action');
            $cmd->setSubType('message');
            $cmd->setIsVisible(0);
            $cmd->setDisplay('parameters', array("title_placeholder" => "Options", "message_placeholder" => "Media"));
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'radios');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Radios', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('radios');
            $cmd->setType('action');
            $cmd->setSubType('select');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $radioList = $this->getRadioList();
            $cmd->setConfiguration('listValue', $radioList);
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'customradios');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Custom Radios', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('customradios');
            $cmd->setType('action');
            $cmd->setSubType('select');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $customRadioList = $this->getCustomRadioList();
            $cmd->setConfiguration('listValue', $customRadioList);
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'sounds');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Sounds', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('sounds');
            $cmd->setType('action');
            $cmd->setSubType('select');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $soundList = $this->getSoundList();
            $cmd->setConfiguration('listValue', $soundList);
            $cmd->setIsVisible(1);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'customsounds');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Custom Sounds', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('customsounds');
            $cmd->setType('action');
            $cmd->setSubType('select');
            $customSoundList = $this->getCustomSoundList();
            $cmd->setConfiguration('listValue', $customSoundList);
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'start_app');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Start App', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('start_app');
            $cmd->setType('action');
            $cmd->setSubType('message');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setDisplay('parameters', array("title_placeholder" => "Options", "message_placeholder" => "App Id"));
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        $cmd = $this->getCmd(null, 'customcmd');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Custom Cmd', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('customcmd');
            $cmd->setType('action');
            $cmd->setSubType('message');
            $cmd->setDisplay('forceReturnLineBefore', '1');
            $cmd->setDisplay('forceReturnLineAfter', '1');
            $cmd->setIsVisible(0);
            $cmd->setDisplay('parameters', array("title_disable" => "1", "title_placeholder" => "Options", "message_placeholder" => "Custom Cmd"));
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        // Chemins par lesquels l'équipement est actuellement vu : mDNS, IP, mDNS + IP ou Aucun (mis à jour par le scan programmé du démon)
        $cmd = $this->getCmd(null, 'discovery');
        if (!is_object($cmd)) {
            $cmd = new ttscastCmd();
            $cmd->setName(__('Découverte', __FILE__));
            $cmd->setEqLogic_id($this->getId());
            $cmd->setLogicalId('discovery');
            $cmd->setType('info');
            $cmd->setSubType('string');
            $cmd->setIsVisible(0);
            $cmd->setOrder($orderCmd++);
            $cmd->save();
        } else {
            $orderCmd++;
        }

        if ($this->getIsEnable()) {
            $this->enableCastToDaemon();
        } else {
            $this->disableCastToDaemon();
        }
    }
    
    // Fonction exécutée automatiquement avant la suppression de l'équipement
    public function preRemove() {
        // Équipements virtuels IA : inconnus du démon. Démon arrêté : rien à envoyer, il reçoit les équipements à son démarrage
        if (!in_array($this->getLogicalId(), ['TTSCast_AI_Stats', 'TTSCast_AI']) && self::deamon_info()['state'] === 'ok') {
            $this->disableCastToDaemon(false);
        }
    }


    // Fonction exécutée automatiquement après la suppression de l'équipement
    public function postRemove() {
    }

    /*
     * Permet de crypter/décrypter automatiquement des champs de configuration des équipements
     * Exemple avec le champ "Mot de passe" (password)
    public function decrypt() {
        $this->setConfiguration('password', utils::decrypt($this->getConfiguration('password')));
    }
    public function encrypt() {
        $this->setConfiguration('password', utils::encrypt($this->getConfiguration('password')));
    }
    */

    /*
     * Permet de modifier l'affichage du widget (également utilisable par les commandes)
    public function toHtml($_version = 'dashboard') {}
    */

    /* ***********************Getter Setter*************************** */
}

class ttscastCmd extends cmd
{
    /* **************************Attributs****************************** */

    public static $_widgetPossibility = array('custom' => true);

    /* ************************Static Method*************************** */


    /* **********************Instance Method************************* */

    // Permet d'empêcher la suppression des commandes même si elles ne sont pas dans la nouvelle configuration de l'équipement envoyé en JS
    public function dontRemoveCmd() {
        $eqLogic = $this->getEqLogic();
        if (is_object($eqLogic)) {
            // Équipements virtuels IA : seules les commandes créées par le plugin (manageAIEquipments) sont protégées
            $protectedAICmds = [
                'TTSCast_AI_Stats' => ['ai_tokens_input', 'ai_tokens_output', 'ai_tokens_thoughts', 'ai_google_searches', 'ai_tokens_total', 'ai_finish_reason', 'ai_safety_blocked'],
                'TTSCast_AI' => ['ai_reformat', 'ai_reformat_message', 'ai_reformat_input'],
            ];
            if (isset($protectedAICmds[$eqLogic->getLogicalId()])) {
                return in_array($this->getLogicalId(), $protectedAICmds[$eqLogic->getLogicalId()]);
            }
        }
        return false;
    }

    // Fonction exécutée automatiquement avant la suppression de la commande
    public function preRemove() {
        
    }

    public function getWidgetTemplateCode($_version = 'dashboard', $_clean = true, $_widgetName = '') {
        if ($_version != 'scenario') {
            return parent::getWidgetTemplateCode($_version, $_clean, $_widgetName);
        }

        $logicalId = $this->getLogicalId();

        if (!in_array($logicalId, ['tts', 'ai_reformat'])) {
            return parent::getWidgetTemplateCode($_version, $_clean, $_widgetName);
        }

        $templateFilename = ($logicalId === 'ai_reformat') ? 'cmd.aiReformat' : 'cmd.tts';
        $replace = [
            '#uid#' => 'cmd' . $this->getId() . eqLogic::UIDDELIMITER . mt_rand() . eqLogic::UIDDELIMITER,
        ];

        $html = template_replace($replace, getTemplate('core', 'scenario', $templateFilename, 'ttscast'));
        $html = translate::exec($html, 'plugins/ttscast/core/template/scenario/' . $templateFilename . '.html');

        if (!is_null($html) && !is_array($html) && $html !== '') {
            return array('template' => $html, 'isCoreWidget' => false);
        }

        return parent::getWidgetTemplateCode($_version, $_clean, $_widgetName);
    }

    // Exécution d'une commande
    public function execute($_options = array()) {
        $eqLogic = $this->getEqLogic();
        $logicalId = $this->getLogicalId();

        log::add('ttscast', 'debug', '[CMD] LogicalId :: ' . $logicalId . ' | pid=' . getmypid() . ' | cmdId=' . $this->getId() . ' | microtime=' . microtime(true));

        if ( $this->getType() == "action" ) {
            if (in_array($logicalId, ["customcmd"])) {
                if (isset($_options['message'])) {
                    log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' :: ' . json_encode($_options)));
                    [$logicalId, $_options] = ttscast::customCmdDecoder($_options['message']);
                    log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' (Custom Decoded Message) :: ' . json_encode($_options)));
                }
                else {
                    log::add('ttscast', 'warning', ttscast::maskSecrets('[CMD] customcmd annulé — paramètre \'message\' manquant (commande personnalisée non renseignée). Options reçues : ' . json_encode($_options)));
                }                
            }
            
            if ($logicalId == "tts") {
                log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' :: ' . json_encode($_options)));
                $googleUUID = $eqLogic->getLogicalId();
                if (isset($googleUUID) && isset($_options['message'])) {
                    $cmdNotificationId = 0;
                    if (!empty($_options['cmdNotification'])) {
                        $cmdNotification = cmd::byString($_options['cmdNotification']);
                        if (!is_object($cmdNotification)) {
                            log::add('ttscast', 'warning', '[CMD] tts :: Commande notification introuvable :: ' . $_options['cmdNotification']);
                        } else {
                            $cmdNotificationId = $cmdNotification->getId();
                        }
                    }
                    log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' (Message / GoogleUUID / CmdNotification) :: ' . $_options['message'] . " / " . $googleUUID . " / " . $cmdNotificationId));
                    ttscast::playTTS($googleUUID, $_options['message'], isset($_options['title']) ? $_options['title'] : null, $cmdNotificationId);
                }
                else {
                    $missingParam = (!isset($googleUUID)) ? 'UUID de l\'équipement' : 'texte du message';
                    log::add('ttscast', 'warning', ttscast::maskSecrets('[CMD] TTS annulé — paramètre manquant (' . $missingParam . '). Options reçues : ' . json_encode($_options)));
                }
            } elseif ($logicalId == 'ai_reformat' && $eqLogic->getLogicalId() == 'TTSCast_AI') {
                log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ai_reformat :: ' . json_encode($_options)));
                $text = isset($_options['message']) ? trim($_options['message']) : '';
                if ($text === '') {
                    log::add('ttscast', 'warning', '[CMD] ai_reformat :: texte vide, rien à reformuler');
                    return true;
                }
                $payload = [
                    'cmd' => 'aiReformat',
                    'text' => $text,
                    'ttsOptions' => isset($_options['title']) ? $_options['title'] : null,
                ];
                $result = ttscast::sendToDaemonSync($payload, (int) config::byKey('ttsAIMaxTimeout', __CLASS__, '60') + 10); // +10s : le délai de l'IA ne démarre qu'après l'authentification
                if ($result === null || isset($result['error'])) {
                    log::add('ttscast', 'warning', '[CMD] ai_reformat :: Pas de réponse du démon, retour texte original');
                    $result = ['reformulated' => $text, 'original' => $text];
                }
                $reformulated = isset($result['reformulated']) ? $result['reformulated'] : $text;
                $original = isset($result['original']) ? $result['original'] : $text;
                // Toujours mettre à jour les commandes info de TTSCast_AI
                $aiEqLogic = ttscast::byLogicalId('TTSCast_AI', 'ttscast');
                if (is_object($aiEqLogic)) {
                    $cmdMsg = $aiEqLogic->getCmd(null, 'ai_reformat_message');
                    if (is_object($cmdMsg)) $cmdMsg->event($reformulated);
                    $cmdInput = $aiEqLogic->getCmd(null, 'ai_reformat_input');
                    if (is_object($cmdInput)) $cmdInput->event($original);
                }
                // storeTarget optionnel : variable ou commande info
                $target = trim(isset($_options['storeTarget']) ? $_options['storeTarget'] : '');
                if ($target !== '') {
                    if (strpos($target, '#[') === 0) { // TODO: PHP 8.0 — str_starts_with
                        $targetCmd = cmd::byString($target);
                        if (is_object($targetCmd)) {
                            $targetCmd->event($reformulated);
                        } else {
                            log::add('ttscast', 'warning', '[CMD] ai_reformat :: Commande storeTarget introuvable :: ' . $target);
                        }
                    } else {
                        // Sauvegarde dans une variable globale Jeedom via dataStore
                        $dataStore = \dataStore::byTypeLinkIdKey('scenario', -1, $target);
                        if (!is_object($dataStore)) {
                            $dataStore = new \dataStore();
                            $dataStore->setKey($target);
                            $dataStore->setType('scenario');
                            $dataStore->setLink_id(-1);
                        }
                        $dataStore->setValue($reformulated);
                        $dataStore->save();
                    }
                }
                log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ai_reformat :: Résultat :: ' . $reformulated));
            } elseif ($logicalId == "volumeset") {
                log::add('ttscast', 'debug', '[CMD] VolumeSet Keys :: ' . json_encode($_options));
                $googleUUID = $eqLogic->getLogicalId();
                if (isset($googleUUID) && isset($_options['slider'])) {
                    log::add('ttscast', 'debug', '[CMD] VolumeSet :: ' . $_options['slider'] . ' / ' . $googleUUID);
                    ttscast::actionGCast($googleUUID, "volumeset", $_options['slider']);
                } else {
                    log::add('ttscast', 'warning', '[CMD] VolumeSet :: Mauvais paramètre :: UUID=' . ($googleUUID ?? 'null') . ' / ' . json_encode($_options));
                }
            } elseif (in_array($logicalId, ["volumedown", "volumeup", "media_pause", "media_play", "media_stop", "media_previous", "media_next", "media_quit", "media_rewind", "mute_on", "mute_off"])) {
                log::add('ttscast', 'debug', '[CMD] ' . $logicalId . ' :: ' . json_encode($_options));
                $googleUUID = $eqLogic->getLogicalId();
                if (isset($googleUUID)) {
                    ttscast::actionGCast($googleUUID, $logicalId);
                }
            } elseif (in_array($logicalId, ["youtube", "dashcast", "media", "start_app"])) {
                log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' :: ' . json_encode($_options)));
                $googleUUID = $eqLogic->getLogicalId();
                if (isset($googleUUID) && isset($_options['message'])) {
                    log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' (Message / GoogleUUID) :: ' . $_options['message'] . " / " . $googleUUID));
                    ttscast::mediaGCast($googleUUID, $logicalId, $_options['message'], isset($_options['title']) ? $_options['title'] : null);
                }
                else {
                    $missingParam = (!isset($googleUUID)) ? 'UUID de l\'équipement' : 'URL / chemin du média';
                    log::add('ttscast', 'warning', ttscast::maskSecrets('[CMD] ' . $logicalId . ' annulé — paramètre manquant (' . $missingParam . '). Options reçues : ' . json_encode($_options)));
                }                
            } elseif (in_array($logicalId, ["radios", "customradios", "sounds", "customsounds"])) {
                log::add('ttscast', 'debug', ttscast::maskSecrets('[CMD] ' . $logicalId . ' :: ' . json_encode($_options)));
                $googleUUID = $eqLogic->getLogicalId();
                if (isset($googleUUID) && isset($_options['select'])) {
                    log::add('ttscast', 'debug', '[CMD] ' . $logicalId . ' (Select / GoogleUUID) :: ' . $_options['select'] . " / " . $googleUUID);
                    ttscast::mediaGCast($googleUUID, $logicalId, $_options['select'], isset($_options['title']) ? $_options['title'] : null);
                }
                else {
                    $missingParam = (!isset($googleUUID)) ? 'UUID de l\'équipement' : 'sélection (radio / son)';
                    log::add('ttscast', 'warning', ttscast::maskSecrets('[CMD] ' . $logicalId . ' annulé — paramètre manquant (' . $missingParam . '). Options reçues : ' . json_encode($_options)));
                }                
            } elseif (in_array($logicalId, ["refresh", "refreshcast"])) {
                log::add('ttscast', 'debug', '[CMD] ' . $logicalId . ' :: ' . json_encode($_options));
            }
            else {
                throw new Exception(__('Commande Action non implémentée actuellement', __FILE__));    
            }
        } else {
            throw new Exception(__('Commande non implémentée actuellement', __FILE__));
        }
        return true;
    }
}
