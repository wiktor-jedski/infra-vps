#!/bin/sh
set -e

if [ -L "$AUDIO_DIR" ] || [ "$(stat -c %u "$AUDIO_DIR")" != "$(id -u)" ]; then
    echo 'Restore the audio directory with the backend UID.' >&2
    exit 1
fi
cd "$AUDIO_DIR"
if [ -L .identity ] || [ ! -f .identity ] || [ "$(wc -c < .identity)" != 36 ]; then
    echo 'Missing or invalid audio identity.' >&2
    exit 1
fi

volume=$(psql -XAtqw -v ON_ERROR_STOP=1 -d "$DATABASE_URL" \
    -c 'SELECT volume_id::text FROM recording_storage WHERE singleton')
if ! printf '%s' "$volume" | cmp -s - .identity; then
    echo 'Restored database and audio identities do not match.' >&2
    exit 1
fi
