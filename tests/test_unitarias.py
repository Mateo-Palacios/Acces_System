"""Pruebas unitarias de la logica pura de AccesoPi (sin hardware ni red).

Extrae las funciones del codigo fuente con `ast` para no importar los modulos
que abren SPI/I2C/GPIO. Ejecutar:  python3 tests/test_unitarias.py -v
"""
import ast
import datetime
import os
import re
import sqlite3
import tempfile
import unittest

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def cargar(ruta, nombres, extra=None):
    """Compila solo las funciones/constantes pedidas de un archivo fuente."""
    with open(os.path.join(RAIZ, ruta), encoding="utf-8") as f:
        arbol = ast.parse(f.read())
    nodos = []
    for n in arbol.body:
        if isinstance(n, ast.FunctionDef) and n.name in nombres:
            nodos.append(n)
        elif isinstance(n, ast.Assign) and any(
                getattr(t, "id", None) in nombres for t in n.targets):
            nodos.append(n)
    ns = {"re": re, "datetime": datetime, "sqlite3": sqlite3}
    ns.update(extra or {})
    exec(compile(ast.Module(nodos, []), ruta, "exec"), ns)
    return ns


HW = cargar("bin/accesopi_hw.py", {"en_horario", "verificar"})
APP = cargar("web/app.py", {"validar_horario", "normalizar_uid", "csv_seguro",
                            "dias_txt", "HORA", "DIAS", "NOMBRE_DIA"})
NET = cargar("bin/accesopi_net.py", {"partir"})


class TestHorario(unittest.TestCase):
    def test_diurno_dentro(self):
        self.assertTrue(HW["en_horario"]("08:00", "18:00", "12:00"))

    def test_diurno_fuera(self):
        self.assertFalse(HW["en_horario"]("08:00", "18:00", "19:00"))

    def test_limites_inclusivos(self):
        self.assertTrue(HW["en_horario"]("08:00", "18:00", "08:00"))
        self.assertTrue(HW["en_horario"]("08:00", "18:00", "18:00"))

    def test_nocturno_antes_medianoche(self):
        self.assertTrue(HW["en_horario"]("22:00", "06:00", "23:30"))

    def test_nocturno_despues_medianoche(self):
        self.assertTrue(HW["en_horario"]("22:00", "06:00", "03:00"))

    def test_nocturno_fuera(self):
        self.assertFalse(HW["en_horario"]("22:00", "06:00", "12:00"))


class TestVerificar(unittest.TestCase):
    """verificar() contra una base SQLite temporal con el esquema real."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        con = sqlite3.connect(self.tmp.name)
        with open(os.path.join(RAIZ, "sql/schema.sql"), encoding="utf-8") as f:
            con.executescript(f.read())
        con.executemany(
            "INSERT INTO usuarios (nombre, uid_rfid, activo, hora_inicio, hora_fin, dias_semana) "
            "VALUES (?,?,?,?,?,?)",
            [("Ana", "AA:AA:AA:AA", 1, "08:00", "18:00", "1,2,3,4,5"),
             ("Inactivo", "BB:BB:BB:BB", 0, "00:00", "23:59", "1,2,3,4,5,6,7"),
             ("Noche", "CC:CC:CC:CC", 1, "22:00", "06:00", "1,2,3,4,5,6,7")])
        con.commit()
        con.close()

    def tearDown(self):
        os.unlink(self.tmp.name)

    def ver(self, uid, cuando):
        class FakeDT(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cuando
        fake = type("m", (), {"datetime": FakeDT})
        orig = HW["datetime"]
        HW["DB"] = self.tmp.name
        HW["datetime"] = fake          # las funciones usan HW como globals
        try:
            return HW["verificar"](uid)
        finally:
            HW["datetime"] = orig

    # 2024-01-01 fue lunes; 2024-01-06 fue sabado
    def test_concedido(self):
        r = self.ver("AA:AA:AA:AA", datetime.datetime(2024, 1, 1, 10, 0))
        self.assertEqual(r[2], "CONCEDIDO")

    def test_no_registrado(self):
        r = self.ver("DE:AD:BE:EF", datetime.datetime(2024, 1, 1, 10, 0))
        self.assertEqual(r[2], "DENEGADO_NO_REGISTRADO")

    def test_inactivo(self):
        r = self.ver("BB:BB:BB:BB", datetime.datetime(2024, 1, 1, 10, 0))
        self.assertEqual(r[2], "DENEGADO_INACTIVO")

    def test_fuera_de_hora(self):
        r = self.ver("AA:AA:AA:AA", datetime.datetime(2024, 1, 1, 20, 0))
        self.assertEqual(r[2], "DENEGADO_HORARIO")

    def test_dia_no_permitido(self):
        r = self.ver("AA:AA:AA:AA", datetime.datetime(2024, 1, 6, 10, 0))
        self.assertEqual(r[2], "DENEGADO_HORARIO")

    def test_turno_nocturno_concedido(self):
        r = self.ver("CC:CC:CC:CC", datetime.datetime(2024, 1, 1, 2, 0))
        self.assertEqual(r[2], "CONCEDIDO")

    def test_turno_nocturno_fuera(self):
        r = self.ver("CC:CC:CC:CC", datetime.datetime(2024, 1, 1, 12, 0))
        self.assertEqual(r[2], "DENEGADO_HORARIO")


class TestValidacionWeb(unittest.TestCase):
    def test_uid_normaliza(self):
        self.assertEqual(APP["normalizar_uid"]("f7-cd 18:06"), "F7:CD:18:06")
        self.assertEqual(APP["normalizar_uid"]("F7CD1806"), "F7:CD:18:06")

    def test_uid_invalido(self):
        for malo in ("", "ZZ", "F7CD18", "F7CD18060"):
            with self.assertRaises(ValueError):
                APP["normalizar_uid"](malo)

    def test_horario_valido(self):
        self.assertEqual(APP["validar_horario"]("08:00", "18:00", ["3", "1"]), "1,3")

    def test_horario_hora_invalida(self):
        with self.assertRaises(ValueError):
            APP["validar_horario"]("25:00", "18:00", ["1"])

    def test_horario_sin_dias(self):
        with self.assertRaises(ValueError):
            APP["validar_horario"]("08:00", "18:00", [])

    def test_dias_invalidos_ignorados(self):
        with self.assertRaises(ValueError):
            APP["validar_horario"]("08:00", "18:00", ["9", "x"])

    def test_csv_neutraliza_formulas(self):
        for peligroso in ("=1+1", "+cmd", "-2", "@SUM(A1)"):
            self.assertTrue(APP["csv_seguro"](peligroso).startswith("'"))
        self.assertEqual(APP["csv_seguro"]("Ana"), "Ana")

    def test_dias_txt(self):
        self.assertEqual(APP["dias_txt"]("1,7"), "Lun, Dom")


class TestNmcliParser(unittest.TestCase):
    def test_partir_simple(self):
        self.assertEqual(NET["partir"]("MiRed:80"), ["MiRed", "80"])

    def test_partir_dos_puntos_escapados(self):
        self.assertEqual(NET["partir"]("Red\\:5G:72"), ["Red:5G", "72"])


if __name__ == "__main__":
    unittest.main()
