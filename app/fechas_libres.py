"""
Interpretación de fechas escritas como TEXTO LIBRE — Sistema OCDI
==================================================================
En la Base Expedientes los abogados registran "FECHA DE LOS HECHOS" y
"FECHA POSIBLE PRESCRIPCIÓN" como texto libre, porque muchas veces no hay una
fecha exacta: "AÑO 2023", "2022-2023", "marzo de 2029", "18 DE AGOSTO DEL 2031",
"6, 11, 13 y 18 de marzo de 2026", "VIGENCIA 2025"...

Esos campos se GUARDAN tal cual (no se les impone formato de fecha). Este
módulo solo los LEE para poder calcular el semáforo de prescripción:

    interpretar_fecha_libre(texto, preferir="primera"|"ultima")
        -> (date | None, exacta: bool)

- exacta=True  → el texto trae día, mes y año.
- exacta=False → solo trae mes/año o solo año; se toma el INICIO de ese
  periodo (1° del mes o 1° de enero). Es deliberadamente conservador: el
  semáforo avisa antes y se marca "≈ aprox." en pantalla.
- Si el texto menciona varias fechas/años (rangos, conductas continuadas),
  `preferir` decide cuál usar: la primera (más antigua) o la última (más
  reciente).
"""
from __future__ import annotations

import re
import unicodedata
from calendar import monthrange
from datetime import date, datetime

MESES = {
    "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6,
    "JULIO": 7, "AGOSTO": 8, "SEPTIEMBRE": 9, "SETIEMBRE": 9, "OCTUBRE": 10,
    "NOVIEMBRE": 11, "DICIEMBRE": 12,
    # abreviaturas usuales ("oct-nov-dic-2024", "27-jun-30")
    "ENE": 1, "FEB": 2, "MAR": 3, "ABR": 4, "MAY": 5, "JUN": 6, "JUL": 7,
    "AGO": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DIC": 12,
    # errores de digitación vistos en la base real
    "DICIMEBRE": 12, "BRIL": 4,
}
_MES_RE = "|".join(sorted(MESES, key=len, reverse=True))

_ANIO_MIN, _ANIO_MAX = 1990, 2100


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _fecha_valida(y: int, m: int, d: int) -> date | None:
    if not (_ANIO_MIN <= y <= _ANIO_MAX and 1 <= m <= 12):
        return None
    if not 1 <= d <= monthrange(y, m)[1]:
        return None
    return date(y, m, d)


def interpretar_fecha_libre(texto, preferir: str = "primera") -> tuple[date | None, bool]:
    """Ver docstring del módulo. Nunca lanza excepción: si no entiende, (None, False)."""
    if texto is None:
        return None, False
    if isinstance(texto, datetime):
        return texto.date(), True
    if isinstance(texto, date):
        return texto, True
    s = _sin_tildes(str(texto)).upper().strip()
    if not s or s in ("N/A", "NA", "-", "—"):
        return None, False

    exactas: list[tuple[int, date]] = []    # (posición en el texto, fecha)
    aproximadas: list[tuple[int, date]] = []
    ocupado = [False] * len(s)

    def _marcar(m):
        for i in range(m.start(), m.end()):
            ocupado[i] = True

    def _libre(m):
        return not any(ocupado[m.start():m.end()])

    # 1) AAAA-MM-DD (ISO)
    for m in re.finditer(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", s):
        f = _fecha_valida(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if f:
            exactas.append((m.start(), f)); _marcar(m)

    # 2) DD/MM/AAAA, DD-MM-AAAA, DD.MM.AAAA
    for m in re.finditer(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})(?!\d)", s):
        if not _libre(m):
            continue
        f = _fecha_valida(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if f:
            exactas.append((m.start(), f)); _marcar(m)

    # 3) "18 DE AGOSTO DEL 2031", "18 NOVIEMBRE DE 2025", "6, 11 Y 18 DE MARZO DE 2026"
    patron_dia_mes = re.compile(
        r"(?<!\d)(\d{1,2})(?:\s*(?:,|Y|-)\s*\d{1,2})*\s*(?:DE\s+)?(" + _MES_RE + r")\b\.?\s*(?:DE|DEL|-|/)?\s*(\d{4})(?!\d)"
    )
    for m in patron_dia_mes.finditer(s):
        if not _libre(m):
            continue
        y, mes = int(m.group(3)), MESES[m.group(2)]
        # todos los días mencionados: "6, 11, 13 y 18 de marzo" → 6 y 18
        dias = [int(x) for x in re.findall(r"\d{1,2}", s[m.start():m.start(2)])]
        fechas = [f for f in (_fecha_valida(y, mes, d) for d in dias) if f]
        if fechas:
            for f in fechas:
                exactas.append((m.start(), f))
            _marcar(m)

    # 4) "ENERO 28 DE 2023"
    for m in re.finditer(r"\b(" + _MES_RE + r")\s+(\d{1,2})\s*(?:DE|DEL|,)?\s*(\d{4})(?!\d)", s):
        if not _libre(m):
            continue
        f = _fecha_valida(int(m.group(3)), MESES[m.group(1)], int(m.group(2)))
        if f:
            exactas.append((m.start(), f)); _marcar(m)

    # 5) mes + año: "MARZO DE 2029", "MAYO Y JUNIO 2024", "OCT-NOV-DIC-2024", "JULIO-SEPTIEMBRE 2025"
    patron_mes_anio = re.compile(
        r"\b((?:(?:" + _MES_RE + r")\b\s*(?:,|Y|-|/|A|AL)?\s*)+)(?:DE|DEL|-|/)?\s*(\d{4})(?!\d)"
    )
    for m in patron_mes_anio.finditer(s):
        if not _libre(m):
            continue
        y = int(m.group(2))
        meses = [MESES[x] for x in re.findall(r"\b(" + _MES_RE + r")\b", m.group(1))]
        for mes in meses:
            f = _fecha_valida(y, mes, 1)
            if f:
                aproximadas.append((m.start(), f))
        _marcar(m)

    # 6) Años sueltos: "AÑO 2023", "2022-2023", "2026 - 2027", "2031"
    for m in re.finditer(r"(?<!\d)(\d{4})(?!\d)", s):
        if not _libre(m):
            continue
        f = _fecha_valida(int(m.group(1)), 1, 1)
        if f:
            aproximadas.append((m.start(), f)); _marcar(m)

    candidatas = exactas or aproximadas
    if not candidatas:
        return None, False
    fechas = sorted(f for _, f in candidatas)
    elegida = fechas[-1] if preferir == "ultima" else fechas[0]
    return elegida, bool(exactas)


def formatear_fecha_excel(valor) -> str | None:
    """Convierte lo que venga de una celda de Excel en el TEXTO que se guarda en
    un campo de fecha libre: fechas reales → 'DD/MM/AAAA', números → '2031',
    texto → tal cual (sin espacios sobrantes)."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    s = re.sub(r"\s+", " ", str(valor)).strip()
    return s or None
