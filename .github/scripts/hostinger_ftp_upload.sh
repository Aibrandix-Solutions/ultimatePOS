#!/usr/bin/env bash
# Upload a local folder to Hostinger shared hosting over FTP :21.
set -euo pipefail

HOST="${SSH_HOST:?POS_SSH_HOST is empty}"
USER="${SSH_USER:?POS_SSH_USER is empty}"
LOCAL="${LOCAL_DIR:?LOCAL_DIR is empty}"
REMOTE="${REMOTE_DIR:?REMOTE_DIR is empty}"

if [ -z "${LFTP_PASSWORD:-}" ]; then
  echo "::error::POS_FTP_PASSWORD is empty. Set it to the password from hPanel → Files → FTP Accounts (same user ${USER})."
  exit 1
fi

if [ ! -d "$LOCAL" ]; then
  echo "::error::Local directory missing: $LOCAL"
  exit 1
fi

echo "FTP upload $LOCAL -> ftp://${HOST}:21/${REMOTE}"

lftp -u "${USER}," "ftp://${HOST}:21" <<EOF
set ssl:verify-certificate no
set ftp:ssl-allow yes
set ftp:ssl-protect-data yes
set net:timeout 30
set net:max-retries 3
set net:reconnect-interval-base 5
set ftp:passive-mode yes
mkdir -p ${REMOTE}
lcd ${LOCAL}
cd ${REMOTE}
mirror -R --parallel=4 --exclude-glob .env --exclude-glob .git --exclude-glob .github
bye
EOF

echo "FTP upload OK $LOCAL -> $REMOTE"
