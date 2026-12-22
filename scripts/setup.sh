#!/bin/sh
set -eu
umask 077
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
case "$(uname -s)" in
  Darwin) base="$HOME/Library/Application Support/social-discussion-top10" ;;
  Linux) base="$HOME/.local/share/social-discussion-top10" ;;
  *) echo 'Use setup_skill.py with Python 3.10+ on this platform.' >&2; exit 1 ;;
esac
export UV_PYTHON_INSTALL_DIR="$base/python"
for py in "$base"/python/*/bin/python3 python3 python; do
  if "$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    exec "$py" -B -X utf8 "$here/setup_skill.py" "$@"
  fi
done
if command -v uv >/dev/null 2>&1; then
  uvexe=uv
else
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) target=aarch64-apple-darwin; hash=81b811b57e4624df7ed3aac148e0359100d9962f3d9dce00aec533dc2e086731 ;;
    Darwin-x86_64) target=x86_64-apple-darwin; hash=20c47e4c1f630b8abaff8c291fa9b9aa300fef92c4fbff95adf198b55287cda7 ;;
    Linux-aarch64) target=aarch64-unknown-linux-gnu; hash=71279f8d3c67241e807b9d8db872d1bf541579fb9f08b7d1eb1682196d1e57dc ;;
    Linux-x86_64) target=x86_64-unknown-linux-gnu; hash=c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83 ;;
    *) echo 'Unsupported platform. Use Python 3.10+.' >&2; exit 1 ;;
  esac
  dest="$base/uv-0.13.7"
  mkdir -p "$dest"
  file="$dest/uv-$target.tar.gz"
  curl -fsSL --proto '=https' --proto-redir '=https' -o "$file" "https://github.com/astral-sh/uv/releases/download/0.13.7/uv-$target.tar.gz"
  if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum "$file" | cut -d' ' -f1)
  else
    actual=$(shasum -a 256 "$file" | cut -d' ' -f1)
  fi
  [ "$actual" = "$hash" ] || { echo 'uv checksum mismatch' >&2; exit 1; }
  tar -xzf "$file" -C "$dest" "uv-$target/uv"
  uvexe="$dest/uv-$target/uv"
fi
"$uvexe" python install 3.12 --no-bin --no-config
py=$("$uvexe" python find 3.12 --managed-python --no-project --no-config)
exec "$py" -B -X utf8 "$here/setup_skill.py" "$@"
