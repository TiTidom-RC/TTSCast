#!/bin/bash
# Statut d'une commande passée à log : celui de la commande, pas celui de log (échec d'une étape détecté)
set -o pipefail
PROGRESS_FILE=/tmp/jeedom/ttscast/dependency
if [ ! -z $1 ]; then
	PROGRESS_FILE=$1
fi

function log(){
	if [ -n "$1" ]; then
		echo "$(date +'[%F %T]') $1";
	else
		while IFS= read -r IN; do
			echo "$(date +'[%F %T]') $IN";
		done
	fi
}

# Étape indispensable en échec : journalisée, puis sortie en erreur (fichier de progression supprimé par le trap)
function fail(){
	log "** $1 :: FAILED **"
	log "******************"
	log "* Install FAILED *"
	log "******************"
	exit 1
}

BASE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REQUIREMENTS_FILE=${BASE_DIR}/requirements.txt
VENV_DIR=${BASE_DIR}/venv
PYENV_OLDDIR=${BASE_DIR}/pyenv
PYENV_DIR=/opt/pyenv
PYTHON_VERSION=3.12.16
LOCK_FILE=/run/jeedom-pyenv.lock
LOCK_TIMEOUT=3600

FORCE_INST_UPDATES=0
FORCE_INIT_PYENV=0
FORCE_INIT_VENV=0
PIPER_ENABLED=0

if [ ! -z $2 ]; then
	FORCE_INST_UPDATES=$2
fi
if [ ! -z $3 ]; then
	FORCE_INIT_PYENV=$3
fi
if [ ! -z $4 ]; then
	FORCE_INIT_VENV=$4
fi
if [ ! -z $5 ]; then
	PIPER_ENABLED=$5
fi

cd ${BASE_DIR}

# Fichier de progression supprimé à toute sortie, réussite ou échec
trap 'rm -f "${PROGRESS_FILE}"' EXIT
touch ${PROGRESS_FILE}
echo 0 > ${PROGRESS_FILE}
log "**********************"
log "* Check Script Params *"
log "**********************"
if [ "$FORCE_INST_UPDATES" -eq 1 ]; then
	log "** Force System Updates :: YES **"
else
	log "** Force System Updates :: NO **"
fi
if [ "$FORCE_INIT_PYENV" -eq 1 ]; then
	log "** Force Reinit PyEnv :: YES **"

else
	log "** Force Reinit PyEnv :: NO **"
fi
if [ "$FORCE_INIT_VENV" -eq 1 ]; then
	log "** Force Reinit Venv :: YES **"
else
	log "** Force Reinit Venv :: NO **"
fi
if [ "$PIPER_ENABLED" -eq 1 ]; then
	log "** Install Piper TTS Dependencies :: YES **"
else
	log "** Install Piper TTS Dependencies :: NO **"
fi
# Une seule installation à la fois entre les plugins qui partagent ${PYENV_DIR}, verrou libéré par le système à la fin du script
exec 9> "${LOCK_FILE}"
if ! flock -n 9; then
	log "** Another plugin is installing its dependencies :: WAITING **"
	flock -w ${LOCK_TIMEOUT} 9 || fail "Wait for the end of the other installation (${LOCK_TIMEOUT}s)"
fi
echo 1 > ${PROGRESS_FILE}
log "*******************"
log "* Check PyEnv Dir *"
log "*******************"
if [ -d ${PYENV_DIR} ]; then
	log "** PyEnv Directory (Exists) :: ${PYENV_DIR} **"
else
	log "** PyEnv Directory (None) :: ${PYENV_DIR} **"
fi
log "** Check PyEnv :: Done **"
echo 2 > ${PROGRESS_FILE}
log "***********************"
log "* Check Old PyEnv Dir *"
log "***********************"
if [ -d ${PYENV_OLDDIR} ]; then
	log "** PyEnv Old Directory (Exists) :: ${PYENV_OLDDIR} **"
	rm -rf ${PYENV_OLDDIR} | log
	VenvToUpdate=1
	log "** Venv Update :: Needed **"
else
	log "** PyEnv Old Directory (None) :: ${PYENV_OLDDIR} **"
	VenvToUpdate=0
	log "** Venv Update :: Not Needed **"
fi
log "** Check Old PyEnv :: Done **"
log "******************"
log "* Update apt-get *"
log "******************"
echo 3 > ${PROGRESS_FILE}
export DEBIAN_FRONTEND=noninteractive
apt-get clean | log
log "** Clean apt-get :: Done **"
echo 5 > ${PROGRESS_FILE}
apt-get update | log
log "** Update apt-get :: Done **"
echo 10 > ${PROGRESS_FILE}
if [ "$FORCE_INST_UPDATES" -eq 1 ]; then
	log "*************************"
	log "* Force apt-get upgrade *"
	log "*************************"
	apt-get -y -q -V upgrade | log
	log "** >> Reboot is recommended after upgrade ! << **"
	log "** Force Upgrade :: Done **"
