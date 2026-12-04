#!/usr/bin/env python3
"""Demonio de hardware de AccesoPi: RC522 + OLED + LEDs + pulsador."""
import datetime
import json
import os
import re
import signal
import sqlite3
import subprocess
import time

import gpiod
import spidev
from gpiod.line import Bias, Direction, Value
from luma.core.interface.serial import i2c
from luma.core.render import canvas
from luma.oled.device import ssd1306
from PIL import ImageFont

DB = "/var/lib/accesopi/accesopi.db"
LED_VERDE, LED_ROJO, BOTON = 17, 27, 23
T_CONCEDIDO, T_DENEGADO, T_RESET = 3.0, 2.0, 5.0

RUNNING = True


def _stop(*_):
    global RUNNING
    RUNNING = False


signal.signal(signal.SIGINT, _stop)
signal.signal(signal.SIGTERM, _stop)

# ---------------------------------------------------------------- RC522 ---
spi = spidev.SpiDev()


def w(a, v):
    spi.xfer2([(a << 1) & 0x7E, v])


def r(a):
    return spi.xfer2([((a << 1) & 0x7E) | 0x80, 0])[1]


def set_bits(a, m):
    w(a, r(a) | m)


def clear_bits(a, m):
    w(a, r(a) & (~m & 0xFF))


def rfid_init():
    spi.open(0, 0)
    spi.max_speed_hz = 1000000
    w(0x01, 0x0F)
    time.sleep(0.05)
    w(0x2A, 0x8D)
    w(0x2B, 0x3E)
    w(0x2D, 30)
    w(0x2C, 0)
    w(0x15, 0x40)
    w(0x11, 0x3D)
    set_bits(0x14, 0x03)


def transceive(data, framing=0):
    w(0x04, 0x7F)
    set_bits(0x0A, 0x80)
    w(0x01, 0x00)
    for b in data:
        w(0x09, b)
    w(0x0D, framing)
    w(0x01, 0x0C)
    set_bits(0x0D, 0x80)
    n = 0
    for _ in range(2000):
        n = r(0x04)
        if n & 0x31:
            break
    clear_bits(0x0D, 0x80)
    if not (n & 0x30) or (r(0x06) & 0x1B):
        return None
    return [r(0x09) for _ in range(r(0x0A) & 0x7F)]


def leer_uid():
    x = transceive([0x26], 0x07)
    if not x or len(x) != 2:
        return None
    x = transceive([0x93, 0x20])
    if not x or len(x) != 5 or (x[0] ^ x[1] ^ x[2] ^ x[3]) != x[4]:
        return None
    return ":".join("%02X" % b for b in x[:4])


# ------------------------------------------------------------ OLED / GPIO ---
device = ssd1306(i2c(port=1, address=0x3C), width=128, height=64)
try:
    FUENTE = ImageFont.load_default(size=14)
except TypeError:
    FUENTE = ImageFont.load_default()


def mostrar(lineas):
    with canvas(device) as d:
        for i, t in enumerate(lineas):
            d.text((2, 2 + i * 20), t, font=FUENTE, fill="white")


gpio = gpiod.request_lines(
    "/dev/gpiochip0",
    consumer="accesopi",
    config={
        (LED_VERDE, LED_ROJO): gpiod.LineSettings(
            direction=Direction.OUTPUT, output_value=Value.INACTIVE),
        BOTON: gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.PULL_UP),
    },
)


def led(pin, encendido):
    gpio.set_value(pin, Value.ACTIVE if encendido else Value.INACTIVE)


def boton_presionado():
    return gpio.get_value(BOTON) == Value.INACTIVE


# ------------------------------------------------------------ Base datos ---
def en_horario(inicio, fin, ahora):
    if inicio <= fin:
        return inicio <= ahora <= fin
    return ahora >= inicio or ahora <= fin      # turno nocturno


def verificar(uid):
    """Devuelve (concedido, nombre, resultado, usuario_id)."""
    con = sqlite3.connect(DB, timeout=5)
    con.execute("PRAGMA foreign_keys = ON")
    fila = con.execute(
        "SELECT id, nombre, activo, hora_inicio, hora_fin, dias_semana "
        "FROM usuarios WHERE uid_rfid = ?", (uid,)).fetchone()
    con.close()
    if fila is None:
        return False, "Desconocido", "DENEGADO_NO_REGISTRADO", None
    uid_id, nombre, activo, ini, fin, dias = fila
    if not activo:
        return False, nombre, "DENEGADO_INACTIVO", uid_id
    ahora = datetime.datetime.now()
    dias_ok = [d.strip() for d in dias.split(",")]
    if str(ahora.isoweekday()) not in dias_ok or not en_horario(
            ini, fin, ahora.strftime("%H:%M")):
        return False, nombre, "DENEGADO_HORARIO", uid_id
    return True, nombre, "CONCEDIDO", uid_id


def registrar(uid, usuario_id, nombre, resultado):
    con = sqlite3.connect(DB, timeout=5)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute(
        "INSERT INTO registros_acceso "
        "(uid_rfid, usuario_id, nombre_snapshot, resultado) VALUES (?,?,?,?)",
        (uid, usuario_id, nombre, resultado))
    con.commit()
    con.close()


