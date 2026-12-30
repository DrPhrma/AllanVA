#!/data/data/com.termux/files/usr/bin/sh
# Back up AllanVA and its ported NEXUS source. Never copy the encrypted vault.
set -eu
repo="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
dest="$HOME/storage/shared/AllanVABackup"
mkdir -p "$dest"
rm -rf "$dest/source"
mkdir -p "$dest/source"
cp -r "$repo/allanva" "$repo/nexus" "$repo/pyproject.toml" "$repo/requirements.txt" "$dest/source/"
echo "Backed up AllanVA source to internal storage: AllanVABackup/source"
