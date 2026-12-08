#!/bin/sh
set -eu
exec "$(dirname "$0")/docker_start_service.sh" incremental-import
