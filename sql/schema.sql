PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    creado_en DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    uid_rfid TEXT NOT NULL UNIQUE,
    activo INTEGER NOT NULL DEFAULT 1,
    hora_inicio TEXT NOT NULL DEFAULT '00:00',
    hora_fin TEXT NOT NULL DEFAULT '23:59',
    dias_semana TEXT NOT NULL DEFAULT '1,2,3,4,5,6,7',
    creado_en DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS registros_acceso (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_hora DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    uid_rfid TEXT NOT NULL,
    usuario_id INTEGER NULL,
    nombre_snapshot TEXT NOT NULL,
    resultado TEXT NOT NULL CHECK (resultado IN (
        'CONCEDIDO', 'DENEGADO_NO_REGISTRADO', 'DENEGADO_HORARIO', 'DENEGADO_INACTIVO'
    )),
    FOREIGN KEY (usuario_id) REFERENCES usuarios (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_registros_fecha ON registros_acceso (fecha_hora);