MOTIVOS = {
    "DENEGADO_NO_REGISTRADO": "No registrada",
    "DENEGADO_INACTIVO": "Usuario inactivo",
    "DENEGADO_HORARIO": "Fuera de horario",
}


ENROLL = "/run/accesopi/enroll.json"
T_ENROLL = 30


def enroll_activo():
    try:
        with open(ENROLL) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    return (d.get("estado") == "esperando"
            and time.time() - d.get("solicitado", 0) < T_ENROLL)


def enroll_guardar(uid):
    tmp = ENROLL + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"estado": "leido", "uid": uid, "solicitado": time.time()}, f)
    os.replace(tmp, ENROLL)


def atender_tarjeta(uid):
    if enroll_activo():
        enroll_guardar(uid)
        print(time.strftime("%H:%M:%S"), "ENROLL", uid, flush=True)
        mostrar(["Tarjeta leida", uid[:11]])
        led(LED_VERDE, True)
        time.sleep(1.0)
        led(LED_VERDE, False)
        return
    t0 = time.monotonic()
    ok, nombre, res, uid_id = verificar(uid)
    registrar(uid, uid_id, nombre, res)
    print(time.strftime("%H:%M:%S"), uid, nombre, res, flush=True)
    if ok:
        mostrar(["Acceso", "Concedido", nombre[:14]])
        led(LED_VERDE, True)
        print("LATENCIA_MS %.0f" % ((time.monotonic() - t0) * 1000), flush=True)
        time.sleep(T_CONCEDIDO)
        led(LED_VERDE, False)
    else:
        mostrar(["Acceso", "Denegado", MOTIVOS[res]])
        led(LED_ROJO, True)
        print("LATENCIA_MS %.0f" % ((time.monotonic() - t0) * 1000), flush=True)
        time.sleep(T_DENEGADO)
        led(LED_ROJO, False)


# ------------------------------------------------------------- Principal ---
_ip_cache = ["", 0.0]


def ip_wifi():
    if time.time() - _ip_cache[1] > 5:
        try:
            out = subprocess.run(["ip", "-4", "-o", "addr", "show", "wlan0"],
                                 capture_output=True, text=True, timeout=3).stdout
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            _ip_cache[0] = m.group(1) if m else ""
        except (OSError, subprocess.SubprocessError):
            _ip_cache[0] = ""
        _ip_cache[1] = time.time()
    return _ip_cache[0]


def pantalla_reposo():
    try:
        with open("/run/accesopi/estado.json") as f:
            est = json.load(f)
    except (OSError, ValueError):
        est = {}
    modo = est.get("modo")
    if modo == "AP":
        if int(time.time() / 3) % 2 == 0:
            return ["Config inicial", "Red WiFi:", "AccesoPi-Setup"]
        return ["Clave:", est.get("clave", ""), "10.42.0.1"]
    if modo == "CONECTANDO":
        return ["Conectando", "a la red", "WiFi..."]
    ip = ip_wifi()
    return ["AccesoPi", ("IP " + ip) if ip else "Sin red WiFi", time.strftime("%H:%M:%S")]


def main():
    rfid_init()
    print("AccesoPi listo. Esperando tarjetas...", flush=True)
    inicio_press = None
    libres = 0
    ultimo_seg = None
    try:
        while RUNNING:
            if boton_presionado():
                libres = 0
                if inicio_press is None:
                    inicio_press = time.monotonic()
                t = time.monotonic() - inicio_press
                if t >= 0.5:
                    if t < T_RESET:
                        mostrar(["Reset fabrica", "Mantenga...", "%.0f s" % (T_RESET - t)])
                        led(LED_ROJO, int(t * 5) % 2 == 0)
                    else:
                        led(LED_ROJO, False)
                        mostrar(["RESET", "Reiniciando..."])
                        print("RESET DE FABRICA: ejecutando", flush=True)
                        subprocess.run(["sudo", "-n", "systemctl", "start", "--no-block",
                                        "accesopi-reset.service"], timeout=20)
                        while RUNNING and boton_presionado():
                            time.sleep(0.05)
                        inicio_press = None
                        ultimo_seg = None
                time.sleep(0.05)
                continue

            libres += 1
            if inicio_press is not None:
                if libres >= 3:                 # soltado de forma estable
                    inicio_press = None
                    led(LED_ROJO, False)
                    ultimo_seg = None
                time.sleep(0.02)
                continue

            uid = leer_uid()
            if uid:
                atender_tarjeta(uid)
                ultimo_seg = None
                continue

            seg = int(time.time())
            if seg != ultimo_seg:
                ultimo_seg = seg
                mostrar(pantalla_reposo())
            time.sleep(0.1)
    finally:
        led(LED_VERDE, False)
        led(LED_ROJO, False)
        device.clear()
        gpio.release()
        spi.close()
        print("AccesoPi detenido.", flush=True)


if __name__ == "__main__":
    main()