else
	log "****************************"
	log "* Simulate apt-get upgrade *"
	log "****************************"
	apt-get -y -s -V upgrade | log
	log "** Upgrade Simulation :: Done **"
fi
echo 20 > ${PROGRESS_FILE}
log "****************************************"
log "* Install apt-get packages for Python3 *"
log "****************************************"
apt-get install -y python3 python3-requests python3-pip python3-setuptools python3-dev python3-venv | log || fail "Install packages for Python3"
log "** Install packages for Python3 :: Done **"
echo 30 > ${PROGRESS_FILE}
log "***************************"
log "* Check Python3.x Version *"
log "***************************"
versionPython=$(python3 --version | awk -F'[ ,.]' '{print $3}')
[[ -z "$versionPython" ]] && versionPython=0
if [ "$versionPython" -eq 0 ]; then 
	fail "Python3.x Version (not found)"
else
	log "Python3.x Version :: 3.${versionPython}"
fi
log "** Check Python3 Version :: Done **"
echo 35 > ${PROGRESS_FILE}
if [ "$versionPython" -lt 12 ]; then 
	log "******************************************************"
	log "* Install apt-get packages for PyEnv (Python < 3.12) *"
	log "******************************************************"
	apt-get install -y git build-essential libssl-dev zlib1g-dev libbz2-dev libreadline-dev libsqlite3-dev curl libncursesw5-dev xz-utils tk-dev libxml2-dev libxmlsec1-dev libffi-dev liblzma-dev | log || fail "Install packages for PyEnv"
	log "** Install packages for PyEnv :: Done **"
	log "*********************************"
	log "* Install PyEnv (Python < 3.12) *"
	log "*********************************"
	if [ -v PYENV_ROOT ]; then
		log "** PYENV_ROOT (already set / Warning) :: ${PYENV_ROOT} **"
	else
		log "** PYENV_ROOT (not set) :: OK **"
	fi
	if [ -d ${PYENV_DIR} ]; then
		PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv update | log
		if [ "$FORCE_INIT_PYENV" -eq 1 ]; then
			rm -rf ${PYENV_DIR}/versions/${PYTHON_VERSION} | log
			log "** PyEnv Cleaning :: ${PYENV_DIR}/versions/${PYTHON_VERSION} :: Done **"
		fi
	else
		curl https://pyenv.run | PYENV_ROOT="${PYENV_DIR}" bash | log || fail "PyEnv Installation"
	fi
	log "** PyEnv Installation / Update / Cleaning :: Done **"
	echo 40 > ${PROGRESS_FILE}
	log "**************************************************"
	log "* Compile and Install Python ${PYTHON_VERSION} (with PyEnv) *"
	log "**************************************************"
	log "*                                                *"
	log "* ATTENTION : Cette phase de l'installation peut *"
	log "* être longue et durer de 2 minutes (Config ++)  *"
	log "* à plus de 40 minutes sur des petites config !  *" 
	log "**************************************************"
	# PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv install -s 3.11 | log
	# Installation interrompue : pip, installé en dernier par PyEnv, ne répond pas (« install -s » ne teste que la présence du dossier)
	if [ -d ${PYENV_DIR}/versions/${PYTHON_VERSION} ] && ! ${PYENV_DIR}/versions/${PYTHON_VERSION}/bin/python3 -m pip --version > /dev/null 2>&1; then
		log "** Python ${PYTHON_VERSION} (incomplete) :: REINSTALL **"
		rm -rf ${PYENV_DIR}/versions/${PYTHON_VERSION} | log
	fi
	PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv install -s ${PYTHON_VERSION} | log || fail "Python ${PYTHON_VERSION} Installation"
	log "** Python ${PYTHON_VERSION} Installation :: Done **"

	echo 52 > ${PROGRESS_FILE}
	log "*****************************************"
	log "* Check Versions : Python PyEnv vs Venv *"
	log "*****************************************"
	VENV_PYTHON_VERSION=$(${VENV_DIR}/bin/python3 --version 2>/dev/null | awk '{print $2}')
	[[ -z "$VENV_PYTHON_VERSION" ]] && VENV_PYTHON_VERSION="None"
	log "** Python Versions :: PyEnv = ${PYTHON_VERSION} / Venv = ${VENV_PYTHON_VERSION} **"
	if [ "$PYTHON_VERSION" = "$VENV_PYTHON_VERSION" ]; then	
		log "** Python Versions Match :: OK **"
	else
		log "** Python Versions Mismatch :: NEED UPDATE **"
		VenvToUpdate=1
	fi
