#!/usr/bin/env python3
"""AccesoPi - Panel web de administracion (FastAPI)."""
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from urllib.parse import urlencode

import bcrypt
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from jinja2 import DictLoader, Environment
from starlette.middleware.sessions import SessionMiddleware

DB = "/var/lib/accesopi/accesopi.db"
KEY_FILE = "/var/lib/accesopi/secret.key"
DIAS = [(1, "Lun"), (2, "Mar"), (3, "Mié"), (4, "Jue"),
        (5, "Vie"), (6, "Sáb"), (7, "Dom")]
NOMBRE_DIA = {str(n): t for n, t in DIAS}

# ------------------------------------------------------------ Plantillas ---
BASE = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AccesoPi</title><style>
*{box-sizing:border-box}body{font-family:system-ui,Arial,sans-serif;margin:0;background:#f2f4f7;color:#1b2430}
header{background:#1f3a5f;color:#fff;padding:.7rem 1rem;display:flex;gap:1rem;align-items:center;flex-wrap:wrap}
header nav{display:flex;gap:1rem;flex:1}header a{color:#fff;text-decoration:none;font-weight:600}
header form{margin:0}
main{max-width:900px;margin:0 auto;padding:1rem}
.card{background:#fff;border-radius:10px;padding:1rem;margin-bottom:1rem;box-shadow:0 1px 3px #0002}
label{display:block;margin:.5rem 0;font-weight:600;font-size:.9rem}
input:not([type=checkbox]){width:100%;padding:.6rem;border:1px solid #b8c2cc;border-radius:6px;font-size:1rem}
.row{display:flex;gap:1rem}.row label{flex:1}.dias label{display:inline-block;margin-right:.8rem;font-weight:400}
button,.btn{background:#1f6feb;color:#fff;border:0;border-radius:6px;padding:.6rem 1rem;font-size:1rem;cursor:pointer;text-decoration:none;display:inline-block}
button.link{background:none;padding:0;text-decoration:underline;color:#fff}
button.rojo{background:#c0392b;padding:.3rem .6rem;font-size:.85rem}
.btn.peq{padding:.3rem .6rem;font-size:.85rem}
.msg{padding:.7rem 1rem;border-radius:8px;margin-bottom:1rem}.msg.ok{background:#d8f3dc}.msg.err{background:#fdd}
.tabla{overflow-x:auto}table{width:100%;border-collapse:collapse;background:#fff}
th,td{padding:.5rem;border-bottom:1px solid #e3e8ee;text-align:left;font-size:.9rem;white-space:nowrap}
.okt{color:#1a7f37;font-weight:600}.errt{color:#c0392b;font-weight:600}
</style></head><body>
<header><strong>AccesoPi</strong>
{% if admin %}<nav><a href="/usuarios">Usuarios</a><a href="/registros">Bit&aacute;cora</a></nav>
<form method="post" action="/logout"><input type="hidden" name="csrf" value="{{ csrf }}">
<button class="link">Salir</button></form>{% endif %}</header>
<main>{% if flash %}<div class="msg {{ flash[0] }}">{{ flash[1] }}</div>{% endif %}
{% block body %}{% endblock %}</main></body></html>"""

SETUP = """{% extends "base.html" %}{% block body %}
<h2>Configuraci&oacute;n inicial</h2>
<form method="post" action="/setup" class="card">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Usuario administrador<input name="username" required minlength="3" maxlength="32"></label>
<label>Contrase&ntilde;a (m&iacute;nimo 8 caracteres)<input type="password" name="password" required minlength="8" maxlength="72"></label>
<label>Repetir contrase&ntilde;a<input type="password" name="password2" required minlength="8" maxlength="72"></label>
<button>Crear administrador</button></form>{% endblock %}"""

LOGIN = """{% extends "base.html" %}{% block body %}
<h2>Iniciar sesi&oacute;n</h2>
<form method="post" action="/login" class="card">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Usuario<input name="username" required autocomplete="username"></label>
<label>Contrase&ntilde;a<input type="password" name="password" required autocomplete="current-password"></label>
<button>Entrar</button></form>{% endblock %}"""

USUARIOS = """{% extends "base.html" %}{% block body %}
<h2>Registrar tarjeta</h2>
<form method="post" action="/usuarios/nuevo" class="card">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Nombre<input name="nombre" required maxlength="60"></label>
<div class="row" style="align-items:end">
<label>UID de la tarjeta<input id="uid" name="uid" required placeholder="F7:CD:18:06" maxlength="30"></label>
<div><button type="button" id="btnleer" style="margin-bottom:.5rem">Leer con el lector</button></div></div>
<p id="estado" style="margin:.2rem 0 .6rem;font-size:.9rem"></p>
<script>
(function(){
var btn=document.getElementById('btnleer'),est=document.getElementById('estado'),uid=document.getElementById('uid'),timer=null;
function msg(t){est.textContent=t;}
function parar(){clearInterval(timer);timer=null;btn.disabled=false;}
function consultar(){
 fetch('/api/enroll/estado').then(function(r){return r.json();}).then(function(d){
  if(d.estado==='esperando'){msg('Acerque la tarjeta al lector... ('+d.restante+' s)');}
  else if(d.estado==='leido'){parar();uid.value=d.uid;
   msg(d.existe?('Esa tarjeta ya est\u00e1 registrada a nombre de '+d.nombre+'.'):'Tarjeta le\u00edda. Complete el nombre y guarde.');}
  else if(d.estado==='expirado'){parar();msg('Tiempo agotado. Intente de nuevo.');}
  else if(d.estado==='error'){parar();msg('No se pudo comunicar con el lector.');}
  else{parar();}
 }).catch(function(){parar();msg('Error de conexi\u00f3n.');});
}
btn.addEventListener('click',function(){
 btn.disabled=true;msg('Iniciando...');
 var fd=new FormData();fd.append('csrf','{{ csrf }}');
 fetch('/api/enroll/iniciar',{method:'POST',body:fd}).then(function(r){return r.json();}).then(function(d){
  if(d.estado==='esperando'){consultar();timer=setInterval(consultar,1000);}
  else{parar();msg('No se pudo iniciar la lectura.');}
 }).catch(function(){parar();msg('Error de conexi\u00f3n.');});
});
})();
</script>
<div class="row"><label>Desde<input type="time" name="hora_inicio" value="00:00" required></label>
<label>Hasta<input type="time" name="hora_fin" value="23:59" required></label></div>
<div class="dias">{% for n, t in dias %}<label><input type="checkbox" name="dias" value="{{ n }}" checked> {{ t }}</label>{% endfor %}</div>
<button>Guardar</button></form>
<h2>Usuarios ({{ usuarios|length }})</h2>
<div class="tabla card"><table>
<tr><th>Nombre</th><th>UID</th><th>Estado</th><th>Horario</th><th>D&iacute;as</th><th></th></tr>
{% for u in usuarios %}<tr><td>{{ u.nombre }}</td><td>{{ u.uid_rfid }}</td>
<td class="{{ 'okt' if u.activo else 'errt' }}">{{ 'Activo' if u.activo else 'Suspendido' }}</td>
<td>{{ u.hora_inicio }}&ndash;{{ u.hora_fin }}</td><td>{{ u.dias_txt }}</td>
<td><a class="btn peq" href="/usuarios/{{ u.id }}/editar">Editar</a>
<form method="post" action="/usuarios/{{ u.id }}/eliminar" style="display:inline"
onsubmit="return confirm('Eliminar a este usuario?')">
<input type="hidden" name="csrf" value="{{ csrf }}"><button class="rojo">Eliminar</button></form></td></tr>
{% else %}<tr><td colspan="6">No hay usuarios registrados.</td></tr>{% endfor %}
</table></div>{% endblock %}"""

EDITAR = """{% extends "base.html" %}{% block body %}
<h2>Editar usuario</h2>
<form method="post" action="/usuarios/{{ u.id }}/editar" class="card">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label>Nombre<input name="nombre" required maxlength="60" value="{{ u.nombre }}"></label>
<label>UID (no editable)<input value="{{ u.uid_rfid }}" disabled></label>
<label><input type="checkbox" name="activo" value="1" {{ 'checked' if u.activo }}> Activo</label>
<div class="row"><label>Desde<input type="time" name="hora_inicio" value="{{ u.hora_inicio }}" required></label>
<label>Hasta<input type="time" name="hora_fin" value="{{ u.hora_fin }}" required></label></div>
<div class="dias">{% for n, t in dias %}<label><input type="checkbox" name="dias" value="{{ n }}" {{ 'checked' if n|string in sel }}> {{ t }}</label>{% endfor %}</div>
<button>Guardar cambios</button> <a class="btn" style="background:#6b7785" href="/usuarios">Cancelar</a>
</form>{% endblock %}"""

REGISTROS = """{% extends "base.html" %}{% block body %}
<h2>Bit&aacute;cora de accesos</h2>
<form method="get" action="/registros" class="card">
<div class="row"><label>Desde<input type="date" name="desde" value="{{ desde }}"></label>
<label>Hasta<input type="date" name="hasta" value="{{ hasta }}"></label></div>
<label>Usuario o UID<input name="q" value="{{ q }}" maxlength="60"></label>
<button>Filtrar</button> <a class="btn" style="background:#1a7f37" href="/registros.csv?{{ qs }}">Descargar CSV</a></form>
<p>Mostrando {{ filas|length }} registro(s){% if filas|length >= limite %} (m&aacute;ximo {{ limite }}){% endif %}.</p>
<div class="tabla card"><table>
<tr><th>Fecha y hora</th><th>UID</th><th>Usuario</th><th>Resultado</th></tr>
{% for f in filas %}<tr><td>{{ f.fecha }}</td><td>{{ f.uid_rfid }}</td><td>{{ f.nombre_snapshot }}</td>
<td class="{{ 'okt' if f.resultado == 'CONCEDIDO' else 'errt' }}">{{ f.resultado }}</td></tr>
{% else %}<tr><td colspan="4">Sin registros.</td></tr>{% endfor %}
</table></div>{% endblock %}"""

ENV = Environment(loader=DictLoader({
    "base.html": BASE, "setup.html": SETUP, "login.html": LOGIN,
    "usuarios.html": USUARIOS, "editar.html": EDITAR, "registros.html": REGISTROS,
}), autoescape=True)

# ---------------------------------------------------------------- Utiles ---
def load_secret():
    if not os.path.exists(KEY_FILE):
        fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    with open(KEY_FILE) as f:
        return f.read().strip()


@contextmanager
def db():
    con = sqlite3.connect(DB, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def hay_admin():
    with db() as c:
        return c.execute("SELECT 1 FROM admin").fetchone() is not None


def csrf_token(request):
    t = request.session.get("csrf")
    if not t:
        t = secrets.token_hex(16)
        request.session["csrf"] = t
    return t


def check_csrf(request, token):
    esperado = request.session.get("csrf", "")
    if not token or not esperado or not secrets.compare_digest(token, esperado):
        raise HTTPException(403, "Token CSRF invalido. Recargue la pagina.")


def flash(request, msg, tipo="ok"):
    request.session["flash"] = [tipo, msg]


def render(request, name, **ctx):
    fl = request.session.pop("flash", None)
    html = ENV.get_template(name).render(
        csrf=csrf_token(request), flash=fl,
        admin=request.session.get("admin"), **ctx)
    return HTMLResponse(html)


def ir(url):
    return RedirectResponse(url, status_code=303)


def require_admin(request: Request):
    if not request.session.get("admin"):
        raise HTTPException(status_code=303, headers={"Location": "/login"})


FALLOS = {}


def bloqueado(ip):
    n, t = FALLOS.get(ip, (0, 0.0))
    if time.time() - t >= 60:
        FALLOS.pop(ip, None)
        return False
    return n >= 5


def fallo(ip):
    n, _ = FALLOS.get(ip, (0, 0.0))
    FALLOS[ip] = (n + 1, time.time())


HORA = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
DUMMY = bcrypt.hashpw(b"x", bcrypt.gensalt(rounds=10))


def validar_horario(ini, fin, dias):
    if not HORA.fullmatch(ini) or not HORA.fullmatch(fin):
        raise ValueError("Hora no válida (use HH:MM).")
    ds = sorted({d for d in dias if d in list("1234567")}, key=int)
    if not ds:
        raise ValueError("Seleccione al menos un día.")
    return ",".join(ds)


def normalizar_uid(txt):
    h = txt.strip().upper().replace(":", "").replace("-", "").replace(" ", "")
    if not re.fullmatch(r"[0-9A-F]{8}|[0-9A-F]{14}|[0-9A-F]{20}", h):
        raise ValueError("UID no válido. Use 8, 14 o 20 dígitos hexadecimales.")
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def dias_txt(s):
    return ", ".join(NOMBRE_DIA.get(d.strip(), "?") for d in s.split(","))


# -------------------------------------------------------------- Aplicacion ---
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=load_secret(),
                   same_site="lax", max_age=8 * 3600)


@app.get("/")
def raiz():
    return ir("/usuarios" if hay_admin() else "/setup")


@app.get("/setup")
def setup_form(request: Request):
    if hay_admin():
        return ir("/login")
    return render(request, "setup.html")


@app.post("/setup")
def setup_post(request: Request, csrf: str = Form(""), username: str = Form(""),
               password: str = Form(""), password2: str = Form("")):
    check_csrf(request, csrf)
    if hay_admin():
        return ir("/login")
    username = username.strip()
    error = None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        error = "Usuario inválido (3 a 32 caracteres: letras, números, . _ -)."
    elif len(password) < 8:
        error = "La contraseña debe tener al menos 8 caracteres."
    elif len(password.encode()) > 72:
        error = "La contraseña es demasiado larga (máximo 72 bytes)."
    elif password != password2:
        error = "Las contraseñas no coinciden."
    if error:
        flash(request, error, "err")
        return ir("/setup")
    h = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()
    with db() as c:
        c.execute("INSERT INTO admin (id, username, password_hash) VALUES (1, ?, ?)",
                  (username, h))
    flash(request, "Administrador creado. Inicie sesión.")
    return ir("/login")


@app.get("/login")
def login_form(request: Request):
    if not hay_admin():
        return ir("/setup")
    return render(request, "login.html")


@app.post("/login")
def login_post(request: Request, csrf: str = Form(""),
               username: str = Form(""), password: str = Form("")):
    check_csrf(request, csrf)
    ip = request.client.host if request.client else "?"
    if bloqueado(ip):
        flash(request, "Demasiados intentos. Espere un minuto.", "err")
        return ir("/login")
    with db() as c:
        fila = c.execute("SELECT username, password_hash FROM admin WHERE id = 1").fetchone()
    hash_ = fila["password_hash"].encode() if fila else DUMMY
    pw_ok = bcrypt.checkpw(password.encode()[:72], hash_)
    user_ok = bool(fila) and secrets.compare_digest(username, fila["username"])
    if user_ok and pw_ok:
        FALLOS.pop(ip, None)
        request.session.clear()
        request.session["admin"] = True
        return ir("/usuarios")
    fallo(ip)
    flash(request, "Usuario o contraseña incorrectos.", "err")
    return ir("/login")


@app.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    request.session.clear()
    return ir("/login")


@app.get("/usuarios", dependencies=[Depends(require_admin)])
def usuarios(request: Request):
    with db() as c:
        filas = c.execute("SELECT * FROM usuarios ORDER BY nombre COLLATE NOCASE").fetchall()
    us = [dict(f, dias_txt=dias_txt(f["dias_semana"])) for f in filas]
    return render(request, "usuarios.html", usuarios=us, dias=DIAS)


@app.post("/usuarios/nuevo", dependencies=[Depends(require_admin)])
def usuario_nuevo(request: Request, csrf: str = Form(""), nombre: str = Form(""),
                  uid: str = Form(""), hora_inicio: str = Form("00:00"),
                  hora_fin: str = Form("23:59"), dias: list[str] = Form(default=[])):
    check_csrf(request, csrf)
    try:
        nombre = nombre.strip()
        if not nombre or len(nombre) > 60:
            raise ValueError("El nombre es obligatorio (máximo 60 caracteres).")
        uid_n = normalizar_uid(uid)
        ds = validar_horario(hora_inicio, hora_fin, dias)
        with db() as c:
            c.execute("INSERT INTO usuarios (nombre, uid_rfid, hora_inicio, hora_fin, dias_semana) "
                      "VALUES (?,?,?,?,?)", (nombre, uid_n, hora_inicio, hora_fin, ds))
        flash(request, "Usuario %s registrado." % nombre)
    except sqlite3.IntegrityError:
        flash(request, "Ese UID ya está registrado.", "err")
    except ValueError as e:
        flash(request, str(e), "err")
    return ir("/usuarios")


def obtener_usuario(usuario_id):
    with db() as c:
        u = c.execute("SELECT * FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
    if u is None:
        raise HTTPException(404, "Usuario no encontrado")
    return u


@app.get("/usuarios/{usuario_id}/editar", dependencies=[Depends(require_admin)])
def editar_form(request: Request, usuario_id: int):
    u = obtener_usuario(usuario_id)
    sel = [d.strip() for d in u["dias_semana"].split(",")]
    return render(request, "editar.html", u=u, dias=DIAS, sel=sel)


@app.post("/usuarios/{usuario_id}/editar", dependencies=[Depends(require_admin)])
def editar_post(request: Request, usuario_id: int, csrf: str = Form(""),
                nombre: str = Form(""), activo: str = Form(""),
                hora_inicio: str = Form("00:00"), hora_fin: str = Form("23:59"),
                dias: list[str] = Form(default=[])):
    check_csrf(request, csrf)
    obtener_usuario(usuario_id)
    try:
        nombre = nombre.strip()
        if not nombre or len(nombre) > 60:
            raise ValueError("El nombre es obligatorio (máximo 60 caracteres).")
        ds = validar_horario(hora_inicio, hora_fin, dias)
        with db() as c:
            c.execute("UPDATE usuarios SET nombre=?, activo=?, hora_inicio=?, hora_fin=?, "
                      "dias_semana=? WHERE id=?",
                      (nombre, 1 if activo == "1" else 0, hora_inicio, hora_fin, ds, usuario_id))
        flash(request, "Cambios guardados.")
        return ir("/usuarios")
    except ValueError as e:
        flash(request, str(e), "err")
        return ir("/usuarios/%d/editar" % usuario_id)


@app.post("/usuarios/{usuario_id}/eliminar", dependencies=[Depends(require_admin)])
def eliminar(request: Request, usuario_id: int, csrf: str = Form("")):
    check_csrf(request, csrf)
    with db() as c:
        c.execute("DELETE FROM usuarios WHERE id = ?", (usuario_id,))
    flash(request, "Usuario eliminado. Su historial se conserva.")
    return ir("/usuarios")


FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")


def consultar_registros(desde, hasta, q, limite):
    sql = ("SELECT id, datetime(fecha_hora, 'localtime') AS fecha, uid_rfid, "
           "nombre_snapshot, resultado FROM registros_acceso WHERE 1=1")
    params = []
    if FECHA.fullmatch(desde):
        sql += " AND date(fecha_hora, 'localtime') >= ?"
        params.append(desde)
    if FECHA.fullmatch(hasta):
        sql += " AND date(fecha_hora, 'localtime') <= ?"
        params.append(hasta)
    if q.strip():
        sql += " AND (nombre_snapshot LIKE ? OR uid_rfid LIKE ?)"
        params += ["%" + q.strip() + "%"] * 2
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limite)
    with db() as c:
        return c.execute(sql, params).fetchall()


@app.get("/registros", dependencies=[Depends(require_admin)])
def registros(request: Request, desde: str = "", hasta: str = "", q: str = ""):
    limite = 300
    filas = consultar_registros(desde, hasta, q, limite)
    qs = urlencode({"desde": desde, "hasta": hasta, "q": q})
    return render(request, "registros.html", filas=filas, desde=desde,
                  hasta=hasta, q=q, qs=qs, limite=limite)


def csv_seguro(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


@app.get("/registros.csv", dependencies=[Depends(require_admin)])
def registros_csv(desde: str = "", hasta: str = "", q: str = ""):
    filas = consultar_registros(desde, hasta, q, 50000)
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(["id", "fecha_hora_local", "uid_rfid", "usuario", "resultado"])
    for f in filas:
        w.writerow([f["id"], f["fecha"], f["uid_rfid"],
                    csv_seguro(f["nombre_snapshot"]), f["resultado"]])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=registros_accesopi.csv"})


# ------------------------------------------- Registro por lector (IPC) ---
ENROLL = "/run/accesopi/enroll.json"
T_ENROLL = 30


def enroll_leer():
    try:
        with open(ENROLL) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def enroll_borrar():
    try:
        os.remove(ENROLL)
    except OSError:
        pass


@app.post("/api/enroll/iniciar", dependencies=[Depends(require_admin)])
def enroll_iniciar(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    try:
        tmp = ENROLL + ".web.tmp"
        with open(tmp, "w") as f:
            json.dump({"estado": "esperando", "uid": None, "solicitado": time.time()}, f)
        os.replace(tmp, ENROLL)
    except OSError:
        return JSONResponse({"estado": "error"})
    return JSONResponse({"estado": "esperando"})


@app.get("/api/enroll/estado", dependencies=[Depends(require_admin)])
def enroll_estado():
    d = enroll_leer()
    if d is None:
        return JSONResponse({"estado": "inactivo"})
    if d.get("estado") == "esperando":
        resto = int(T_ENROLL - (time.time() - d.get("solicitado", 0)))
        if resto <= 0:
            enroll_borrar()
            return JSONResponse({"estado": "expirado"})
        return JSONResponse({"estado": "esperando", "restante": resto})
    if d.get("estado") == "leido":
        enroll_borrar()
        uid = d.get("uid", "")
        with db() as c:
            fila = c.execute("SELECT nombre FROM usuarios WHERE uid_rfid = ?", (uid,)).fetchone()
        return JSONResponse({"estado": "leido", "uid": uid, "existe": fila is not None,
                             "nombre": fila["nombre"] if fila else ""})
    return JSONResponse({"estado": "inactivo"})


# ============ Asistente de configuracion inicial (modo AP) ============
CONFIG = "/var/lib/accesopi/config.json"
RUN = "/run/accesopi"


def hay_admin():
    """Desde esta version significa: el equipo ya fue configurado."""
    return os.path.exists(CONFIG)


def leer_json(ruta, defecto):
    try:
        with open(ruta) as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


app.router.routes[:] = [r for r in app.router.routes
                        if getattr(r, "path", None) != "/setup"]

SETUP_NUEVO = """{% extends "base.html" %}{% block body %}
<h2>Configuraci&oacute;n inicial</h2>
{% if estado_error %}<div class="msg err">{{ estado_error }}</div>{% endif %}
<form method="post" action="/setup" class="card">
<input type="hidden" name="csrf" value="{{ csrf }}">
<h3>1. Administrador</h3>
<label>Usuario<input name="username" required minlength="3" maxlength="32" autocomplete="off"></label>
<label>Contrase&ntilde;a (m&iacute;nimo 8 caracteres)<input type="password" name="password" required minlength="8" maxlength="72"></label>
<label>Repetir contrase&ntilde;a<input type="password" name="password2" required minlength="8" maxlength="72"></label>
<h3>2. Red Wi-Fi del lugar (2,4 GHz)</h3>
<label>Nombre de la red<input name="ssid" list="redes" required maxlength="32" autocomplete="off"></label>
<datalist id="redes">{% for r in redes %}<option value="{{ r.ssid }}">{{ r.signal }}%</option>{% endfor %}</datalist>
<label>Contrase&ntilde;a de la red<input type="password" name="wifipass" maxlength="63"></label>
<label><input type="checkbox" name="oculto" value="1"> Es una red oculta</label>
<button>Guardar y conectar</button></form>{% endblock %}"""

CONECTANDO = """{% extends "base.html" %}{% block body %}
<h2>Conectando...</h2>
<div class="card"><p>Se est&aacute; conectando a <strong>{{ ssid }}</strong>.</p>
<p>La red <strong>AccesoPi-Setup</strong> se desconectar&aacute; en unos segundos. Es normal.</p>
<p>Si todo sale bien, la pantalla OLED mostrar&aacute; la direcci&oacute;n IP del equipo.
Reconecte su tel&eacute;fono a su Wi-Fi normal y abra <strong>http://esa-IP</strong> en el navegador.</p>
<p>Si la contrase&ntilde;a era incorrecta, vuelva a conectarse a <strong>AccesoPi-Setup</strong> y ver&aacute; el error.</p></div>
{% endblock %}"""

ENV.loader.mapping["setup.html"] = SETUP_NUEVO
ENV.loader.mapping["conectando.html"] = CONECTANDO


@app.get("/setup")
def setup_form(request: Request):
    if hay_admin():
        return ir("/login")
    est = leer_json(RUN + "/estado.json", {})
    redes = leer_json(RUN + "/redes.json", [])
    return render(request, "setup.html", redes=redes, estado_error=est.get("error"))


@app.post("/setup")
def setup_post(request: Request, csrf: str = Form(""), username: str = Form(""),
               password: str = Form(""), password2: str = Form(""),
               ssid: str = Form(""), wifipass: str = Form(""), oculto: str = Form("")):
    check_csrf(request, csrf)
    if hay_admin():
        return ir("/login")
    username = username.strip()
    ssid = ssid.strip()
    error = None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        error = "Usuario inválido (3 a 32 caracteres: letras, números, . _ -)."
    elif len(password) < 8:
        error = "La contraseña debe tener al menos 8 caracteres."
    elif len(password.encode()) > 72:
        error = "La contraseña es demasiado larga (máximo 72 bytes)."
    elif password != password2:
        error = "Las contraseñas no coinciden."
    elif not ssid or len(ssid.encode()) > 32:
        error = "Indique el nombre de la red Wi-Fi (máximo 32 bytes)."
    elif wifipass and not (8 <= len(wifipass) <= 63):
        error = "La contraseña de la red debe tener entre 8 y 63 caracteres."
    if error:
        flash(request, error, "err")
        return ir("/setup")
    h = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=10)).decode()
    with db() as c:
        c.execute("INSERT OR REPLACE INTO admin (id, username, password_hash) VALUES (1, ?, ?)",
                  (username, h))
    try:
        tmp = RUN + "/wifi_pending.json.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"ssid": ssid, "password": wifipass, "oculto": oculto == "1"}, f)
        os.replace(tmp, RUN + "/wifi_pending.json")
        subprocess.run(["sudo", "-n", "systemctl", "start", "--no-block",
                        "accesopi-apply.service"], check=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        flash(request, "No se pudo iniciar la conexión. Intente de nuevo.", "err")
        return ir("/setup")
    return render(request, "conectando.html", ssid=ssid)


@app.exception_handler(404)
async def no_encontrado(request: Request, exc):
    if not hay_admin():          # portal cautivo: todo va al asistente
        return RedirectResponse("http://10.42.0.1/setup", status_code=302)
    return HTMLResponse("<h2>No encontrado</h2>", status_code=404)
