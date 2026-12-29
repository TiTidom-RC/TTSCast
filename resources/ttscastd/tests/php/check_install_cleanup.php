<?php
// Vrai nettoyage d'install.php, sans Jeedom : tout fichier exclu de l'archive (.gitattributes) est supprimé s'il vient d'une ancienne version,
// et rien d'autre. Ménage fait à chaque mise à jour, même du plugin désactivé (post_plugin_install, depuis Jeedom 4.5).
// Lancé par les tests du dépôt.
$root = __DIR__;
while (!is_file("$root/plugin_info/install.php")) {
    $root = dirname($root);
}
class log {
    public static $lines = [];
    public static function add($plugin, $level, $message) { self::$lines[] = "$level|$message"; }
}
$install = file_get_contents("$root/plugin_info/install.php");
preg_match_all('/^function (\w+)\(.*?^}$/ms', $install, $functions);
$functions = array_combine($functions[1], $functions[0]);
$cleanup = (string)key(array_filter($functions, function ($code) { return strpos($code, '$pathsToRemove = ') !== false; }));
$info = json_decode(file_get_contents("$root/plugin_info/info.json"), true);
if ($cleanup !== $info['id'] . '_post_plugin_install' || version_compare($info['require'], '4.5', '<')) {
    exit("KO ménage non fait à la mise à jour du plugin désactivé : $cleanup, Jeedom {$info['require']}");
}
if (!preg_match('/\$pathsToRemove = .*?\'\[CLEANUP\] \' \. \$cleanupSummary\);/s', $install, $code)) {
    exit('KO nettoyage introuvable dans install.php');
}
preg_match_all('/^(\/\S+) export-ignore$/m', file_get_contents("$root/.gitattributes"), $excluded);

$pluginDir = sys_get_temp_dir() . '/plugin-cleanup-' . getmypid();
mkdir("$pluginDir/core/class", 0777, true);
file_put_contents("$pluginDir/core/class/plugin.class.php", '');
foreach ($excluded[1] as $path) {
    // Fichier dans un dossier du même nom : contenu supprimé avec lui
    mkdir($pluginDir . $path, 0777, true);
    file_put_contents($pluginDir . $path . '/fichier', '');
}
eval($code[0]);
$left = array_filter($excluded[1], function ($path) use ($pluginDir) { return file_exists($pluginDir . $path); });
$kept = is_file("$pluginDir/core/class/plugin.class.php");
exec('rm -rf ' . escapeshellarg($pluginDir));
if (count($excluded[1]) < 7 || $left !== [] || !$kept || preg_grep('/^warning/', log::$lines) !== []) {
    exit('KO ' . json_encode([$excluded[1], $left, $kept, log::$lines], JSON_UNESCAPED_SLASHES));
}
echo 'OK';
