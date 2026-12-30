#!/bin/sh
set -eu
binary=$1
mode=$2
fixture=$(mktemp -d)
trap 'unlink "$fixture/cli" 2>/dev/null || true; rmdir "$fixture"' EXIT
cat >"$fixture/cli" <<'SH'
#!/bin/sh
set -eu
[ "$*" = 'project list --json' ]
case "$PODCASTIFICATOR_SMOKE_STATE" in
    ready) printf '%s\n' '{"version":1,"projects":[{"name":"cafe","title":"Café","stage":"edit","date":"2025-02-03"}]}' ;;
    empty) printf '%s\n' '{"version":1,"projects":[]}' ;;
    error) printf '%s\n' '{"version":1,"error":{"code":"failed"}}'; exit 1 ;;
    incompatible) printf '%s\n' '{"version":2}' ;;
esac
SH
chmod +x "$fixture/cli"
export QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software PODCASTIFICATOR_CLI="$fixture/cli"
case "$mode" in
    default) unset QT_QUICK_CONTROLS_STYLE ;;
    desktop) export QT_QUICK_CONTROLS_STYLE=org.kde.desktop PODCASTIFICATOR_SMOKE_STYLE=org.kde.desktop ;;
    fallback) export QT_QUICK_CONTROLS_STYLE=org.kde.union PODCASTIFICATOR_SMOKE_STYLE=org.kde.desktop ;;
    union) export QT_QUICK_CONTROLS_STYLE=org.kde.union PODCASTIFICATOR_SMOKE_STYLE=org.kde.union ;;
    *) exit 2 ;;
esac
for state in ready empty incompatible error; do
    PODCASTIFICATOR_SMOKE_STATE="$state" "$binary" --smoke
done
PODCASTIFICATOR_CLI="$fixture/missing" PODCASTIFICATOR_SMOKE_STATE=missing "$binary" --smoke
