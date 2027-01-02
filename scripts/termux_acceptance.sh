#!/data/data/com.termux/files/usr/bin/bash
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PASS=0
WARN=0
FAIL=0
TEMP_STORAGE_FILE=""

cleanup() {
    if [ -n "$TEMP_STORAGE_FILE" ]; then
        rm -f "$TEMP_STORAGE_FILE" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

pass() { printf '[PASS] %s\n' "$1"; PASS=$((PASS + 1)); }
warn() { printf '[WARN] %s\n' "$1"; WARN=$((WARN + 1)); }
fail() { printf '[FAIL] %s\n' "$1"; FAIL=$((FAIL + 1)); }

printf 'AllanVA Termux acceptance preflight\n'
printf 'Repository: %s\n\n' "$ROOT"

if command -v python >/dev/null 2>&1; then
    PYTHON_VERSION="$(python -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
    case "$PYTHON_VERSION" in
        3.11|3.12|3.13|3.14) pass "Python $PYTHON_VERSION" ;;
        *) fail "Python 3.11+ expected, found ${PYTHON_VERSION:-unknown}" ;;
    esac
else
    fail "Python is not installed or not on PATH"
fi

if [ "$FAIL" -eq 0 ]; then
    if python -m compileall -q allanva nexus; then
        pass "AllanVA/NEXUS modules compile"
    else
        fail "Python compilation failed"
    fi

    if [ "${ALLANVA_SKIP_TESTS:-0}" = "1" ]; then
        warn "Unit tests skipped by ALLANVA_SKIP_TESTS=1"
    elif python -m unittest discover -s tests -p 'test_*.py'; then
        pass "Unit test suite"
    else
        fail "Unit test suite failed"
    fi
fi

check_command() {
    local command_name="$1"
    local description="$2"
    if command -v "$command_name" >/dev/null 2>&1; then
        pass "$description ($command_name)"
    else
        warn "$description unavailable ($command_name)"
    fi
}

printf '\nAndroid/Termux integrations\n'
check_command termux-battery-status "Termux:API bridge"
check_command termux-notification "Termux notifications"
check_command termux-speech-to-text "Speech input"
check_command termux-tts-speak "Text-to-speech"
check_command termux-microphone-record "Microphone recording"
check_command termux-job-scheduler "Android JobScheduler bridge"
check_command termux-open "Android intent opener"
check_command rish "Shizuku bridge"
check_command tesseract "Tesseract OCR"
check_command pdftoppm "PDF page renderer"
check_command ffmpeg "Audio/video helper"
check_command curl "HTTP diagnostics"

SHARED="$HOME/storage/shared"
if [ -d "$SHARED" ] && [ -w "$SHARED" ]; then
    TEMP_STORAGE_FILE="$SHARED/.allanva-preflight-$$"
    if (umask 077 && : > "$TEMP_STORAGE_FILE") 2>/dev/null; then
        pass "Shared storage is readable and writable"
    else
        warn "Shared storage exists but is not writable"
        TEMP_STORAGE_FILE=""
    fi
else
    warn "Shared storage not linked; run termux-setup-storage and grant access"
fi

if command -v rish >/dev/null 2>&1; then
    if rish -c 'id' >/dev/null 2>&1; then
        pass "Shizuku command bridge responds"
    else
        warn "Shizuku is installed but not authorised or not running"
    fi
fi

if command -v curl >/dev/null 2>&1; then
    if curl -fsS --max-time 2 http://127.0.0.1:9222/json/version >/dev/null 2>&1; then
        pass "Local browser CDP endpoint responds on 127.0.0.1:9222"
    else
        warn "Browser CDP endpoint is not active on 127.0.0.1:9222"
    fi
    if curl -fsS --max-time 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        pass "Local Ollama endpoint responds on 127.0.0.1:11434"
    else
        warn "Local Ollama endpoint is not active on 127.0.0.1:11434"
    fi
fi

printf '\nResults: %d passed, %d warnings, %d failures\n' "$PASS" "$WARN" "$FAIL"
if [ "$FAIL" -eq 0 ]; then
    printf 'Preflight completed. Warnings mean optional integrations need setup or device testing.\n'
    exit 0
fi
printf 'Fix the failures before running AllanVA on this device.\n'
exit 1
