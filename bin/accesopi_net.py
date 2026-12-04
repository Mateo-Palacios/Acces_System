#!/usr/bin/python3
"""AccesoPi - gestor de red y reset de fabrica (se ejecuta como root)."""
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

USER = "teopi"
RUN = "/run/accesopi"
DATA = "/var/lib/accesopi"
DB = DATA + "/accesopi.db"
CONFIG = DATA + "/config.json"
KEY_FILE = DATA + "/secret.key"
SCHEMA = "/opt/accesopi/sql/schema.sql"
ESTADO = RUN + "/estado.json"
REDES = RUN + "/redes.json"
PENDING = RUN + "/wifi_pending.json"
AP = "AccesoPi-Setup"
STA = "AccesoPi-WiFi"


def log(msg):
    print(msg, flush=True)


def sh(*args, timeout=90):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def partir(linea):
    """Divide una linea de 'nmcli -t' respetando los dos puntos escapados."""
    campos, actual, esc = [], "", False
    for ch in linea:
        if esc:
            actual += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            campos.append(actual)
            actual = ""
        else:
            actual += ch
    campos.append(actual)
    return campos


def escribir_json(ruta, datos):
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        json.dump(datos, f)
    shutil.chown(tmp, USER, USER)
    os.replace(tmp, ruta)


def preparar_run():
    os.makedirs(RUN, exist_ok=True)
    shutil.chown(RUN, USER, USER)


def estado(modo, **extra):
    d = {"modo": modo, "t": time.time()}
    d.update(extra)
    escribir_json(ESTADO, d)


def asegurar_db():
    if os.path.exists(DB):
        return
    with open(SCHEMA) as f:
        sql = f.read()
    con = sqlite3.connect(DB)
    con.executescript(sql)
    con.close()
    shutil.chown(DB, USER, USER)
    log("Base de datos creada.")


def ip_actual():
    rc, out = sh("nmcli", "-g", "IP4.ADDRESS", "device", "show", "wlan0")
    if rc == 0 and out:
        return out.splitlines()[0].split("/")[0]
    return None


def escanear():
    sh("nmcli", "device", "wifi", "rescan", "ifname", "wlan0")
    time.sleep(5)
    rc, out = sh("nmcli", "-t", "-f", "SSID,SIGNAL", "device", "wifi", "list", "ifname", "wlan0")
    mejores = {}
    if rc == 0:
        for linea in out.splitlines():
            campos = partir(linea)
            if len(campos) < 2 or not campos[0]:
                continue
            try:
                senal = int(campos[1])
            except ValueError:
                senal = 0
            if senal >= mejores.get(campos[0], -1):
                mejores[campos[0]] = senal
    redes = [{"ssid": s, "signal": v} for s, v in sorted(mejores.items(), key=lambda x: -x[1])]
    escribir_json(REDES, redes)
    log("Redes encontradas: %d" % len(redes))


def modo_ap(error=None):
    escanear()
    for _ in range(3):
        rc, out = sh("nmcli", "con", "up", AP)
        log(out)
        if rc == 0:
            break
        time.sleep(3)
    rc, psk = sh("nmcli", "-s", "-g", "802-11-wireless-security.psk", "con", "show", AP)
    estado("AP", clave=psk if rc == 0 and psk else "AccesoPi2026", error=error)


def boot():
    preparar_run()
    for _ in range(30):
        if sh("nmcli", "general", "status")[0] == 0:
            break
        time.sleep(1)
    asegurar_db()
    if os.path.exists(CONFIG):
        estado("STA")
        log("Equipo configurado: modo cliente Wi-Fi.")
        return 0
    log("Sin configuracion: iniciando modo AP.")
    modo_ap()
    return 0


def aplicar():
    preparar_run()
    time.sleep(4)                      # deja que la web termine de responder
    try:
        with open(PENDING) as f:
            datos = json.load(f)
        os.remove(PENDING)
        ssid = datos["ssid"]
    except (OSError, ValueError, KeyError):
        modo_ap(error="No se recibieron los datos de la red. Intente de nuevo.")
        return 1
    clave = datos.get("password", "")
    oculto = bool(datos.get("oculto"))
    estado("CONECTANDO", ssid=ssid)
    sh("nmcli", "con", "down", AP)
    sh("nmcli", "con", "delete", STA)
    args = ["nmcli", "con", "add", "type", "wifi", "ifname", "wlan0", "con-name", STA,
            "ssid", ssid, "connection.autoconnect", "yes",
            "802-11-wireless.hidden", "yes" if oculto else "no"]
    if clave:
        args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", clave]
    rc, out = sh(*args)
    ip = None
    if rc == 0:
        rc, out = sh("nmcli", "--wait", "30", "con", "up", STA, timeout=60)
        if rc == 0:
            for _ in range(15):
                ip = ip_actual()
                if ip:
                    break
                time.sleep(1)
    log("Resultado: rc=%s ip=%s %s" % (rc, ip, out))
    if ip:
        escribir_json(CONFIG, {"configurado": True, "ssid": ssid})
        estado("STA", ssid=ssid, ip=ip)
        return 0
    sh("nmcli", "con", "delete", STA)
    modo_ap(error="No se pudo conectar a '%s'. Revise la contraseña (y que sea una red de 2,4 GHz)." % ssid)
    return 1


def reset():
    preparar_run()
    log("RESET DE FABRICA")
    estado("RESET")
    sh("systemctl", "stop", "accesopi-web.service")
    sh("systemctl", "stop", "accesopi-hw.service")
    for ruta in (DB, DB + "-wal", DB + "-shm", CONFIG, KEY_FILE,
                 RUN + "/enroll.json", PENDING, REDES):
        try:
            os.remove(ruta)
        except OSError:
            pass
    rc, out = sh("nmcli", "-t", "-f", "NAME,TYPE", "con", "show")
    for linea in out.splitlines():
        campos = partir(linea)
        if len(campos) >= 2 and campos[1] == "802-11-wireless" and campos[0] != AP:
            sh("nmcli", "con", "delete", "id", campos[0])
            log("Perfil Wi-Fi borrado: " + campos[0])
    for f in glob.glob("/etc/netplan/*.yaml"):
        try:
            with open(f) as fh:
                if "wifis:" in fh.read():
                    os.remove(f)
                    log("Netplan Wi-Fi borrado: " + f)
        except OSError:
            pass
    sh("sync")
    sh("systemctl", "reboot")
    return 0


if __name__ == "__main__":
    acciones = {"boot": boot, "apply": aplicar, "reset": reset}
    if len(sys.argv) < 2 or sys.argv[1] not in acciones:
        print("Uso: accesopi_net.py boot|apply|reset")
        sys.exit(2)
    sys.exit(acciones[sys.argv[1]]() or 0)
