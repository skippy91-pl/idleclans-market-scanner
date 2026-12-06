#!/usr/bin/env bash
set -euo pipefail
set -f

# Run a one-shot diagnostic in a transient systemd service. Effective unit
# properties are read at runtime; no persistent unit or service is modified.
# StateDirectory is mapped to ReadWritePaths to avoid chown/chmod side effects.

SERVICE="helm-dashboard.service"
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PROJECT_DIR}/venv/bin/python"
ENV_FILE="${PROJECT_DIR}/.env"

show_property() {
    systemctl show "$SERVICE" --property="$1" --value
}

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

DROP_IN_PATHS="$(show_property DropInPaths)"
test -z "$DROP_IN_PATHS" || {
    printf '%s\n' "ERROR: HELM has systemd drop-ins; review them before cloning its sandbox."
    exit 2
}

WORKING_DIRECTORY="$(show_property WorkingDirectory)"
ENVIRONMENT_FILES="$(show_property EnvironmentFiles)"
STATE_DIRECTORIES="$(show_property StateDirectory)"
READ_ONLY_PATHS="$(show_property ReadOnlyPaths)"
READ_WRITE_PATHS="$(show_property ReadWritePaths)"
# systemd StateDirectory= for system services is rooted under /var/lib.
STATE_ROOT="/var/lib"

test "$WORKING_DIRECTORY" = "$PROJECT_DIR" || {
    printf '%s\n' "ERROR: effective HELM working directory differs from this checkout."
    exit 2
}
case "$ENVIRONMENT_FILES" in
    *"$ENV_FILE"*) ;;
    *)
        printf '%s\n' "ERROR: effective HELM environment file differs from the project .env."
        exit 2
        ;;
esac
test -n "$STATE_DIRECTORIES" || {
    printf '%s\n' "ERROR: HELM has no StateDirectory configured."
    exit 2
}
test -n "$STATE_ROOT" || {
    printf '%s\n' "ERROR: systemd state directory root is unavailable."
    exit 2
}

STATE_PATHS=()
for state_directory in $STATE_DIRECTORIES; do
    STATE_PATHS+=("$STATE_ROOT/$state_directory")
done
ALL_READ_WRITE_PATHS="${STATE_PATHS[*]} $READ_WRITE_PATHS"

PROPERTY_ARGS=()
for property in \
    User Group UMask NoNewPrivileges PrivateTmp PrivateDevices \
    ProtectSystem ProtectHome ProtectKernelTunables ProtectKernelModules \
    ProtectKernelLogs ProtectControlGroups RestrictSUIDSGID LockPersonality \
    RemoveIPC RestrictAddressFamilies SystemCallArchitectures; do
    value="$(show_property "$property")"
    PROPERTY_ARGS+=("--property=$property=$value")
done

PROPERTY_ARGS+=(
    "--property=WorkingDirectory=$WORKING_DIRECTORY"
    "--property=EnvironmentFile=$ENV_FILE"
    "--property=Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1"
    "--property=ReadOnlyPaths=$READ_ONLY_PATHS"
    "--property=ReadWritePaths=$ALL_READ_WRITE_PATHS"
    "--property=CapabilityBoundingSet="
    "--property=AmbientCapabilities="
)

exec sudo systemd-run \
    --quiet \
    --wait \
    --pipe \
    --collect \
    "${PROPERTY_ARGS[@]}" \
    "$PYTHON" -B -m tools.helm_history_readonly_probe
