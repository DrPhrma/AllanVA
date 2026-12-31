#!/data/data/com.termux/files/usr/bin/bash
set -eu
if [ -z "${PREFIX:-}" ] || [ ! -d "$PREFIX" ]; then
  echo "Run this script inside Termux."
  exit 1
fi
echo "This installs AllanVA's Termux runtime and optional local tools."
echo "It does not install an Android APK or grant Android permissions."
printf "Type YES to continue: "
read -r answer
if [ "$answer" != "YES" ]; then
  echo "Cancelled. Nothing was installed."
  exit 0
fi
pkg update
pkg install -y python python-cryptography git curl wget openssh termux-tools termux-api tesseract poppler ffmpeg
python -m pip install --upgrade pip
python -m pip install httpx requests beautifulsoup4 mutagen
python -m pip install -e . --no-deps
echo "Dependencies installed. Start AllanVA with: python -m allanva"
echo "Optional: install the Termux:API Android companion app from the same trusted source as Termux."
echo "Optional: run termux-setup-storage only if you want shared-storage file tools."
