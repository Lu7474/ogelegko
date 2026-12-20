#!/usr/bin/env bash
# Removes from the server the files that were removed from the repository.
#
# Copying over the old version never deletes anything. Only files that an earlier
# deploy brought here can be removed: the list of them is kept in .deployed_files.
# Run from the project directory, with the new list in deploy_manifest.txt.
set -euo pipefail

new=deploy_manifest.txt
old=.deployed_files

# an empty or missing list would look like "everything was removed"
if [ ! -s "$new" ] || ! grep -qx "manage.py" "$new"; then
    echo "Stale files: the list of the new version is missing or broken, nothing removed" >&2
    exit 1
fi

if [ -f "$old" ]; then
    comm -23 <(sort "$old") <(sort "$new") | while IFS= read -r file; do
        case "$file" in
            # never, even if such a file was once committed by mistake
            .env | .env.* | *.sqlite3 | *.log | media/* | logs/* | cache/* | venv/* | staticfiles/*) continue ;;
            /* | ../* | */../*) continue ;;
        esac
        if [ -f "$file" ]; then
            rm -- "$file"
            echo "Removed stale file: $file"
        fi
    done
fi

cp -- "$new" "$old"
