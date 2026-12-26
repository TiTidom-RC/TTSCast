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

require_once dirname(__FILE__) . '/../../../core/php/core.inc.php';

/**
 * Accès à l'API du plugin limité au serveur local (mode de l'API dans la configuration de Jeedom) : seul le démon
 * l'utilise, par 127.0.0.1. Réappliqué à chaque mise à jour, journalisé quand il change.
 */
function ttscast_restrictApiToLocalhost() {
    $apiMode = config::byKey('api::ttscast::mode');
    if ($apiMode != 'localhost') {
        config::save('api::ttscast::mode', 'localhost');
        log::add('ttscast', 'info', '[API] Accès à l\'API du plugin limité au serveur local (était : ' . ($apiMode == '' ? 'enable' : $apiMode) . ')');
    }
}

/**
 * Ménage dans les répertoires du plugin : fichiers d'anciennes versions, que la mise à jour du Core ne supprime pas.
 *
 * Appelée par le Core après chaque installation ou mise à jour du plugin, même désactivé, avant ttscast_install ou
 * ttscast_update. N'utilise pas la classe ttscast : le Core ne la charge pas quand le plugin est désactivé.
 */
function ttscast_post_plugin_install(): void {
    $pluginDir = dirname(__DIR__);
    try {
        $pathsToRemove = array(
            // Accepte fichiers ET répertoires (rm -rf) — ajouter ici les chemins à supprimer à chaque mise à jour
            $pluginDir . '/core/php/.htaccess',
            // Fichiers de développement livrés par d'anciennes versions (exclus de l'archive)
            $pluginDir . '/.github',
            $pluginDir . '/.vscode',
            $pluginDir . '/tests',
            $pluginDir . '/.gitattributes',
            $pluginDir . '/.gitignore',
            $pluginDir . '/CLAUDE.md',
            $pluginDir . '/README.md',
            $pluginDir . '/phpstan.neon.dist',
            $pluginDir . '/.flake8',
            $pluginDir . '/ruff.toml',
            $pluginDir . '/resources/ttscastd/tests',
        );
        $cleanupRemoved = 0;
        $cleanupErrors = 0;
        foreach ($pathsToRemove as $path) {
            if (file_exists($path)) {
                $output = array();
                $returnVar = 0;
                exec('rm -rf ' . escapeshellarg($path) . ' 2>&1', $output, $returnVar);
                if ($returnVar !== 0) {
                    $cleanupErrors++;
                    log::add('ttscast', 'warning', '[CLEANUP_KO] Echec suppression "' . $path . '" (Code: ' . $returnVar . ') : ' . implode(' ', $output));
                } else {
                    $cleanupRemoved++;
                    log::add('ttscast', 'info', '[CLEANUP_OK] Chemin supprimé : ' . $path);
                }
            }
        }
        $cleanupSummary = count($pathsToRemove) . ' chemin(s) vérifié(s), ' . $cleanupRemoved . ' supprimé(s)';
        if ($cleanupErrors > 0) {
            $cleanupSummary .= ', ' . $cleanupErrors . ' erreur(s)';
        }
        log::add('ttscast', 'debug', '[CLEANUP] ' . $cleanupSummary);
    } catch (Exception $e) {
        log::add('ttscast', 'warning', '[CLEANUP_KO] Erreur lors du nettoyage : ' . $e->getMessage());
    }
}

