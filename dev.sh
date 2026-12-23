#!/bin/bash
set -e

# This runs the server, and again when a Go file or the web page (ui/web) changes
echo "to test SMTP run:" 
echo "     python -m smtpd -n -c DebuggingServer localhost:2525"
echo 
cd $(dirname $0)
export RM_SMTP_SERVER=localhost:2525
export RM_SMTP_NOTLS=1
export RM_SMTP_NOAUTH=1
export JWT_SECRET_KEY=dev
export LOGLEVEL=${1:-DEBUG}
#export STORAGE_URL=http://$(hostname):3000
#export STORAGE_URL=http://pc.lan:3000
find . -path ./vendor -prune -o -path ./render -prune -o \( -name "*.go" -o -path "./ui/web/*" -type f \) -print | entr -r make run
