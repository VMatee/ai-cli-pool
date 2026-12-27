# Run before the updater and before loading user-supplied settings.
# Both Linux launchers pass their own directory here.
pool_security=$(dirname "$SELF")/../common/pool_security.py
command -v python3 >/dev/null || { echo "AI CLI Pool needs Python 3.9 or newer." >&2; exit 1; }
case "${1:-}" in
  lock|unlock|passwd|recovery|resetfactory|version) exec python3 -I "$pool_security" "$@" ;;
esac
POOL_GENERATION=$(python3 -I "$pool_security" "$@") || exit 1