// Fonction exécutée automatiquement après l'installation du plugin
function ttscast_install() {
    $pluginVersion = ttscast::getPluginVersion();
    config::save('pluginVersion', $pluginVersion, 'ttscast');

    message::removeAll('ttscast', 'install');
    message::add('ttscast', sprintf(__('Activation du plugin TTS Cast (version %s)', __FILE__), $pluginVersion), '', 'install');

    ttscast::getPythonDepFromRequirements();
    ttscast_restrictApiToLocalhost();

    if (config::byKey('pythonVersion', 'ttscast') == '') {
        config::save('pythonVersion', '?.?.?', 'ttscast');
    }
    if (config::byKey('pyenvVersion', 'ttscast') == '') {
        config::save('pyenvVersion', '?.?.?', 'ttscast');
    }
    if (config::byKey('socketport', 'ttscast') == '') {
        config::save('socketport', ttscast::SOCKET_PORT, 'ttscast');
    }
    if (config::byKey('cyclefactor', 'ttscast') == '') {
        config::save('cyclefactor', '1.0', 'ttscast');
    }
    if (config::byKey('ttsEngine', 'ttscast') == '') {
        config::save('ttsEngine', 'jeedomtts', 'ttscast');
    }
    if (config::byKey('ttsLang', 'ttscast') == '') {
        config::save('ttsLang', 'fr-FR', 'ttscast');
    }
    if (config::byKey('gCloudTTSSpeed', 'ttscast') == '') {
        config::save('gCloudTTSSpeed', '1.0', 'ttscast');
    }
    if (config::byKey('gCloudAudioEncoding', 'ttscast') == '') {
        config::save('gCloudAudioEncoding', 'MP3', 'ttscast');
    }
    if (config::byKey('gCloudTTSVoice', 'ttscast') == '') {
        config::save('gCloudTTSVoice', 'fr-FR-Standard-A', 'ttscast');
    }
    if (config::byKey('ttsDisableCache', 'ttscast') == '') {
        config::save('ttsDisableCache', '0', 'ttscast');
    }
    if (config::byKey('ttsPurgeCacheDays', 'ttscast') == '') {
        config::save('ttsPurgeCacheDays', '10', 'ttscast');
    }
    if (config::byKey('appDisableDing', 'ttscast') == '') {
        config::save('appDisableDing', '0', 'ttscast');
    }
    if (config::byKey('appConvertSingleQuote', 'ttscast') == '') {
        config::save('appConvertSingleQuote', '0', 'ttscast');
    }
    if (config::byKey('cmdWaitTimeout', 'ttscast') == '') {
        config::save('cmdWaitTimeout', '60', 'ttscast');
    }
    if (config::byKey('ttsGenTimeout', 'ttscast') == '') {
        config::save('ttsGenTimeout', '30', 'ttscast');
    }
    if (config::byKey('ttsAIMaxTimeout', 'ttscast') == '') {
        config::save('ttsAIMaxTimeout', '60', 'ttscast');
    }
    if (config::byKey('debugInstallUpdates', 'ttscast') == '') {
        config::save('debugInstallUpdates', '0', 'ttscast');
    }
    if (config::byKey('debugRestorePyEnv', 'ttscast') == '') {
        config::save('debugRestorePyEnv', '0', 'ttscast');
    }
    if (config::byKey('debugRestoreVenv', 'ttscast') == '') {
        config::save('debugRestoreVenv', '0', 'ttscast');
    }
    if (config::byKey('ttsAIDefault', 'ttscast') == '') {
        config::save('ttsAIDefault', '0', 'ttscast');
    }
    if (config::byKey('streamingDefault', 'ttscast') == '') {
        config::save('streamingDefault', '0', 'ttscast');
    }
    if (config::byKey('piperSpeakerId', 'ttscast') == '') {
        config::save('piperSpeakerId', '0', 'ttscast');
    }
    if (config::byKey('piperSentenceSilence', 'ttscast') == '') {
        config::save('piperSentenceSilence', '0.3', 'ttscast');
    }
    if (config::byKey('castLogLevel', 'ttscast') == '') {
        config::save('castLogLevel', 'daemon', 'ttscast');
    }
    if (config::byKey('logFiltersEnabled', 'ttscast') == '') {
        config::save('logFiltersEnabled', '0', 'ttscast');
    }
    if (config::byKey('ipDiscoveryEnabled', 'ttscast') == '') {
        config::save('ipDiscoveryEnabled', '1', 'ttscast');
    }
    if (config::byKey('syncMessageDevices', 'ttscast') == '') {
        config::save('syncMessageDevices', '1', 'ttscast');
    }
    if (config::byKey('syncMessageGroups', 'ttscast') == '') {
        config::save('syncMessageGroups', '0', 'ttscast');
    }
    if (config::byKey('disableUpdateMsg', 'ttscast') == '') {
        config::save('disableUpdateMsg', '0', 'ttscast');
    }

    ttscast::createLogFiltersFile();

    $dependencyInfo = ttscast::dependancy_info();
    if (!isset($dependencyInfo['state'])) {
        message::add('ttscast', __('Veuillez vérifier les dépendances', __FILE__));
    } elseif ($dependencyInfo['state'] == 'nok') {
        try {
            $plugin = plugin::byId('ttscast');
            $plugin->dependancy_install();
        } catch (\Throwable $th) {
            message::add('ttscast', __('Une erreur est survenue à la mise à jour automatique des dépendances. Vérifiez les logs et relancez les dépendances manuellement', __FILE__));
        }
    }
}