else
	log "*********************"
	log "* PyEnv Environment *"
	log "*********************"
	log "** PyEnv not required (Python >= 3.12) **"
fi
echo 55 > ${PROGRESS_FILE}
log "**************************"
log "* Create Python3.12 venv *"
log "**************************"
if [ "$versionPython" -ge 12 ]; then
	if [ "$VenvToUpdate" -eq 1 ] || [ "$FORCE_INIT_VENV" -eq 1 ]; then
		python3 -m venv --clear --upgrade-deps ${VENV_DIR} | log || fail "Create Python3.12 Venv"
	else
		python3 -m venv --upgrade-deps ${VENV_DIR} | log || fail "Create Python3.12 Venv"
	fi
else
	read majorPythonVenv minorPythonVenv patchPythonVenv <<< $(${VENV_DIR}/bin/python3 --version 2>/dev/null | awk -F'[ ,.]' '{print $2, $3, $4}')
	[[ -z "$minorPythonVenv" ]] && minorPythonVenv=0
	if [ "$minorPythonVenv" -eq 0 ]; then 
		log "Python3 (Venv) Version :: None"
	else
		log "Python3 (Venv) Version :: ${majorPythonVenv}.${minorPythonVenv}.${patchPythonVenv}"
	fi
	if [ "$minorPythonVenv" -ge 12 ]; then
		log "Latest Python version installed with PyEnv :: $(PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv latest 3.12)"
		if [ "$VenvToUpdate" -eq 1 ] || [ "$FORCE_INIT_VENV" -eq 1 ]; then
			# ${PYENV_DIR}/versions/$(PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv latest 3.11)/bin/python3 -m venv --clear --upgrade-deps ${VENV_DIR} | log
			${PYENV_DIR}/versions/${PYTHON_VERSION}/bin/python3 -m venv --clear --upgrade-deps ${VENV_DIR} | log || fail "Create Python3.12 Venv"
		else
			# ${PYENV_DIR}/versions/$(PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv latest 3.11)/bin/python3 -m venv --upgrade-deps ${VENV_DIR} | log
			${PYENV_DIR}/versions/${PYTHON_VERSION}/bin/python3 -m venv --upgrade-deps ${VENV_DIR} | log || fail "Create Python3.12 Venv"
		fi
	else
		log "Latest Python version installed with PyEnv :: $(PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv latest 3.12)"
		# ${PYENV_DIR}/versions/$(PYENV_ROOT="${PYENV_DIR}" ${PYENV_DIR}/bin/pyenv latest 3.12)/bin/python3 -m venv --clear --upgrade-deps ${VENV_DIR} | log
		${PYENV_DIR}/versions/${PYTHON_VERSION}/bin/python3 -m venv --clear --upgrade-deps ${VENV_DIR} | log || fail "Create Python3.12 Venv"
	fi
fi
log "** Create Python3.12 Venv :: Done **"
echo 70 > ${PROGRESS_FILE}
log "*****************************"
log "* Install Python3 libraries *"
log "*****************************"
${VENV_DIR}/bin/python3 -m pip install --no-cache-dir --upgrade pip wheel | log
log "** Install Pip / Wheel :: Done **"
echo 75 > ${PROGRESS_FILE}
${VENV_DIR}/bin/python3 -m pip install --no-cache-dir -r ${REQUIREMENTS_FILE} | log || fail "Install Python3 libraries"
log "** Install Python3 libraries :: Done **"
echo 87 > ${PROGRESS_FILE}
if [ "$PIPER_ENABLED" -eq 1 ]; then
	log "************************************"
	log "* Install Piper TTS dependencies   *"
	log "************************************"
	ARCH=$(uname -m)
	if [ "$ARCH" = "armv7l" ] || [ "$ARCH" = "i686" ] || [ "$ARCH" = "i386" ]; then
		fail "Install Piper TTS dependencies (architecture $ARCH non supportée, Piper TTS requiert une architecture 64 bits)"
	else
		${VENV_DIR}/bin/python3 -m pip install --no-cache-dir -r ${BASE_DIR}/requirements-piper.txt | log || fail "Install Piper TTS dependencies"
		log "** Install Piper TTS dependencies :: Done **"
	fi
fi
echo 95 > ${PROGRESS_FILE}
log "****************************"
log "* Set Owner on Directories *"
log "****************************"
if [ -d ${VENV_DIR} ]; then
	chown -Rh www-data:www-data ${VENV_DIR} | log
	log "** Set Owner for Venv Dir :: Done **"
fi
echo 100 > ${PROGRESS_FILE}
log "****************"
log "* Install DONE *"
log "****************"
