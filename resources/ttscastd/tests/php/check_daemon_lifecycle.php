<?php
// Vrais deamon_info, deamon_start, deamon_stop et portConflict de ttscast.class.php, avec un faux Jeedom et le démon sans découverte
// d'appareils (daemonWithoutCast.py) ; seule la commande de lancement est remplacée. Un cas par lancement, dans son propre dossier. Lancé par test_daemonLifecycle.py.
// Arguments : cas, dossier, adresse du faux Jeedom, clé API, Python, script du démon.
[, $scenario, $folder, $callback, $apiKey, $python, $daemon] = $argv;

class log {
    public static $lines = [];
    public static function add($log, $level, $message, $logicalId = '') {
        static::$lines[] = [$level, $message];
        if ($level === 'error') { message::$messages[$logicalId] = $message; }
    }
}
class message {
    public static $messages = [];
    public static function removeAll($plugin, $logicalId = '', $search = false) {
        foreach (array_keys(static::$messages) as $id) {
            if ($search ? strpos($id, $logicalId) !== false : $id === $logicalId) { unset(static::$messages[$id]); }
        }
    }
}
class config {
    public static $values = [];
    public static function byKey($key, $plugin = 'core', $default = '') { return static::$values[$key] ?? $default; }
    public static function save($key, $value, $plugin = 'core') { static::$values[$key] = $value; }
}
class jeedom {
    public static function getTmpFolder($plugin = '') { return $GLOBALS['folder']; }
    public static function apiAccess($key, $plugin) { return $key === $GLOBALS['apiKey'] && $plugin === 'ttscast'; }
}
class system {
    public static function getCmdSudo() { return ''; }
    // Par nom : limité aux démons de ce cas (leur commande contient son dossier)
    public static function kill($find, $kill9 = true) {
        foreach (is_numeric($find) ? [(int)$find] : daemons() as $pid) { posix_kill($pid, is_numeric($find) ? SIGTERM : SIGKILL); }
    }
}
function __($text, $file) { return $text; }

function daemons(): array {
    $found = [];
    foreach (glob('/proc/[0-9]*/cmdline') ?: [] as $file) {
        $command = str_replace("\0", ' ', (string)@file_get_contents($file));
        if (strpos($command, $GLOBALS['folder'] . '/deamon.pid') !== false && strpos($command, 'sh -c') !== 0) {
            $found[] = (int)basename(dirname($file));
        }
    }
    return $found;
}
function freePort(): int {
    $server = stream_socket_server('tcp://127.0.0.1:0');
    return (int)substr(strrchr(stream_socket_get_name($server, false), ':'), 1);
}
function check(bool $ok, string $label): void {
    if (!$ok) {
        echo "KO $label\n" . json_encode([log::$lines, message::$messages], JSON_UNESCAPED_UNICODE) . "\n" . @file_get_contents($GLOBALS['folder'] . '/daemon.log');
        exit(1);
    }
}

$source = file_get_contents(__DIR__ . '/../../../../core/class/ttscast.class.php');
$methods = '';
foreach (['daemonPidFile', 'daemonPid', 'checkCallbackApiKey', 'deamon_info', 'deamon_start', 'portConflict', 'deamon_stop'] as $name) {
    if (!preg_match('/^    (?:private|public) static function ' . $name . '\(.*?^    }$/ms', $source, $match)) {
        echo "KO méthode introuvable : $name";
        exit(1);
    }
    $methods .= $match[0] . "\n";
}
preg_match_all('/^    (?:private )?const (?:SOCKET_PORT|DAEMON_START_TIMEOUT) = .*$/m', $source, $consts);
eval('class ttscast { ' . implode("\n", $consts[0]) . "\n" . $methods . '
    private static function getPyEnvVersion() {}
    private static function getPythonVersion() {}
    private static function daemonCommand(): string {
        global $folder, $callback, $apiKey, $python, $daemon;
        return escapeshellarg($python) . " " . escapeshellarg($daemon) . " --socketport " . config::byKey("socketport") . " --callback " . escapeshellarg($callback)
            . " --apikey " . $apiKey . " --loglevel info --pid " . $folder . "/deamon.pid >> " . $folder . "/daemon.log 2>&1";
    }
}');

/** Démarrage en échec signalé vite, par un seul message, sans rien laisser ; puis démarrage réussi sur d'autres ports, message retiré */
function checkFailure(string $id, string $text): void {
    $started = microtime(true);
    check(ttscast::deamon_start() === false && microtime(true) - $started < 15, 'échec signalé vite');
    check(array_keys(message::$messages) === [$id] && strpos(message::$messages[$id], $text) !== false, "message attendu : $text");
    check(strpos(message::$messages[$id], 'motdepasse') === false, 'ligne de commande jamais affichée');
    check(daemons() === [] && !file_exists($GLOBALS['folder'] . '/deamon.pid'), 'rien ne reste');
}
function checkRestart(): void {
    config::$values = ['socketport' => freePort()];
    check(ttscast::deamon_start() === true && message::$messages === [], 'démarrage réussi ensuite, message retiré');
}