// Fonction exécutée automatiquement après la mise à jour du plugin
function ttscast_update() {
    $pluginVersion = ttscast::getPluginVersion();
    config::save('pluginVersion', $pluginVersion, 'ttscast');

    if (config::byKey('disableUpdateMsg', 'ttscast', '0') == '0') {
        message::removeAll('ttscast', 'update');
        message::add('ttscast', sprintf(__('Mise à jour du plugin TTS Cast (version %s)', __FILE__), $pluginVersion), '', 'update');
    }

    ttscast::getPythonDepFromRequirements();
    ttscast_restrictApiToLocalhost();

    if (config::byKey('pythonVersion', 'ttscast') == '') {
        config::save('pythonVersion', '?.?.?', 'ttscast');
    }
    if (config::byKey('pyenvVersion', 'ttscast') == '') {
        config::save('pyenvVersion', '?.?.?', 'ttscast');
    }
    if (config::byKey('socketport', 'ttscast') == '') {
        config::save('socketport', ttscast::SOCKET_PORT, 'ttscast');
    }
    if (config::byKey('cyclefactor', 'ttscast') == '') {
        config::save('cyclefactor', '1.0', 'ttscast');
    }
    if (config::byKey('ttsEngine', 'ttscast') == '') {
        config::save('ttsEngine', 'jeedomtts', 'ttscast');
    }
    if (config::byKey('ttsLang', 'ttscast') == '') {
        config::save('ttsLang', 'fr-FR', 'ttscast');
    }
    if (config::byKey('gCloudTTSSpeed', 'ttscast') == '') {
        config::save('gCloudTTSSpeed', '1.0', 'ttscast');
    }
    if (config::byKey('gCloudAudioEncoding', 'ttscast') == '') {
        config::save('gCloudAudioEncoding', 'MP3', 'ttscast');
    }
    if (config::byKey('gCloudTTSVoice', 'ttscast') == '') {
        config::save('gCloudTTSVoice', 'fr-FR-Standard-A', 'ttscast');
    }
    if (config::byKey('ttsDisableCache', 'ttscast') == '') {
        config::save('ttsDisableCache', '0', 'ttscast');
    }
    if (config::byKey('ttsPurgeCacheDays', 'ttscast') == '') {
        config::save('ttsPurgeCacheDays', '10', 'ttscast');
    }
    if (config::byKey('appDisableDing', 'ttscast') == '') {
        config::save('appDisableDing', '0', 'ttscast');
    }
    if (config::byKey('appConvertSingleQuote', 'ttscast') == '') {
        config::save('appConvertSingleQuote', '0', 'ttscast');
    }
    if (config::byKey('cmdWaitTimeout', 'ttscast') == '') {
        config::save('cmdWaitTimeout', '60', 'ttscast');
    }
    if (config::byKey('ttsGenTimeout', 'ttscast') == '') {
        config::save('ttsGenTimeout', '30', 'ttscast');
    }
    if (config::byKey('ttsAIMaxTimeout', 'ttscast') == '') {
        config::save('ttsAIMaxTimeout', '60', 'ttscast');
    }
    if (config::byKey('debugInstallUpdates', 'ttscast') == '') {
        config::save('debugInstallUpdates', '0', 'ttscast');
    }
    if (config::byKey('debugRestorePyEnv', 'ttscast') == '') {
        config::save('debugRestorePyEnv', '0', 'ttscast');
    }
    if (config::byKey('debugRestoreVenv', 'ttscast') == '') {
        config::save('debugRestoreVenv', '0', 'ttscast');
    }
    if (config::byKey('ttsAIDefault', 'ttscast') == '') {
        config::save('ttsAIDefault', '0', 'ttscast');
    }
    if (config::byKey('streamingDefault', 'ttscast') == '') {
        config::save('streamingDefault', '0', 'ttscast');
    }
    if (config::byKey('piperSpeakerId', 'ttscast') == '') {
        config::save('piperSpeakerId', '0', 'ttscast');
    }
    if (config::byKey('piperSentenceSilence', 'ttscast') == '') {
        config::save('piperSentenceSilence', '0.3', 'ttscast');
    }
    if (config::byKey('castLogLevel', 'ttscast') == '') {
        config::save('castLogLevel', 'daemon', 'ttscast');
    }
    if (config::byKey('logFiltersEnabled', 'ttscast') == '') {
        config::save('logFiltersEnabled', '0', 'ttscast');
    }
    if (config::byKey('ipDiscoveryEnabled', 'ttscast') == '') {
        config::save('ipDiscoveryEnabled', '1', 'ttscast');
    }
    if (config::byKey('syncMessageDevices', 'ttscast') == '') {
        config::save('syncMessageDevices', '1', 'ttscast');
    }
    if (config::byKey('syncMessageGroups', 'ttscast') == '') {
        config::save('syncMessageGroups', '0', 'ttscast');
    }
    if (config::byKey('disableUpdateMsg', 'ttscast') == '') {
        config::save('disableUpdateMsg', '0', 'ttscast');
    }

    ttscast::createLogFiltersFile();

    $dependencyInfo = ttscast::dependancy_info();
    if (!isset($dependencyInfo['state'])) {
        message::add('ttscast', __('Veuillez vérifier les dépendances', __FILE__));
    } elseif ($dependencyInfo['state'] == 'nok') {
        try {
            $plugin = plugin::byId('ttscast');
            $plugin->dependancy_install();
        } catch (\Throwable $th) {
            message::add('ttscast', __('Une erreur est survenue à la mise à jour automatique des dépendances. Vérifiez les logs et relancez les dépendances manuellement', __FILE__));
        }
    }
    

    // Modèle de la configuration non proposé → modèle proposé équivalent, sinon modèle par défaut
    ttscast_replaceRetiredModel('ttsAIModel', array(
        'gemini-3.1-flash-lite' => 'gemini-3.5-flash-lite',
        'gemini-flash-lite-latest' => 'gemini-3.5-flash-lite',
        'gemini-3.8-flash' => 'gemini-4-hydrogen',
        'gemini-3.5-flash' => 'gemini-4-hydrogen',
        'gemini-3.1-pro-preview' => 'gemini-4-hydrogen',
        'gemini-flash-latest' => 'gemini-4-hydrogen',
    ), array('gemini-3.5-flash-lite', 'gemini-4-hydrogen'), 'gemini-3.5-flash-lite', __('Modèle IA (Reformulation)', __FILE__));
    ttscast_replaceRetiredModel('geminiTTSModel', array(
        'gemini-3.1-flash-tts-preview' => 'gemini-3.8-flash-lite-tts',
    ), array('gemini-3.8-flash-tts', 'gemini-3.8-flash-lite-tts'), 'gemini-3.8-flash-lite-tts', __('Modèle Gemini TTS', __FILE__));

    // Créer/configurer les équipements IA si l'IA est déjà activée
    ttscast::manageAIEquipments();
}

