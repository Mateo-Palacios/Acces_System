# AccesoPi – Sistema Autónomo de Control de Acceso y Registro de Asistencia (Linux embebido)

Raspberry Pi Zero 2 W + lector RFID RC522 + OLED SSD1306 + LEDs verde/rojo + pulsador de reset.
Proyecto de *Programación de Sistemas Linux Embebidos* – Manizales, Colombia.

**Autores:** Santiago Alzate Serna, Mateo Palacios Lopez, Johan Andrey Buritica Arbelaez
**Docente:** Juan Bernardo Gomez Mendoza

## Funcionamiento
- Primer arranque / reset de fábrica: AP WPA2 `AccesoPi-Setup` + portal cautivo y asistente web.
- Operación: valida UID RFID (SQLite, WAL), LED/OLED y bitácora con horarios (incluye nocturnos).
- Panel web (FastAPI, puerto 80): usuarios, horarios, historial, CSV, registro asistido de tarjetas.
- Reset de fábrica: pulsador 5 s (borra DB, config y perfiles Wi-Fi/netplan y reinicia).

## Estructura
| Carpeta | Contenido (ruta en la Pi) |
|---|---|
| `bin/` | `accesopi_hw.py`, `accesopi_net.py` (`/opt/accesopi/bin`) |
| `web/` | `app.py` (`/opt/accesopi/web`) |
| `sql/` | `schema.sql` (`/opt/accesopi/sql`) |
| `systemd/` | unidades `accesopi-{boot,hw,web,apply,reset}.service` (`/etc/systemd/system`) |
| `scripts/` | `crear_ap.sh` (perfil del AP, una sola vez) |
| `etc/` | `sudoers.d/accesopi`, `NetworkManager/dnsmasq-shared.d/accesopi-captive.conf` |
| `tests/` | `test_unitarias.py` |
| `docs/` | informe técnico (LaTeX/PDF) |

## Pinout
RC522: SDA 24, SCK 23, MOSI 19, MISO 21, RST 22, 3V3 1, GND 6 · OLED: SDA 3, SCL 5, VCC 17, GND 9 ·
LED verde GPIO17 (pin 11) · LED rojo GPIO27 (pin 13) · Pulsador GPIO23 (pin 16) + GND (pin 20).

## Instalación (en la Raspberry Pi, usuario `teopi`)
1. Raspberry Pi OS Lite 64-bit (Debian 13). Habilitar SPI e I2C con `sudo raspi-config`
   y añadir el usuario a los grupos: `sudo usermod -aG spi,i2c,gpio teopi`.
2. Paquetes: `sudo apt install -y python3-libgpiod python3-venv python3-dev i2c-tools sqlite3 network-manager`
3. Directorios y entorno virtual:
   ```
   sudo mkdir -p /opt/accesopi /var/lib/accesopi
   sudo chown -R teopi:teopi /opt/accesopi /var/lib/accesopi
   cp -r bin web sql /opt/accesopi/
   python3 -m venv --system-site-packages /opt/accesopi/venv
   /opt/accesopi/venv/bin/pip install fastapi "uvicorn[standard]" jinja2 python-multipart itsdangerous bcrypt luma.oled spidev
   ```
4. Punto de acceso y portal cautivo: `sudo bash scripts/crear_ap.sh`
5. Servicios y sudoers:
   ```
   sudo cp systemd/*.service /etc/systemd/system/
   sudo cp etc/sudoers.d/accesopi /etc/sudoers.d/accesopi && sudo chmod 440 /etc/sudoers.d/accesopi
   sudo visudo -cf /etc/sudoers.d/accesopi
   sudo systemctl daemon-reload
   sudo systemctl enable --now accesopi-boot accesopi-hw accesopi-web
   ```
6. Sin configuración previa el equipo crea la red `AccesoPi-Setup`; la clave se muestra en la pantalla OLED.

> Nota: la clave del AP (`AccesoPi2026`) es fija y está en `scripts/crear_ap.sh`; es una limitación
> declarada en el informe.

## Pruebas
`python3 tests/test_unitarias.py -v` ejecuta 23 pruebas unitarias de la lógica (horarios incluidos los nocturnos, decisión de acceso, validación de UID y horarios, CSV seguro, parser de `nmcli`). No requieren hardware.

## Seguridad
No se versionan `accesopi.db`, `config.json` ni `secret.key` (ver `.gitignore`).
