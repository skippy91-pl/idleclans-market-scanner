#!/usr/bin/env bash
set -euo pipefail

# Run a one-shot diagnostic in a transient systemd service. This mirrors the
# versioned HELM sandbox without restarting HELM or changing persistent units.
# StateDirectory is represented as ReadWritePaths here to avoid systemd
# creating, chowning, or chmodding the production state directory.

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PROJECT_DIR}/venv/bin/python"
ENV_FILE="${PROJECT_DIR}/.env"

test -x "$PYTHON" || {
    printf '%s\n' "ERROR: project virtualenv interpreter is unavailable."
    exit 2
}
test -r "$ENV_FILE" || {
    printf '%s\n' "ERROR: HELM environment file is unavailable."
    exit 2
}
command -v systemd-run >/dev/null 2>&1 || {
    printf '%s\n' "ERROR: systemd-run is unavailable."
    exit 2
}

exec sudo systemd-run \
    --quiet \
    --wait \
    --pipe \
    --collect \
    --property=User=ubuntu \
    --property=Group=ubuntu \
    --property="WorkingDirectory=$PROJECT_DIR" \
    --property="EnvironmentFile=$ENV_FILE" \
    --property='Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1' \
    --property=UMask=0077 \
    --property=ReadOnlyPaths="$PROJECT_DIR" \
    --property='ReadWritePaths=/var/lib/idleclans /home/ubuntu/.idleclans-market-flipper' \
    --property=NoNewPrivileges=yes \
    --property=PrivateTmp=yes \
    --property=PrivateDevices=yes \
    --property=ProtectSystem=strict \
    --property=ProtectHome=read-only \
    --property=ProtectKernelTunables=yes \
    --property=ProtectKernelModules=yes \
    --property=ProtectKernelLogs=yes \
    --property=ProtectControlGroups=yes \
    --property=RestrictSUIDSGID=yes \
    --property=LockPersonality=yes \
    --property=RemoveIPC=yes \
    --property='RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6' \
    --property='CapabilityBoundingSet=' \
    --property='AmbientCapabilities=' \
    --property=SystemCallArchitectures=native \
    "$PYTHON" -B -m tools.helm_history_readonly_probe
