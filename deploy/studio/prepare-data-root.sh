#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Użycie: sudo bash deploy/studio/prepare-data-root.sh [DATA_ROOT]" >&2
  exit 2
}

[[ $# -le 1 ]] || usage
requested_root="${1:-/var/lib/business-studio}"
[[ "$requested_root" == /* ]] || {
  echo "DATA_ROOT musi być ścieżką bezwzględną." >&2
  exit 2
}
[[ ! -L "$requested_root" ]] || {
  echo "DATA_ROOT nie może być dowiązaniem symbolicznym." >&2
  exit 2
}
command -v realpath >/dev/null 2>&1 || {
  echo "Wymagane jest narzędzie realpath." >&2
  exit 2
}

data_root="$(realpath -m -- "$requested_root")"
case "$data_root" in
  /var/lib/business-studio|/tmp/*) ;;
  *)
    echo "Dozwolony jest /var/lib/business-studio lub katalog testowy pod /tmp." >&2
    exit 2
    ;;
esac
[[ "$data_root" != /var/lib/business-studio/previews ]] || {
  echo "DATA_ROOT nie może wskazywać katalogu previews." >&2
  exit 2
}
[[ ! -L "$data_root" && ! -L "$data_root/previews" ]] || {
  echo "DATA_ROOT i previews nie mogą być dowiązaniami symbolicznymi." >&2
  exit 2
}

install -d -- "$data_root" "$data_root/previews"
chown -- 10001:10001 "$data_root" "$data_root/previews"
chmod 0750 -- "$data_root" "$data_root/previews"
for directory in "$data_root" "$data_root/previews"; do
  ownership="$(stat -c '%u:%g:%a' -- "$directory")"
  [[ "$ownership" == 10001:10001:750 ]] || {
    echo "Nie udało się ustawić właściciela i trybu 10001:10001/0750 dla $directory (jest $ownership)." >&2
    exit 1
  }
done

echo "Uprawnienia Studio ustawione: $data_root i $data_root/previews (10001:10001, 0750)."