/**
 * Remplace la valeur de configuration $configKey si elle n'est pas un modèle proposé : par son équivalent dans $replacements,
 * sinon par $default. Une valeur vide (réglage jamais enregistré) est laissée telle quelle. Le remplacement est indiqué dans
 * le centre de messages, même si les messages de mise à jour sont désactivés.
 * @param string $configKey
 * @param array $replacements valeur => modèle proposé équivalent
 * @param array $proposed modèles proposés dans la page de configuration
 * @param string $default modèle par défaut
 * @param string $label libellé du réglage dans la page de configuration
 */
function ttscast_replaceRetiredModel($configKey, $replacements, $proposed, $default, $label) {
    $current = config::byKey($configKey, 'ttscast', '');
    if ($current === '' || in_array($current, $proposed, true)) {
        return;
    }
    $replacement = isset($replacements[$current]) ? $replacements[$current] : $default;
    config::save($configKey, $replacement, 'ttscast');
    log::add('ttscast', 'info', '[UPDATE] ' . $configKey . ' :: ' . $current . ' -> ' . $replacement);
    message::add('ttscast', sprintf(__('%s : le modèle %s n\'est plus proposé, il a été remplacé par %s.', __FILE__), $label, $current, $replacement));
}

// Fonction exécutée automatiquement après la suppression du plugin
function ttscast_remove() {

}
