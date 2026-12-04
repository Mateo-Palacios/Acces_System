#!/bin/bash
# Crea el perfil del punto de acceso de configuracion (AccesoPi-Setup) en NetworkManager
# y la regla DNS del portal cautivo. Ejecutar una sola vez, con sudo.
set -e
apt install -y dnsmasq-base
nmcli con delete AccesoPi-Setup 2>/dev/null || true
nmcli con add type wifi ifname wlan0 con-name AccesoPi-Setup ssid AccesoPi-Setup mode ap \
  802-11-wireless.band bg 802-11-wireless.channel 6 \
  ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "AccesoPi2026" connection.autoconnect no
mkdir -p /etc/NetworkManager/dnsmasq-shared.d
cp "$(dirname "$0")/../etc/NetworkManager/dnsmasq-shared.d/accesopi-captive.conf" \
   /etc/NetworkManager/dnsmasq-shared.d/accesopi-captive.conf
nmcli -t -f NAME,TYPE,DEVICE con show