config::$values = ['socketport' => $argv[7] ?? freePort()];
if ($scenario === 'start') {
    // Second processus PHP du cas « double »
    exit(ttscast::deamon_start() === true ? 0 : 1);
}
register_shutdown_function(function () { system::kill('ttscastd.py'); });
$program = null;

switch (explode(':', $scenario)[0]) {
    case 'startStop':
        check(ttscast::deamon_info()['state'] === 'nok', 'arrêté au départ');
        check(ttscast::deamon_start() === true && ttscast::deamon_info()['state'] === 'ok' && count(daemons()) === 1, 'démarré');
        ttscast::deamon_stop();
        check(daemons() === [] && ttscast::deamon_info()['state'] === 'nok' && !file_exists("$folder/deamon.pid"), 'arrêté');
        check(strpos(file_get_contents("$folder/daemon.log"), 'Shutdown :: Exit 0') !== false, 'arrêt propre, sans SIGKILL');
        break;
    case 'forgotten':
        check(ttscast::deamon_start() === true, 'démarré');
        $forgotten = daemons();
        unlink("$folder/deamon.pid");
        check(ttscast::deamon_start() === true && count(daemons()) === 1 && daemons() !== $forgotten, 'démon oublié remplacé');
        break;
    case 'double':
        $arguments = array_merge([PHP_BINARY, __FILE__, 'start'], array_slice($argv, 2, 5), [config::$values['socketport']]);
        $other = proc_open($arguments, [1 => ['file', '/dev/null', 'w'], 2 => ['file', '/dev/null', 'w']], $pipes);
        usleep((int)explode(':', $scenario)[1] * 1000);
        $started = ttscast::deamon_start();
        do { usleep(50000); $status = proc_get_status($other); } while ($status['running']);
        check($started === true && $status['exitcode'] === 0, 'deux démarrages annoncés réussis (second : ' . $status['exitcode'] . ')');
        check(count(daemons()) === 1 && trim(file_get_contents("$folder/deamon.pid")) === (string)daemons()[0], 'un seul démon, celui du fichier PID');
        break;
    case 'portUsed':
        $port = config::$values['socketport'];
        $program = proc_open([PHP_BINARY, '-d', 'user_agent=motdepasse', '-S', "127.0.0.1:$port"], [2 => ['file', '/dev/null', 'w']], $pipes);
        while (!@fsockopen('127.0.0.1', $port)) { usleep(50000); }
        $name = trim(file_get_contents('/proc/' . proc_get_status($program)['pid'] . '/comm'));
        checkFailure('unableStartDeamon::port', "Le port $port est déjà utilisé par le programme « $name » : changez le port de l'un des deux");
        check(proc_get_status($program)['running'], 'programme laissé en marche');
        checkRestart();
        break;
    case 'pluginOnPort':
        mkdir("$folder/plugins/autreplugin", 0777, true);
        file_put_contents("$folder/plugins/autreplugin/demon.php", '<?php');
        $port = config::$values['socketport'];
        $program = proc_open([PHP_BINARY, '-d', 'user_agent=motdepasse', '-S', "127.0.0.1:$port", "$folder/plugins/autreplugin/demon.php"], [2 => ['file', '/dev/null', 'w']], $pipes);
        while (!@fsockopen('127.0.0.1', $port)) { usleep(50000); }
        checkFailure('unableStartDeamon::port', 'par le plugin « autreplugin » : changez le port de l\'un des deux plugins');
        break;
    case 'outgoing':
        // Simple connexion sortante locale qui a reçu le numéro du port
        $server = stream_socket_server('tcp://127.0.0.1:0');
        $client = stream_socket_client('tcp://' . stream_socket_get_name($server, false));
        config::$values['socketport'] = (int)substr(strrchr(stream_socket_get_name($client, false), ':'), 1);
        checkFailure('unableStartDeamon::port', 'par le programme « ');
        break;
    case 'refusedKey':
        $apiKey = 'AutreCle0000000000000000';
        checkFailure('unableStartDeamon', 'Impossible de lancer le démon, vérifiez le log');
        break;
    case 'callbackKey':
        $_GET = $_REQUEST = ['apikey' => $apiKey];
        check(ttscast::checkCallbackApiKey() === false, 'appel sans en-tête refusé, même avec la clé dans l\'adresse');
        $_SERVER['HTTP_X_API_KEY'] = 'AutreCle0000000000000000';
        check(ttscast::checkCallbackApiKey() === false, 'appel avec une autre clé refusé');
        $_SERVER['HTTP_X_API_KEY'] = $apiKey;
        check(ttscast::checkCallbackApiKey() === true, 'appel du démon accepté');
        break;
}
if ($program !== null) {
    proc_terminate($program, SIGKILL);
}
echo 'OK';
