#!/usr/bin/env bash
# Fails the deploy if the restarted site does not answer.
# Usage: check_site.sh URL [attempts] [pause in seconds]
set -u

url=$1
attempts=${2:-10}
pause=${3:-3}

for ((i = 1; i <= attempts; i++)); do
    code=$(curl --silent --location --max-time 10 --output /dev/null --write-out '%{http_code}' "$url") || true
    if [ "$code" = 200 ]; then
        echo "The site answers: $url"
        exit 0
    fi
    echo "Attempt $i of $attempts: $url answered ${code:-nothing}"
    sleep "$pause"
done

# the journal itself is not printed: the logs of a public repository are public
echo "The site does not answer after the restart. On the server: journalctl -u ege -n 50" >&2
exit 1
