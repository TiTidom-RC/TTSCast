<?php
// Messages d'install.php : activation (Jeedom appelle _install à l'installation et à chaque réactivation) et mise à jour. Chacun remplace le précédent
// du même type, sans effacer les autres messages du plugin (erreurs non lues). Lancé par les tests du dépôt.
$root = __DIR__;
while (!is_file("$root/plugin_info/install.php")) {
    $root = dirname($root);
}
$id = json_decode(file_get_contents("$root/plugin_info/info.json"), true)['id'];
$install = file_get_contents("$root/plugin_info/install.php");
foreach (['install' => 'Activation du plugin', 'update' => 'Mise à jour du plugin'] as $type => $text) {
    preg_match('/^function ' . $id . '_' . $type . '\(.*?^}$/ms', $install, $function);
    $expected = "/^\s+message::removeAll\('$id', '$type'\);\n\s+message::add\('$id', sprintf\(__\('$text [^']+ \(version %s\)', __FILE__\), \\$\w+\), '', '$type'\);$/m";
    if (preg_match_all($expected, $function[0]) !== 1) {
        exit("KO message de {$id}_$type");
    }
    // Installation des dépendances laissée au Core, qui la lance après cette fonction et réessaie si un autre plugin installe les siennes :
    // la liste des bibliothèques attendues est à jour avant sa vérification
    if (strpos($function[0], "$id::getPythonDepFromRequirements();") === false || preg_match('/dependancy_(info|install)\(/', $function[0])) {
        exit("KO dépendances de {$id}_$type");
    }
}
if (preg_match("/message::removeAll\('$id'\)/", $install)) {
    exit('KO tous les messages du plugin sont effacés');
}
echo 'OK';
