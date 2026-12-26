<?php
// Vraie méthode preRemove de ttscast.class.php : démon prévenu s'il tourne ; démon arrêté, rien n'est envoyé (une erreur serait journalisée). Lancé par test_daemonLifecycle.py.
class log { public static function add($log, $level, $message) {} }

$source = file_get_contents(__DIR__ . '/../../../../core/class/ttscast.class.php');
$methods = '';
foreach (['preRemove', 'disableCastToDaemon'] as $name) {
    if (!preg_match('/^    public function ' . $name . '\(.*?^    }$/ms', $source, $match)) {
        echo "KO méthode introuvable : $name";
        exit(1);
    }
    $methods .= $match[0] . "\n";
}
eval('class ttscast {
    public static $state = "ok";
    public static $sent = [];
    public static function deamon_info() { return ["state" => self::$state]; }
    public static function sendToDaemon($params) { self::$sent[] = $params["cmd"]; return true; }
    public function getId() { return 7; }
    public function getLogicalId() { return "appareil"; }
    public function getName() { return "Nom"; }
    public function getConfiguration($key, $default = "") { return $default; }
' . $methods . '}');

foreach (['ok' => ['removecast'], 'nok' => []] as $state => $expected) {
    ttscast::$state = $state;
    ttscast::$sent = [];
    (new ttscast())->preRemove();
    if (ttscast::$sent !== $expected) {
        echo "KO démon $state : " . json_encode(ttscast::$sent);
        exit(1);
    }
}
echo 'OK';
