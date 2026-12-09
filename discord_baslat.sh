#!/usr/bin/env bash
# Discord'u kapatır ve engel aşma proxy'si ile yeniden açar.
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
    echo "python3 bulunamadı. Kurun: sudo apt install python3  (Fedora: sudo dnf install python3)"
    exit 1
fi
pkill -x Discord 2>/dev/null
pkill -x discord 2>/dev/null
sleep 1
python3 discord_bypass.py --discord "$@"
