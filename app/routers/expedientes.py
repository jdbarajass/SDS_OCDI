from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, JSONResponse
from pathlib import Path
from app.template_utils import make_templates
from datetime import date, datetime as _dt
from calendar import monthrange
import json
import io
import re
import sqlite3
import unicodedata

from app.database import get_db, calcular_alerta, row_to_dict
from app.auth_utils import puede_escribir as _pw, puede_importar as _pi, registrar_log, historial_registro, ROLES_SUPERUSUARIO
from app.dias_habiles import festivos_iso_rango
from app.fechas_libres import interpretar_fecha_libre, formatear_fecha_excel

_MOD = "expedientes"
_ROOT = Path(__file__).parent.parent.parent

router = APIRouter()
templates = make_templates(str(Path(__file__).parent.parent / "templates"))

# ── Datos estáticos ────────────────────────────────────────────────────────────
# v5.7 (2026-11-26): listas alineadas con el Excel oficial "BASE EXPEDIENTES 2026"
# que la oficina terminó de actualizar a mano (308 expedientes 2023-2026).

MESES = ["ENERO","FEBRERO","MARZO","ABRIL","MAYO","JUNIO",
         "JULIO","AGOSTO","SEPTIEMBRE","OCTUBRE","NOVIEMBRE","DICIEMBRE"]

# "Canal de ingreso del proceso" en el Excel oficial.
MEDIOS_INGRESO = ["OFICIO", "SDQS", "CORREO ELECTRONICO", "OFICIO SDQS", "VERBAL", "RADICADO", "OTRO"]

ABOGADOS = [
    "MABEL GICELLA HURTADO SANCHEZ",
    "RODOLFO CARRILLO QUINTERO",
    "DAVID FELIPE MORALES NOGUERA",
    "CARLOS ALFONSO PARRA MALAVER",
    "CESAR IVAN RODRIGUEZ DAMIAN",
    "MARA LUCIA UCROS MERLANO",
    "JANIK HERNANDO DE LA HOZ RIOS",
    "LUZ ALBA FARFAN CASALLAS",
    "CARMEN ROSA AVILA ROBLES",
]

# Nombres cortos o mal digitados del Excel → nombre oficial (igual que en
# Usuarios y Permisos). Los espacios dobles se colapsan aparte.
ABOGADO_ALIAS = {
    "JANIK DE LA HOZ": "JANIK HERNANDO DE LA HOZ RIOS",
    "JANIK HERNANDO DE LA HOZ": "JANIK HERNANDO DE LA HOZ RIOS",
    "MARA LUCIA UCROS": "MARA LUCIA UCROS MERLANO",
    "CARLOS PARRA": "CARLOS ALFONSO PARRA MALAVER",
    "CESAR RODRIGUEZ": "CESAR IVAN RODRIGUEZ DAMIAN",
    "DAVID MORALES": "DAVID FELIPE MORALES NOGUERA",
    "MABEL HURTADO": "MABEL GICELLA HURTADO SANCHEZ",
    "RODOLFO CARRILLO": "RODOLFO CARRILLO QUINTERO",
    "LUZ ALBA FARFAN": "LUZ ALBA FARFAN CASALLAS",
    "CARMEN AVILA": "CARMEN ROSA AVILA ROBLES",
    # El Excel la escribe "MANJARREZ"; en Usuarios y en todos los demás módulos
    # (incluido Compensatorios) está como "MANJAREZ  MORON" — con doble espacio.
    # Decisión del usuario (2026-11-26): dejarlo igual a la plataforma.
    "NELCY MARINA MANJARREZ MORON": "NELCY MARINA MANJAREZ  MORON",
    "NELCY MARINA MANJAREZ MORON": "NELCY MARINA MANJAREZ  MORON",
}

TIPOS_EXPEDIENTE = ["FISICO", "ELECTRONICO"]

# Ley 1952 de 2019: la forma de la conducta define desde cuándo corre la prescripción.
TIPOS_CONDUCTA = [
    "CONDUCTA INSTANTÁNEA",
    "CONDUCTA PERMANENTE O CONTINUADA",
    "CONDUCTA OMISIVA",
    "N/A",
]

# Sugerencias (datalist) para "Cargo del disciplinado" — es texto libre porque
# en la base real hay cargos compuestos y descripciones largas.
PERFILES_INVESTIGADO = [
    "ALMACENISTA GENERAL", "ASESOR", "AUXILIAR ADMINISTRATIVO", "AUXILIAR ÁREA SALUD",
    "AUXILIAR DE SERVICIOS GENERALES", "CONDUCTOR", "DIRECTIVO", "DIRECTOR", "DIRECTOR OPERATIVO",
    "JEFE DE OFICINA", "MÉDICO GENERAL", "PROFESIONAL ESPECIALIZADO",
    "PROFESIONAL ESPECIALIZADO ÁREA SALUD", "PROFESIONAL UNIVERSITARIO",
    "PROFESIONAL UNIVERSITARIO ÁREA SALUD", "SECRETARIO", "SECRETARIO EJECUTIVO",
    "SUBDIRECTOR", "SUBDIRECTOR OPERATIVO", "SUBSECRETARIO DE DESPACHO",
    "TÉCNICO ÁREA SALUD", "TÉCNICO OPERATIVO", "TESORERO GENERAL",
]

TIEMPOS_PRORROGA = ["1", "2", "3", "4", "5", "6"]
MESES_PRORROGA_DEFECTO = 6   # si no se indica el tiempo, igual que el Excel (+180 días ≈ 6 meses)

OPCIONES_PRORROGA = ["SI", "NO", "N/A"]

# Mismos valores (sin tildes) que trae el Excel oficial y que ya había en la BD.
ETAPAS = ["INDAGACION PREVIA", "INVESTIGACION DISCIPLINARIA", "AUTO DE CARGOS"]

ESTADOS = [
    "ABIERTO", "AUTO DE ARCHIVO", "ACUMULADO", "INCORPORADO",
    "TRASLADADO - PERSONERIA", "TRASLADADO - PROCURADURIA",
    "TRASLADADO - ALCALDIA",
    "TRASLADADO - SUBRED CENTRO ORIENTE E.S.E",
    "TRASLADADO - SUBRED NORTE E.S.E",
    "TRASLADADO - SUBRED SUR E.S.E",
    "TRASLADADO - SUBRED SUR OCCIDENTE E.S.E",
    "PLIEGO DE CARGOS",
]

# Estados que cierran el expediente para la OCDI: a partir de aquí los plazos
# dejan de "correr". Fuente única de verdad — usada por _enriquecer() para que
# TODAS las vistas (lista, dashboard, portal, exportar) coincidan.
# Además de estos, cualquier estado "TRASLADADO - ..." también cierra (el
# expediente salió de la competencia de la oficina).
ESTADOS_CERRADOS = {"AUTO DE ARCHIVO", "ACUMULADO", "INCORPORADO"}

ENTIDADES_SUGERIDAS = [
    "INFORME SERVIDOR PUBLICO", "PERSONERIA DE BOGOTA", "PERSONA PARTICULAR",
    "PROCURADURIA GENERAL DE LA NACION", "PROCURADURIA PRIMERA DISTRITAL",
    "CONTRALORIA GENERAL DE LA NACION", "VEEDURIA DISTRITAL DELEGADA",
    "DEFENSORIA DEL PUEBLO", "SUBRED SUR", "ASSESALUD", "SDQS", "ANONIMO",
]

VALORES_SUGERIDOS = [
    "HONESTIDAD", "RESPETO", "COMPROMISO", "DILIGENCIA",
    "JUSTICIA", "TRANSPARENCIA", "ALTRUISMO", "TODOS",
]

# ── Campos editables desde el formulario ───────────────────────────────────────
# Un solo listado para crear y editar (antes había dos copias que podían
# desincronizarse). Los campos legados que ya no tienen casilla en el formulario
# (fecha_apertura_expediente, fecha_hechos, fecha/n° auto última actuación de
# indagación e investigación) NO están aquí: editar un expediente no los borra.
CAMPOS_FORM = [
    "n_expediente", "anio", "item", "mes", "tipo_expediente", "medio_ingreso",
    "n_radicado", "fecha_radicado", "fecha_reparto", "abogado_asignado", "impedimento",
    "entidad_origen", "quejoso", "asunto", "tipo_conducta",
    "fecha_hechos_obs", "fecha_posible_prescripcion",
    "etapa_actual",
    "fecha_auto_apertura_ind", "numero_auto_apertura_ind",
    "fecha_apertura_investigacion", "numero_auto_apertura_inv",
    "nombre_investigado", "cedula", "perfil_investigado", "area_origen_investigado",
    "tipologia", "descripcion_tipologia",
    "relacionado_siniestro", "responsable_siniestro",
    "relacionado_maltrato", "responsable_maltrato",
    "relacionado_corrupcion", "valores_institucionales",
    "prorroga", "numero_auto_prorroga", "fecha_prorroga", "tiempo_prorroga",
    "ultima_actuacion", "fecha_ultimo_impulso",
    "numero_auto_traslado", "fecha_auto_traslado",
    "descripcion_cargos", "numero_auto_pliego_cargos", "fecha_auto_pliego_cargos",
    "numero_auto_acumulacion", "fecha_auto_acumulacion", "expediente_acumula",
    "numero_auto_archivo", "fecha_auto_archivo",
    "estado_proceso", "observaciones",
]

# ── Formato oficial del Excel (exportar / importar) ────────────────────────────
# (bloque, encabezado, campo, tipo) en el MISMO orden de columnas del Excel
# "BASE EXPEDIENTES 2026" que maneja la oficina; al final, las columnas propias
# del sistema. tipo: texto | entero | fecha | fecha_libre | calc
#   - fecha:       se exporta como fecha real de Excel (dd/mm/aaaa).
#   - fecha_libre: el Excel la trae como texto libre ("AÑO 2023", "2026-2027"):
#                  se guarda y exporta como texto, sin forzar formato de fecha.
#   - calc:        la calcula el sistema (vencimientos/semaforos); el importador
#                  la ignora.
COLUMNAS_EXCEL = [
    ("identificacion", "N. Expediente", "n_expediente", "texto"),
    ("identificacion", "AÑO", "anio", "entero"),
    ("identificacion", "ITEM", "item", "texto"),
    ("identificacion", "MES", "mes", "texto"),
    ("identificacion", "TIPO DE EXPEDIENTE", "tipo_expediente", "texto"),
    ("identificacion", "CANAL DE INGRESO DE PROCESO", "medio_ingreso", "texto"),
    ("identificacion", "N. RADICADO COMUNICACIÓN INICIAL", "n_radicado", "texto"),
    ("identificacion", "FECHA RADICADO COMUNICACIÓN", "fecha_radicado", "fecha"),
    ("identificacion", "FECHA DE REPARTO", "fecha_reparto", "fecha"),
    ("asunto", "CONDUCTA INSTANTANEA/CONDUCTA PERMANENTE O CONTINUADA/ CONDUCTA OMISIVA", "tipo_conducta", "texto"),
    ("identificacion", "NOMBRE ABOGADO RESPONSABLE", "abogado_asignado", "texto"),
    ("partes", "ENTIDAD REMITENTE", "entidad_origen", "texto"),
    ("partes", "QUEJOSO Y /O INFORMANTE", "quejoso", "texto"),
    ("asunto", "Descripción clara y detallada de los hechos", "asunto", "texto"),
    ("identificacion", "IMPEDIMENTO", "impedimento", "texto"),
    ("identificacion", "ETAPA PROCESAL ACTUAL", "etapa_actual", "texto"),
    ("indagacion", "FECHA DE APERTURA INDAGACION PREVIA", "fecha_auto_apertura_ind", "fecha"),
    ("indagacion", "NUMERO DE  AUTO DE APERTURA INDAGACION PREVIA", "numero_auto_apertura_ind", "texto"),
    ("indagacion", "FECHA DE VENCIMIENTO INDAGACION PREVIA", "fecha_vencimiento_ind", "calc"),
    ("investigacion", "FECHA APERTURA INVESTIGACION  DISCIPLINARIA", "fecha_apertura_investigacion", "fecha"),
    ("investigacion", "NUMERO DE  AUTO DE APERTURA INVESTIGACION DISCIPLINARIA", "numero_auto_apertura_inv", "texto"),
    ("investigacion", "FECHA DE VENCIMIENTO INVESTIGACION  DISCIPLINARIA", "fecha_vencimiento_inv", "calc"),
    ("partes", "NOMBRES COMPLETOS DE LOS DISCIPLINADOS", "nombre_investigado", "texto"),
    ("partes", "NUMERO DE IDENTIFICACION DEL DISCIPLINADO", "cedula", "texto"),
    ("partes", "CARGO DEL DISCIPLINADO", "perfil_investigado", "texto"),
    ("asunto", "TIPOLOGIA DISCIPLINARIA", "tipologia", "texto"),
    ("asunto", "DESCRIPCION TIPOLOGIAS ESPECIFICAS DEL CASO", "descripcion_tipologia", "texto"),
    ("asunto", "RELACIONADO CON SINIESTRO O PERDIDA", "relacionado_siniestro", "texto"),
    ("asunto", "PRESUNTO RESPONSABLE SINIESTRO", "responsable_siniestro", "texto"),
    ("asunto", "RELACIONADO CON MALTRATO", "relacionado_maltrato", "texto"),
    ("asunto", "PRESUNTO RESPONSABLE DEL MALTRATO", "responsable_maltrato", "texto"),
    ("asunto", "RELACIONADO CON  HECHO DE CORRUPCION", "relacionado_corrupcion", "texto"),
    ("asunto", "VALORES INSTITUCIONALES AFECTADO", "valores_institucionales", "texto"),
    ("asunto", "FECHA DE LOS HECHOS", "fecha_hechos_obs", "fecha_libre"),
    ("asunto", "FECHA POSIBLE PRESCRIPCION", "fecha_posible_prescripcion", "fecha_libre"),
    ("investigacion", "PRORROGA SI/NO", "prorroga", "texto"),
    ("investigacion", "NUMERO DE AUTO DE PRORROGA", "numero_auto_prorroga", "texto"),
    ("investigacion", "FECHA DE PRORROGA (DD/MM/AA)", "fecha_prorroga", "fecha"),
    ("investigacion", "VENCIMIENTO DE FECHA DE PRORROGA", "fecha_vencimiento_prorroga", "calc"),
    ("cierre", "ULTIMA ACTUACION PROCESAL", "ultima_actuacion", "texto"),
    ("cierre", "FECHA DE ULTIMO IMPULSO PROCESAL", "fecha_ultimo_impulso", "fecha"),
    ("cierre", "NUMERO AUTO DE TRASLADO", "numero_auto_traslado", "texto"),
    ("cierre", "FECHA AUTO TRASLADO", "fecha_auto_traslado", "fecha"),
    ("cierre", "DESCRIPCIÓN CLARA Y DETALLADA DE LOS CARGOS FORMULADOS", "descripcion_cargos", "texto"),
    ("cierre", "NUMERO AUTO DE PLIEGO DE CARGOS", "numero_auto_pliego_cargos", "texto"),
    ("cierre", "FECHA AUTO DE PLIEGO DE CARGOS", "fecha_auto_pliego_cargos", "fecha"),
    ("cierre", "NUMERO AUTO DE ACUMULACION", "numero_auto_acumulacion", "texto"),
    ("cierre", "FECHA DE  AUTO DE ACUMULACION", "fecha_auto_acumulacion", "fecha"),
    ("cierre", "NUMERO DEL EXPEDIENTE AL CUAL SE ACUMULA", "expediente_acumula", "texto"),
    ("cierre", "NUMERO AUTO DE ARCHIVO", "numero_auto_archivo", "texto"),
    ("cierre", "FECHA AUTO ARCHIVO", "fecha_auto_archivo", "fecha"),
    ("identificacion", "ESTADO FINAL DEL PROCESO", "estado_proceso", "texto"),
    # ── Columnas propias del sistema (no existían en el Excel oficial) ──
    ("partes", "ÁREA ORIGEN DEL DISCIPLINADO", "area_origen_investigado", "texto"),
    ("investigacion", "TIEMPO PRÓRROGA (MESES)", "tiempo_prorroga", "texto"),
    ("cierre", "OBSERVACIONES", "observaciones", "texto"),
    ("semaforos", "SEMÁFORO INDAGACIÓN PREVIA", "_sem_ind", "calc"),
    ("semaforos", "SEMÁFORO INVESTIGACIÓN", "_sem_inv", "calc"),
    ("semaforos", "SEMÁFORO PRÓRROGA", "_sem_prorroga", "calc"),
    ("semaforos", "FECHA PRESCRIPCIÓN (calc.)", "fecha_prescripcion", "calc"),
    ("semaforos", "SEMÁFORO PRESCRIPCIÓN", "_sem_prescripcion", "calc"),
]
BLOQUES_EXPORT = ["identificacion", "partes", "asunto", "indagacion", "investigacion", "cierre", "semaforos"]

# Campos de fecha "estricta" (incluye los legados) y de fecha en texto libre.
CAMPOS_FECHA = {c for _, _, c, t in COLUMNAS_EXCEL if t == "fecha"} | {
    "fecha_apertura_expediente", "fecha_ultima_act_indagacion", "fecha_ultima_act_investigacion",
}
CAMPOS_FECHA_LIBRE = {"fecha_hechos_obs", "fecha_posible_prescripcion", "fecha_hechos"}

# Columnas nuevas v5.7 — las usa también backup.py (Backup General y ZIP),
# que las agrega AL FINAL de su hoja para que los backups viejos sigan cargando.
CAMPOS_V57 = [
    ("ITEM", "item"),
    ("FECHA DE REPARTO", "fecha_reparto"),
    ("TIPO DE CONDUCTA", "tipo_conducta"),
    ("DESCRIPCIÓN TIPOLOGÍAS", "descripcion_tipologia"),
    ("RESPONSABLE MALTRATO", "responsable_maltrato"),
    ("FECHA POSIBLE PRESCRIPCIÓN", "fecha_posible_prescripcion"),
    ("PRÓRROGA SI/NO", "prorroga"),
    ("ÚLTIMA ACTUACIÓN PROCESAL", "ultima_actuacion"),
    ("FECHA ÚLTIMO IMPULSO PROCESAL", "fecha_ultimo_impulso"),
    ("DESCRIPCIÓN CARGOS FORMULADOS", "descripcion_cargos"),
]

# ── Caché de JSON ──────────────────────────────────────────────────────────────

_tipologias_cache = None
_entidades_cache = None


def _get_tipologias():
    global _tipologias_cache
    if _tipologias_cache is None:
        try:
            path = _ROOT / "Tipologias_Json.txt"
            with open(path, "r", encoding="utf-8") as f:
                _tipologias_cache = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            _tipologias_cache = []
    return _tipologias_cache


def _get_entidades():
    global _entidades_cache
    if _entidades_cache is None:
        try:
            path = _ROOT / "EntidadesDependencias_Json.txt"
            with open(path, "r", encoding="utf-8") as f:
                _entidades_cache = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            _entidades_cache = []
    return _entidades_cache


# ── Helpers de texto y fecha ───────────────────────────────────────────────────

def _norm_txt(s) -> str:
    """Mayúsculas, sin tildes y sin espacios sobrantes — para comparar valores."""
    if s is None:
        return ""
    s = "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip().upper()


def _safe_date(s) -> date | None:
    """Acepta 'YYYY-MM-DD' y también 'YYYY-MM-DD HH:MM:SS' (legacy de importaciones anteriores)."""
    if not s:
        return None
    try:
        return date.fromisoformat(str(s).strip()[:10])
    except ValueError:
        return None


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    year = d.year + m // 12
    month = m % 12 + 1
    day = min(d.day, monthrange(year, month)[1])
    return date(year, month, day)


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return date(d.year + years, 2, 28)


def _parse_flexible_date(s: str) -> date | None:
    """Compatibilidad: 'AAAA', 'AAAA-MM' o 'AAAA-MM-DD'. Para texto libre en
    español usar app.fechas_libres.interpretar_fecha_libre."""
    d, _exacta = interpretar_fecha_libre(s)
    return d


# ── Semáforos ──────────────────────────────────────────────────────────────────

def _no_aplica(texto: str) -> dict:
    return {"dias": None, "clase": "sin-plazo", "texto": texto}


def _expediente_cerrado(exp: dict) -> bool:
    estado = _norm_txt(exp.get("estado_proceso"))
    return estado in ESTADOS_CERRADOS or estado.startswith("TRASLADADO")


def calcular_prescripcion(fecha_posible_prescripcion, fecha_hechos, tipo_conducta) -> dict:
    """Fecha de prescripción para el semáforo (ver app/fechas_libres.py).

    1. Si el abogado registró "FECHA POSIBLE PRESCRIPCIÓN", manda esa.
    2. Si no, FECHA DE LOS HECHOS + 5 años. Cuando los hechos mencionan varias
       fechas, para conducta permanente/continuada u omisiva se toma la última
       (la prescripción corre desde el último acto / cuando cesa el deber de
       actuar); para instantánea, la primera.
    Si el texto solo trae año o mes, la fecha es aproximada (inicio del periodo).
    """
    d, exacta = interpretar_fecha_libre(fecha_posible_prescripcion, "primera")
    if d:
        return {"fecha": d.isoformat(), "exacta": exacta, "fuente": "Fecha posible prescripción registrada"}
    conducta = _norm_txt(tipo_conducta)
    preferir = "ultima" if ("PERMANENTE" in conducta or "CONTINUADA" in conducta or "OMISIVA" in conducta) else "primera"
    dh, exacta = interpretar_fecha_libre(fecha_hechos, preferir)
    if dh:
        return {"fecha": _add_years(dh, 5).isoformat(), "exacta": exacta, "fuente": "Fecha de los hechos + 5 años"}
    return {"fecha": None, "exacta": False, "fuente": None}


def _alerta_prescripcion(presc: dict) -> dict:
    alerta = calcular_alerta(presc["fecha"])
    if alerta["dias"] is not None and not presc["exacta"]:
        alerta["aprox"] = True
        alerta["texto"] = "≈ " + alerta["texto"] + " (aprox.)"
    return alerta


def _enriquecer(exp: dict) -> dict:
    """Calcula vencimientos y semáforos (días hábiles Colombia). Plazos de la
    Ley 1952 de 2019: indagación previa 6 meses desde el auto de apertura;
    investigación 6 meses desde su apertura; prórroga = fecha de prórroga +
    tiempo de prórroga (6 meses si no se indicó, como el Excel oficial).

    Cada semáforo solo "corre" mientras el expediente está en esa etapa: un
    expediente que ya pasó a investigación no se reporta como vencido en
    indagación, y si la investigación tiene prórroga manda la prórroga."""
    etapa = _norm_txt(exp.get("etapa_actual"))
    tiene_inv = bool(_safe_date(exp.get("fecha_apertura_investigacion")))
    en_ip = etapa.startswith("INDAGACION") or (not etapa and not tiene_inv)
    en_id = etapa.startswith("INVESTIGACION") or (not etapa and tiene_inv)

    # INDAGACIÓN PREVIA = 6 meses desde la fecha del auto de apertura
    d = _safe_date(exp.get("fecha_auto_apertura_ind"))
    fv_ind = _add_months(d, 6).isoformat() if d else None
    exp["fecha_vencimiento_ind"] = fv_ind
    if not fv_ind:
        exp["alerta_ind"] = _no_aplica("Sin plazo")
    elif en_ip:
        exp["alerta_ind"] = calcular_alerta(fv_ind)
    else:
        exp["alerta_ind"] = _no_aplica("Etapa superada")

    # INVESTIGACIÓN DISCIPLINARIA = 6 meses desde la apertura
    d = _safe_date(exp.get("fecha_apertura_investigacion"))
    fv_inv = _add_months(d, 6).isoformat() if d else None
    exp["fecha_vencimiento_inv"] = fv_inv

    # PRÓRROGA = fecha de prórroga + tiempo (meses)
    fv_prorr = None
    d_prorr = _safe_date(exp.get("fecha_prorroga"))
    if d_prorr:
        try:
            meses = int(str(exp.get("tiempo_prorroga") or "").strip() or MESES_PRORROGA_DEFECTO)
        except ValueError:
            meses = MESES_PRORROGA_DEFECTO
        fv_prorr = _add_months(d_prorr, meses).isoformat()
    exp["fecha_vencimiento_prorroga"] = fv_prorr

    if en_id:
        if fv_prorr:
            exp["alerta_inv"] = _no_aplica("Prorrogada — ver prórroga") if fv_inv else _no_aplica("Sin plazo")
            exp["alerta_prorroga"] = calcular_alerta(fv_prorr)
        else:
            exp["alerta_inv"] = calcular_alerta(fv_inv) if fv_inv else _no_aplica("Sin plazo")
            exp["alerta_prorroga"] = _no_aplica("Sin plazo")
    else:
        exp["alerta_inv"] = _no_aplica("Etapa superada") if fv_inv else _no_aplica("Sin plazo")
        exp["alerta_prorroga"] = _no_aplica("Etapa superada") if fv_prorr else _no_aplica("Sin plazo")

    # PRESCRIPCIÓN
    presc = calcular_prescripcion(
        exp.get("fecha_posible_prescripcion"),
        exp.get("fecha_hechos_obs") or exp.get("fecha_hechos"),
        exp.get("tipo_conducta"),
    )
    exp["fecha_prescripcion"] = presc["fecha"]
    exp["prescripcion_exacta"] = presc["exacta"]
    exp["prescripcion_fuente"] = presc["fuente"]
    exp["alerta_prescripcion"] = _alerta_prescripcion(presc)

    # Si el expediente ya está cerrado (archivo, acumulado, incorporado o
    # trasladado), el plazo dejó de correr: no cuenta como "vencido" ni
    # "próximo" en ninguna vista (lista, dashboard, portal, export).
    if _expediente_cerrado(exp):
        for k in ("alerta_ind", "alerta_inv", "alerta_prescripcion", "alerta_prorroga"):
            exp[k] = _no_aplica("Cerrado — plazo no aplica")

    return exp


def alertas_activas(exp: dict) -> tuple:
    """Los 4 semáforos de un expediente ya enriquecido — usar SIEMPRE esta
    función para contar vencidos/próximos (lista, dashboard, portal, export)."""
    return (exp["alerta_ind"], exp["alerta_inv"], exp["alerta_prorroga"], exp["alerta_prescripcion"])


def _texto_alerta(a: dict) -> str:
    if a["dias"] is None:
        return a["texto"]
    icono = {"vencido": "🔴", "proximo": "🟡"}.get(a["clase"], "🟢")
    return f"{icono} {a['texto']}"


def _limpiar(v):
    if v is None or str(v).strip() == "":
        return None
    return str(v).strip()


def _next_n_expediente(conn, anio: int | None = None) -> str:
    """Siguiente consecutivo DEL AÑO (la numeración se reinicia cada año)."""
    anio = anio or date.today().year
    row = conn.execute(
        "SELECT MAX(CAST(n_expediente AS INTEGER)) FROM expedientes WHERE anio = ?", (anio,)
    ).fetchone()
    siguiente = (row[0] or 0) + 1
    return f"{siguiente:03d}"


def _abogados_activos() -> list[str]:
    """Lee los abogados desde la tabla usuarios (rol='abogado'), fuente de verdad
    administrada en Usuarios y Permisos. ABOGADOS queda como respaldo estático
    solo por si la tabla aún no tiene abogados registrados (instalación nueva)."""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT nombre_completo FROM usuarios WHERE rol='abogado' AND activo=1 ORDER BY nombre_completo"
        ).fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows] or ABOGADOS


def _ctx_base():
    hoy = date.today()
    return {
        "meses": MESES,
        "medios_ingreso": MEDIOS_INGRESO,
        "abogados": _abogados_activos(),
        "tipos_expediente": TIPOS_EXPEDIENTE,
        "tipos_conducta": TIPOS_CONDUCTA,
        "perfiles_investigado": PERFILES_INVESTIGADO,
        "tiempos_prorroga": TIEMPOS_PRORROGA,
        "opciones_prorroga": OPCIONES_PRORROGA,
        "etapas": ETAPAS,
        "estados": ESTADOS,
        "entidades_sugeridas": ENTIDADES_SUGERIDAS,
        "valores_sugeridos": VALORES_SUGERIDOS,
        "anios_form": list(range(hoy.year + 1, 2017, -1)),
        "tipologias_json": json.dumps(_get_tipologias(), ensure_ascii=False),
        "entidades_json": json.dumps(_get_entidades(), ensure_ascii=False),
        # Festivos colombianos para que el preview de semáforo en el formulario
        # (JS, antes de guardar) cuente días hábiles igual que el servidor
        # (calcular_alerta). Rango amplio: cubre prescripción (+5 años) y
        # expedientes con hechos/vencimientos antiguos ya vencidos.
        "festivos_json": json.dumps(festivos_iso_rango(hoy.year - 10, hoy.year + 10)),
    }


def _opciones_con_valores_bd(conn, columna: str, base: list[str]) -> list[str]:
    """Lista fija + cualquier valor distinto que exista en la BD (para que los
    filtros nunca escondan registros con valores históricos)."""
    extra = [r[0] for r in conn.execute(
        f"SELECT DISTINCT {columna} FROM expedientes WHERE {columna} IS NOT NULL "
        f"AND TRIM({columna}) != '' AND eliminado_en IS NULL ORDER BY {columna}"
    ).fetchall()]
    return base + [v for v in extra if v not in base]


def _filtra_alerta(r: dict, alerta: str) -> bool:
    als = alertas_activas(r)
    if alerta == "proximo60":
        return any(a["dias"] is not None and 31 <= a["dias"] <= 60 for a in als)
    return any(a["clase"] == alerta for a in als)


# ── Listado ────────────────────────────────────────────────────────────────────

@router.get("/expedientes", response_class=HTMLResponse)
async def lista_expedientes(
    request: Request,
    q: str = "",
    anio: str = "",
    mes: str = "",
    abogado: str = "",
    etapa: str = "",
    estado: str = "",
    alerta: str = "",
    page: int = 1,
    por_pagina: int = 50,
    msg: str = "",
):
    conn = get_db()
    # Parámetros de URL alterados a mano no deben tumbar la página (antes: 500).
    por_pagina = max(1, min(por_pagina, 500))
    if not anio.strip().isdigit():
        anio = ""
    filtros = ["eliminado_en IS NULL"]
    params = []

    if q:
        filtros.append("""(
            n_expediente LIKE ? OR CAST(n_expediente AS INTEGER) = ? OR item LIKE ?
            OR nombre_investigado LIKE ? OR asunto LIKE ?
            OR n_radicado LIKE ? OR quejoso LIKE ?
            OR entidad_origen LIKE ? OR tipologia LIKE ?
            OR abogado_asignado LIKE ? OR perfil_investigado LIKE ?
        )""")
        q_int = int(q.strip()) if q.strip().isdigit() else -1
        params += [f"%{q}%", q_int] + [f"%{q}%"] * 9
    if anio:
        filtros.append("anio = ?")
        params.append(int(anio))
    if mes:
        filtros.append("mes = ?")
        params.append(mes)
    if abogado:
        filtros.append("abogado_asignado LIKE ?")
        params.append(f"%{abogado}%")
    if etapa:
        filtros.append("etapa_actual = ?")
        params.append(etapa)
    if estado:
        filtros.append("estado_proceso = ?")
        params.append(estado)

    where = ("WHERE " + " AND ".join(filtros)) if filtros else ""
    orden = "ORDER BY anio DESC, CAST(n_expediente AS INTEGER) DESC"

    if alerta:
        # El semáforo se calcula en Python: hay que filtrar TODO antes de paginar
        # (antes se filtraba solo la página actual y el total quedaba mal).
        todos = [_enriquecer(dict(r)) for r in conn.execute(
            f"SELECT * FROM expedientes {where} {orden}", params).fetchall()]
        todos = [r for r in todos if _filtra_alerta(r, alerta)]
        total = len(todos)
        total_pages = max(1, (total + por_pagina - 1) // por_pagina)
        page = max(1, min(page, total_pages))
        rows = todos[(page - 1) * por_pagina: page * por_pagina]
    else:
        total = conn.execute(f"SELECT COUNT(*) FROM expedientes {where}", params).fetchone()[0]
        total_pages = max(1, (total + por_pagina - 1) // por_pagina)
        page = max(1, min(page, total_pages))
        offset = (page - 1) * por_pagina
        rows = [_enriquecer(dict(r)) for r in conn.execute(
            f"SELECT * FROM expedientes {where} {orden} LIMIT ? OFFSET ?",
            params + [por_pagina, offset],
        ).fetchall()]

    anios_list = [r[0] for r in conn.execute(
        "SELECT DISTINCT anio FROM expedientes WHERE anio IS NOT NULL AND eliminado_en IS NULL ORDER BY anio DESC"
    ).fetchall()]
    abogados_list = [r[0] for r in conn.execute(
        "SELECT DISTINCT abogado_asignado FROM expedientes WHERE abogado_asignado IS NOT NULL AND eliminado_en IS NULL ORDER BY abogado_asignado"
    ).fetchall()]
    etapas_list = _opciones_con_valores_bd(conn, "etapa_actual", ETAPAS)
    estados_list = _opciones_con_valores_bd(conn, "estado_proceso", ESTADOS)
    conn.close()

    return templates.TemplateResponse("lista.html", {
        "request": request,
        "rows": rows,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "por_pagina": por_pagina,
        "q": q, "anio": anio, "mes": mes,
        "abogado": abogado, "etapa": etapa,
        "estado": estado, "alerta": alerta,
        "anios_list": anios_list,
        "abogados_list": abogados_list,
        "etapas": etapas_list,
        "estados": estados_list,
        "meses": MESES,
        "msg": msg,
        "active": "lista",
    })


# ── API: preview del semáforo de prescripción en el formulario ────────────────

@router.get("/expedientes/api/prescripcion")
async def api_prescripcion(presc: str = "", hechos: str = "", conducta: str = ""):
    """El formulario la consulta mientras el abogado escribe, para que el
    preview use EXACTAMENTE el mismo intérprete de texto libre que el servidor."""
    p = calcular_prescripcion(presc, hechos, conducta)
    a = _alerta_prescripcion(p)
    return JSONResponse({"fecha": p["fecha"], "fuente": p["fuente"], "exacta": p["exacta"],
                         "clase": a["clase"], "texto": a["texto"], "dias": a["dias"]})


# ── Formulario: valores del POST ───────────────────────────────────────────────

def _valores_form(form) -> list:
    vals = []
    for c in CAMPOS_FORM:
        v = _limpiar(form.get(c))
        if c == "anio" and v:
            try:
                v = int(v)
            except ValueError:
                v = None
        vals.append(v)
    datos = dict(zip(CAMPOS_FORM, vals))
    # ITEM por defecto: NNN-AAAA (formato del Excel oficial)
    if not datos.get("item") and datos.get("n_expediente") and datos.get("anio"):
        n = datos["n_expediente"]
        datos["item"] = f"{int(n):03d}-{datos['anio']}" if n.isdigit() else f"{n}-{datos['anio']}"
    return [datos[c] for c in CAMPOS_FORM]


# ── Nuevo expediente ───────────────────────────────────────────────────────────

@router.get("/expediente/nuevo", response_class=HTMLResponse)
async def nuevo_form(request: Request):
    conn = get_db()
    proximo = _next_n_expediente(conn)
    conn.close()
    ctx = _ctx_base()
    ctx.update({
        "request": request,
        "r": {},
        "proximo_n": proximo,
        "anio_actual": date.today().year,
        "modo": "nuevo",
        "active": "nuevo",
    })
    return templates.TemplateResponse("form.html", ctx)


@router.post("/expediente/nuevo", response_class=HTMLResponse)
async def nuevo_post(request: Request):
    user = getattr(request.state, "user", None)
    if not _pw(user, _MOD):
        return RedirectResponse("/expedientes?msg=sin_permiso", status_code=303)

    form = await request.form()
    vals = _valores_form(form)
    datos = dict(zip(CAMPOS_FORM, vals))
    n_exp = datos.get("n_expediente") or ""
    anio_val = datos.get("anio") or ""

    conn = get_db()
    if n_exp and anio_val:
        en_papelera = conn.execute(
            "SELECT 1 FROM expedientes WHERE n_expediente = ? AND anio = ? AND eliminado_en IS NOT NULL",
            (n_exp, anio_val),
        ).fetchone()
        if en_papelera:
            conn.close()
            return RedirectResponse(f"/expedientes/papelera?msg=error_en_papelera_{n_exp}_{anio_val}", status_code=303)

    try:
        cur = conn.execute(
            f"INSERT INTO expedientes ({', '.join(CAMPOS_FORM)}, created_by) VALUES ({', '.join(['?']*len(CAMPOS_FORM))}, ?)",
            vals + [user.get("nombre_completo") if user else None],
        )
        conn.commit()
        new_id = cur.lastrowid
    except sqlite3.IntegrityError:
        conn.close()
        return RedirectResponse(f"/expedientes?msg=duplicado_{n_exp}_{anio_val}", status_code=303)
    conn.close()
    registrar_log(user, "CREAR", _MOD, f"Expediente {n_exp}", registro_id=new_id)
    return RedirectResponse(f"/expedientes?msg=creado", status_code=303)


# ── Detalle ────────────────────────────────────────────────────────────────────

@router.get("/expediente/{exp_id}", response_class=HTMLResponse)
async def detalle(request: Request, exp_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM expedientes WHERE id = ?", (exp_id,)).fetchone()
    if not row:
        conn.close()
        return RedirectResponse("/expedientes?msg=no_encontrado", status_code=303)
    historial = historial_registro(conn, _MOD, exp_id)
    conn.close()
    exp = _enriquecer(dict(row))
    ctx = _ctx_base()
    ctx.update({
        "request": request,
        "r": exp,
        "modo": "ver",
        "active": "lista",
        "historial": historial,
    })
    return templates.TemplateResponse("form.html", ctx)


# ── Editar ─────────────────────────────────────────────────────────────────────

@router.get("/expediente/{exp_id}/editar", response_class=HTMLResponse)
async def editar_form(request: Request, exp_id: int):
    conn = get_db()
    row = conn.execute("SELECT * FROM expedientes WHERE id = ?", (exp_id,)).fetchone()
    conn.close()
    if not row:
        return RedirectResponse("/expedientes?msg=no_encontrado", status_code=303)
    if row["eliminado_en"]:
        return RedirectResponse("/expedientes/papelera?msg=error_en_papelera", status_code=303)
    exp = _enriquecer(dict(row))
    ctx = _ctx_base()
    ctx.update({
        "request": request,
        "r": exp,
        "modo": "editar",
        "active": "lista",
    })
    return templates.TemplateResponse("form.html", ctx)


@router.post("/expediente/{exp_id}/editar", response_class=HTMLResponse)
async def editar_post(request: Request, exp_id: int):
    user = getattr(request.state, "user", None)
    if not _pw(user, _MOD):
        return RedirectResponse(f"/expediente/{exp_id}?msg=sin_permiso", status_code=303)

    form = await request.form()
    vals = _valores_form(form)
    datos = dict(zip(CAMPOS_FORM, vals))
    set_clause = ", ".join(f"{c} = ?" for c in CAMPOS_FORM)

    n_exp = datos.get("n_expediente") or str(exp_id)
    anio_val = datos.get("anio") or ""
    conn = get_db()
    try:
        conn.execute(
            f"UPDATE expedientes SET {set_clause}, updated_at = datetime('now','localtime') WHERE id = ? AND eliminado_en IS NULL",
            vals + [exp_id],
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return RedirectResponse(f"/expedientes?msg=duplicado_{n_exp}_{anio_val}", status_code=303)
    conn.close()
    registrar_log(user, "EDITAR", _MOD, f"Expediente {n_exp}", registro_id=exp_id)
    return RedirectResponse(f"/expedientes?msg=actualizado", status_code=303)


# ── Eliminar ───────────────────────────────────────────────────────────────────

@router.post("/expediente/{exp_id}/eliminar")
async def eliminar(request: Request, exp_id: int):
    user = getattr(request.state, "user", None)
    if not _pw(user, _MOD):
        return RedirectResponse("/expedientes?msg=sin_permiso", status_code=303)
    conn = get_db()
    row = conn.execute("SELECT n_expediente FROM expedientes WHERE id = ?", (exp_id,)).fetchone()
    n_exp = row["n_expediente"] if row else str(exp_id)
    conn.execute(
        "UPDATE expedientes SET eliminado_en = datetime('now','localtime'), eliminado_por = ? WHERE id = ?",
        (user.get("nombre_completo") if user else None, exp_id),
    )
    conn.commit()
    conn.close()
    registrar_log(user, "ELIMINAR", _MOD, f"Expediente {n_exp}", registro_id=exp_id)
    return RedirectResponse(f"/expedientes?msg=eliminado_{n_exp}", status_code=303)


# ── Papelera de reciclaje ────────────────────────────────────────────────────

@router.get("/expedientes/papelera", response_class=HTMLResponse)
async def papelera(request: Request, msg: str = ""):
    user = getattr(request.state, "user", None)
    if not _pw(user, _MOD):
        return RedirectResponse("/expedientes?msg=sin_permiso", status_code=303)
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM expedientes WHERE eliminado_en IS NOT NULL ORDER BY eliminado_en DESC"
    ).fetchall()
    conn.close()
    registros = [{
        "id": r["id"],
        "titulo": f"Expediente {r['n_expediente']}" + (f" / {r['anio']}" if r["anio"] else ""),
        "subtitulo": r["nombre_investigado"] or r["quejoso"] or "",
        "eliminado_en": r["eliminado_en"],
        "eliminado_por": r["eliminado_por"],
    } for r in rows]
    return templates.TemplateResponse("papelera.html", {
        "request": request, "modulo_nombre": "Base Expedientes", "prefix": "/expediente",
        "base_template": "base.html", "registros": registros,
        "volver_url": "/expedientes", "active": "papelera", "msg": msg,
    })


@router.post("/expediente/{exp_id}/restaurar")
async def restaurar(request: Request, exp_id: int):
    user = getattr(request.state, "user", None)
    if not _pw(user, _MOD):
        return RedirectResponse("/expedientes/papelera?msg=sin_permiso", status_code=303)
    conn = get_db()
    try:
        conn.execute("UPDATE expedientes SET eliminado_en = NULL, eliminado_por = NULL WHERE id = ?", (exp_id,))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return RedirectResponse("/expedientes/papelera?msg=error_duplicado", status_code=303)
    conn.close()
    registrar_log(user, "RESTAURAR", _MOD, f"Expediente id={exp_id}", registro_id=exp_id)
    return RedirectResponse("/expedientes/papelera?msg=restaurado", status_code=303)


@router.post("/expediente/{exp_id}/purgar")
async def purgar(request: Request, exp_id: int):
    user = getattr(request.state, "user", None)
    if not user or user.get("rol") not in ROLES_SUPERUSUARIO:
        return RedirectResponse("/expedientes/papelera?msg=sin_permiso", status_code=303)
    conn = get_db()
    conn.execute("DELETE FROM expedientes WHERE id = ? AND eliminado_en IS NOT NULL", (exp_id,))
    conn.commit()
    conn.close()
    registrar_log(user, "PURGAR", _MOD, f"Expediente id={exp_id} — eliminado definitivamente", registro_id=exp_id)
    return RedirectResponse("/expedientes/papelera?msg=purgado", status_code=303)


# ── Exportar — Página de personalización ──────────────────────────────────────

@router.get("/exportar-filtrado", response_class=HTMLResponse)
async def exportar_filtrado_page(request: Request):
    conn = get_db()
    anios_list = [r[0] for r in conn.execute(
        "SELECT DISTINCT anio FROM expedientes WHERE anio IS NOT NULL AND eliminado_en IS NULL ORDER BY anio DESC"
    ).fetchall()]
    total_preview = conn.execute("SELECT COUNT(*) FROM expedientes WHERE eliminado_en IS NULL").fetchone()[0]
    abogados_bd = [r[0] for r in conn.execute(
        "SELECT DISTINCT abogado_asignado FROM expedientes WHERE abogado_asignado IS NOT NULL AND eliminado_en IS NULL ORDER BY abogado_asignado"
    ).fetchall()]
    etapas_list = _opciones_con_valores_bd(conn, "etapa_actual", ETAPAS)
    estados_list = _opciones_con_valores_bd(conn, "estado_proceso", ESTADOS)
    conn.close()
    activos = _abogados_activos()
    filtros = {
        "anios": [], "abogados": [], "etapas": [], "estados": [],
        "fecha_desde": "", "fecha_hasta": "",
        "solo_vencidos": False, "proximos_30": False, "proximos_60": False,
        "bloques_off": [],
    }
    return templates.TemplateResponse("exportar_filtrado.html", {
        "request": request,
        "active": "exportar",
        "anios": anios_list,
        # activos + históricos (abogados que ya no están pero tienen expedientes)
        "abogados": activos + [a for a in abogados_bd if a not in activos],
        "etapas": etapas_list,
        "estados": estados_list,
        "filtros": filtros,
        "total_preview": total_preview,
    })


# ── Exportar — Descarga Excel ──────────────────────────────────────────────────

@router.get("/exportar-filtrado/descargar")
async def exportar_descargar(
    request: Request,
    q: str = "",
    anio: str = "",
    mes: str = "",
    abogado: str = "",
    etapa: str = "",
    estado: str = "",
    alerta: str = "",
    solo_vencidos: str = "",
    proximos_30: str = "",
    proximos_60: str = "",
    incluir_todos: str = "",
    fecha_desde: str = "",
    fecha_hasta: str = "",
):
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        return RedirectResponse("/expedientes?msg=error_openpyxl")

    anios_sel    = [a for a in request.query_params.getlist("anios") if a.strip().isdigit()]
    if not anio.strip().isdigit():
        anio = ""
    abogados_sel = request.query_params.getlist("abogados")
    etapas_sel   = request.query_params.getlist("etapas")
    estados_sel  = request.query_params.getlist("estados")
    bloques      = request.query_params.getlist("bloques")
    if not bloques:
        bloques = list(BLOQUES_EXPORT)
    if "identificacion" not in bloques:
        bloques.append("identificacion")

    conn = get_db()
    filtros_sql, params = [], []

    # Filtros simples (compat con lista.html y dashboard)
    if q:
        filtros_sql.append("(n_expediente LIKE ? OR item LIKE ? OR nombre_investigado LIKE ? OR asunto LIKE ? OR n_radicado LIKE ? OR quejoso LIKE ?)")
        params += [f"%{q}%"] * 6
    if anio:
        filtros_sql.append("anio = ?"); params.append(int(anio))
    if mes:
        filtros_sql.append("mes = ?"); params.append(mes)
    if abogado:
        filtros_sql.append("abogado_asignado LIKE ?"); params.append(f"%{abogado}%")
    if etapa:
        filtros_sql.append("etapa_actual = ?"); params.append(etapa)
    if estado:
        filtros_sql.append("estado_proceso = ?"); params.append(estado)

    # Filtros multi-select (formulario personalizado)
    if anios_sel:
        filtros_sql.append(f"anio IN ({','.join(['?']*len(anios_sel))})")
        params += [int(a) for a in anios_sel]
    if abogados_sel:
        filtros_sql.append(f"abogado_asignado IN ({','.join(['?']*len(abogados_sel))})")
        params += abogados_sel
    if etapas_sel:
        filtros_sql.append(f"etapa_actual IN ({','.join(['?']*len(etapas_sel))})")
        params += etapas_sel
    if estados_sel:
        filtros_sql.append(f"estado_proceso IN ({','.join(['?']*len(estados_sel))})")
        params += estados_sel
    if fecha_desde:
        filtros_sql.append("substr(fecha_radicado,1,10) >= ?"); params.append(fecha_desde)
    if fecha_hasta:
        filtros_sql.append("substr(fecha_radicado,1,10) <= ?"); params.append(fecha_hasta)

    todos = [_enriquecer(dict(r)) for r in conn.execute(
        "SELECT * FROM expedientes WHERE eliminado_en IS NULL ORDER BY anio, CAST(n_expediente AS INTEGER)"
    ).fetchall()]
    where = " AND ".join(["eliminado_en IS NULL"] + filtros_sql)
    ids_sql = {r[0] for r in conn.execute(f"SELECT id FROM expedientes WHERE {where}", params).fetchall()}
    conn.close()

    # Filtros de alerta — misma fuente de verdad que la Lista y el Dashboard.
    def _cumple(d):
        if d["id"] not in ids_sql:
            return False
        als = alertas_activas(d)
        if alerta and not _filtra_alerta(d, alerta):
            return False
        # Casillas de alerta: si hay varias marcadas, basta con cumplir una.
        condiciones = []
        if solo_vencidos:
            condiciones.append(any(a["clase"] == "vencido" for a in als))
        if proximos_30:
            condiciones.append(any(a["dias"] is not None and 0 <= a["dias"] <= 30 for a in als))
        if proximos_60:
            condiciones.append(any(a["dias"] is not None and 31 <= a["dias"] <= 60 for a in als))
        return any(condiciones) if condiciones else True

    if incluir_todos:
        # "Todo + indicador de filtro" (Dashboard): todos los expedientes con
        # una columna EN FILTRO (SI/NO) para usar el AutoFiltro de Excel.
        datos = todos
        en_filtro = {d["id"]: ("SI" if _cumple(d) else "NO") for d in datos}
    else:
        datos = [d for d in todos if _cumple(d)]
        en_filtro = None

    for d in datos:
        d["_sem_ind"] = _texto_alerta(d["alerta_ind"])
        d["_sem_inv"] = _texto_alerta(d["alerta_inv"])
        d["_sem_prorroga"] = _texto_alerta(d["alerta_prorroga"])
        d["_sem_prescripcion"] = _texto_alerta(d["alerta_prescripcion"])

    columnas = [c for c in COLUMNAS_EXCEL if c[0] in bloques]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Base Expedientes"
    h_font   = Font(bold=True, color="FFFFFF", size=10)
    fill_h   = PatternFill("solid", fgColor="1B4F8A")
    fill_calc = PatternFill("solid", fgColor="0D3060")
    alt_fill = PatternFill("solid", fgColor="EBF1F8")
    center   = Alignment(horizontal="center", vertical="center", wrap_text=True)

    encabezados = [h for _, h, _, _ in columnas] + (["EN FILTRO"] if en_filtro else [])
    for ci, h in enumerate(encabezados, 1):
        cell = ws.cell(row=1, column=ci, value=h)
        es_calc = ci <= len(columnas) and columnas[ci - 1][3] == "calc"
        cell.fill = fill_calc if es_calc else fill_h
        cell.font = h_font; cell.alignment = center
    ws.row_dimensions[1].height = 54

    def _valor(d, campo, tipo):
        v = d.get(campo)
        if v is None or str(v).strip() == "":
            # En Tipo de conducta y Prórroga "N/A" es una opción real de la
            # lista: si está vacío se deja la celda vacía para que al reimportar
            # no se convierta en "N/A".
            return None if campo in _CAMPOS_NA_VALIDO else "N/A"
        if tipo == "fecha" or (tipo == "calc" and campo.startswith("fecha_")):
            f = _safe_date(v)
            return f if f else v
        if tipo == "entero":
            try:
                return int(v)
            except (TypeError, ValueError):
                return v
        return v

    for ri, d in enumerate(datos, 2):
        fill = alt_fill if ri % 2 == 0 else None
        for ci, (_, _, campo, tipo) in enumerate(columnas, 1):
            val = _valor(d, campo, tipo)
            cell = ws.cell(row=ri, column=ci, value=val)
            cell.alignment = Alignment(vertical="center")
            if isinstance(val, date):
                cell.number_format = "DD/MM/YYYY"
            if fill:
                cell.fill = fill
        if en_filtro:
            cell = ws.cell(row=ri, column=len(columnas) + 1, value=en_filtro[d["id"]])
            if fill:
                cell.fill = fill

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col[1:]), default=10)
        ws.column_dimensions[col[0].column_letter].width = max(12, min(max_len + 4, 45))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    hoy_str = date.today().strftime("%Y%m%d")
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=BaseExpedientes_{hoy_str}.xlsx"},
    )


# ── Importar Excel ─────────────────────────────────────────────────────────────

def _norm_header(h) -> str:
    """Encabezado comparable: sin tildes, mayúsculas, solo letras/números y '/'."""
    s = _norm_txt(h)
    s = re.sub(r"[^A-Z0-9/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# Encabezados reconocidos → campo de BD. Cubre: (1) el Excel oficial "BASE
# EXPEDIENTES 2026" (y lo que exporta hoy el sistema, que usa esos mismos
# encabezados), (2) el formato del exportador anterior y (3) el Backup General.
# Las columnas calculadas (vencimientos, semáforos) no están → se ignoran.
_HEADER_ALIAS = {
    # formato anterior del exportador / backup
    "N. EXPEDIENTE": "n_expediente", "AÑO": "anio", "MES": "mes",
    "MEDIO DE INGRESO": "medio_ingreso", "N. RADICADO": "n_radicado",
    "FECHA RADICADO": "fecha_radicado", "ABOGADO ASIGNADO": "abogado_asignado",
    "ENTIDAD ORIGEN": "entidad_origen", "QUEJOSO": "quejoso", "ASUNTO": "asunto",
    "IMPEDIMENTO": "impedimento",
    "FECHA APERTURA EXPEDIENTE": "fecha_apertura_expediente",
    "F. APERTURA EXPEDIENTE": "fecha_apertura_expediente",
    "N. AUTO APERTURA INDAGACIÓN": "numero_auto_apertura_ind",
    "N. AUTO APERTURA IND.": "numero_auto_apertura_ind",
    "FECHA AUTO APERTURA IND.": "fecha_auto_apertura_ind",
    "F. AUTO APERTURA IND.": "fecha_auto_apertura_ind",
    "TIPO EXPEDIENTE": "tipo_expediente",
    "TIPOLOGIA": "tipologia",
    "RELACIONADO SINIESTRO": "relacionado_siniestro", "REL. SINIESTRO": "relacionado_siniestro",
    "RESPONSABLE SINIESTRO": "responsable_siniestro", "RESP. SINIESTRO": "responsable_siniestro",
    "RELACIONADO MALTRATO": "relacionado_maltrato", "REL. MALTRATO/ACOSO": "relacionado_maltrato",
    "RELACIONADO CORRUPCIÓN": "relacionado_corrupcion", "REL. CORRUPCIÓN": "relacionado_corrupcion",
    "VALORES INSTITUCIONALES": "valores_institucionales",
    "FECHA HECHOS (OBSERVACIONES)": "fecha_hechos_obs", "FECHA HECHOS (OBS.)": "fecha_hechos_obs",
    "FECHA HECHOS (OBS)": "fecha_hechos_obs",
    "FECHA HECHOS": "fecha_hechos",
    "F. ÚLTIMA ACTUACIÓN INDAGACIÓN": "fecha_ultima_act_indagacion",
    "F. ÚLTIMA ACT. INDAGACIÓN": "fecha_ultima_act_indagacion",
    "F. ÚLTIMA ACT. IND.": "fecha_ultima_act_indagacion",
    "N. AUTO ÚLTIMA ACT. IND.": "numero_auto_ultima_act_ind",
    "F. APERTURA INVESTIGACIÓN": "fecha_apertura_investigacion",
    "F. APERTURA INV.": "fecha_apertura_investigacion",
    "N. AUTO APERTURA INV.": "numero_auto_apertura_inv",
    "F. ÚLTIMA ACTUACIÓN INVESTIGACIÓN": "fecha_ultima_act_investigacion",
    "F. ÚLTIMA ACT. INVESTIGACIÓN": "fecha_ultima_act_investigacion",
    "F. ÚLTIMA ACT. INV.": "fecha_ultima_act_investigacion",
    "N. AUTO ÚLTIMA ACT. INV.": "numero_auto_ultima_act_inv",
    "NOMBRE INVESTIGADO": "nombre_investigado",
    "CÉDULA": "cedula",
    "PERFIL INVESTIGADO": "perfil_investigado",
    "ÁREA ORIGEN INVESTIGADO": "area_origen_investigado",
    "FECHA PRÓRROGA": "fecha_prorroga", "F. PRÓRROGA": "fecha_prorroga",
    "N. AUTO PRÓRROGA": "numero_auto_prorroga",
    "TIEMPO PRÓRROGA": "tiempo_prorroga",
    "N. AUTO TRASLADO": "numero_auto_traslado", "F. AUTO TRASLADO": "fecha_auto_traslado",
    "N. AUTO ACUMULACIÓN": "numero_auto_acumulacion", "F. AUTO ACUMULACIÓN": "fecha_auto_acumulacion",
    "EXPEDIENTE ACUMULA": "expediente_acumula", "EXP. ACUMULA": "expediente_acumula",
    "F. AUTO ARCHIVO": "fecha_auto_archivo", "N. AUTO ARCHIVO": "numero_auto_archivo",
    "F. AUTO PLIEGO CARGOS": "fecha_auto_pliego_cargos",
    "N. AUTO PLIEGO CARGOS": "numero_auto_pliego_cargos",
    "ETAPA ACTUAL": "etapa_actual", "ESTADO DEL PROCESO": "estado_proceso",
    "OBSERVACIONES": "observaciones",
    "CREADO POR": "created_by", "FECHA CREACIÓN": "created_at", "ÚLTIMA ACTUALIZACIÓN": "updated_at",
    # variantes del Excel oficial
    "N. RADICADO COMUNICACION INICIAL": "n_radicado",
    "FECHA DE LOS HECHOS ": "fecha_hechos_obs",
}

HEADER_CAMPO = {_norm_header(h): c for h, c in _HEADER_ALIAS.items()}
HEADER_CAMPO.update({_norm_header(h): c for _, h, c, t in COLUMNAS_EXCEL if t != "calc"})
HEADER_CAMPO.update({_norm_header(h): c for h, c in CAMPOS_V57})

_VACIOS = ("", "nan", "None", "#VALUE!", "#N/A", "#REF!", "—")
# En estos campos "N/A" es un valor con significado (opción de la lista);
# en el resto equivale a vacío (el exportador escribe N/A en celdas vacías).
_CAMPOS_NA_VALIDO = {"tipo_conducta", "prorroga"}
_CAMPOS_TEXTO_LARGO = {"observaciones", "asunto", "descripcion_tipologia", "descripcion_cargos",
                       "nombre_investigado", "perfil_investigado", "cedula", "n_radicado"}


def _valor_texto(val):
    if val is None:
        return None
    if isinstance(val, _dt):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, float) and val.is_integer():
        val = int(val)
    s = str(val).strip()
    return None if s in _VACIOS else s


def _a_fecha_iso(val) -> tuple[str | None, str | None]:
    """(fecha ISO, texto no reconocido). Acepta fechas reales de Excel,
    'AAAA-MM-DD[ hh:mm:ss]' y 'DD/MM/AAAA'."""
    if val is None:
        return None, None
    if isinstance(val, _dt):
        return val.date().isoformat(), None
    if isinstance(val, date):
        return val.isoformat(), None
    s = str(val).strip()
    if s in _VACIOS or s.upper() in ("N/A", "NA"):
        return None, None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), None
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat(), None
        except ValueError:
            pass
    return None, s


def _normalizar_import(campo: str, val, notas: list, correcciones: list, etiqueta: str):
    """Convierte el valor de una celda al formato de la BD según el tipo de campo.
    - notas: textos que no son fecha en una columna de fecha → van a OBSERVACIONES
      (no se pierde nada).
    - correcciones: arreglos automáticos de digitación, para reportarlos."""
    if campo in CAMPOS_FECHA:
        iso, texto = _a_fecha_iso(val)
        if texto:
            notas.append(f"{etiqueta}: {texto}")
        return iso

    if campo in CAMPOS_FECHA_LIBRE:
        if isinstance(val, str) and val.strip().upper() in ("N/A", "NA"):
            return None
        if campo == "fecha_posible_prescripcion":
            # "27-jun-30" digitado en Excel queda guardado como 27/06/1930:
            # una prescripción nunca puede ser anterior a 1990 → era 2030.
            if isinstance(val, (_dt, date)) and val.year < 1990:
                nuevo = val.replace(year=val.year + 100)
                correcciones.append(f"{etiqueta}: {val.strftime('%d/%m/%Y')} → {nuevo.strftime('%d/%m/%Y')}")
                val = nuevo
            elif isinstance(val, str) and re.fullmatch(r"\s*(\d{3})[oO]\s*", val):
                nuevo = re.sub(r"[oO]", "0", val.strip())
                correcciones.append(f"{etiqueta}: '{val.strip()}' → '{nuevo}' (letra O por cero)")
                val = nuevo
        return formatear_fecha_excel(val)

    if campo == "anio":
        try:
            return int(float(str(val).strip())) if val not in (None, "") else None
        except ValueError:
            return None

    s = _valor_texto(val)
    if s is None:
        return None
    # Los textos largos (observaciones, hechos, descripciones) se guardan tal
    # cual; en los campos cortos se colapsan espacios dobles ("MARA LUCIA UCROS  MERLANO").
    if campo not in _CAMPOS_TEXTO_LARGO:
        s = re.sub(r"[ \t]+", " ", s).strip()
    if s.upper() in ("N/A", "NA") and campo not in _CAMPOS_NA_VALIDO:
        return None

    if campo == "abogado_asignado":
        s = s.upper()
        return ABOGADO_ALIAS.get(s, s)
    if campo == "tipo_conducta":
        n = _norm_txt(s)
        if "INSTANT" in n:
            return "CONDUCTA INSTANTÁNEA"
        if "PERMANENTE" in n or "CONTINU" in n:
            return "CONDUCTA PERMANENTE O CONTINUADA"
        if "OMISIV" in n:
            return "CONDUCTA OMISIVA"
        return "N/A" if n in ("N/A", "NA") else s
    if campo == "prorroga":
        n = _norm_txt(s)
        return {"SI": "SI", "SÍ": "SI", "NO": "NO", "N/A": "N/A", "NA": "N/A"}.get(n, s)
    if campo in ("etapa_actual", "estado_proceso", "impedimento", "relacionado_siniestro",
                 "relacionado_maltrato", "relacionado_corrupcion", "tipo_expediente",
                 "medio_ingreso", "mes"):
        return s.upper()
    if campo == "n_expediente":
        return str(int(s)) if s.isdigit() else s
    return s


def _clave_exp(n_exp, anio) -> tuple:
    n = str(n_exp or "").strip()
    n = str(int(n)) if n.isdigit() else n.upper()
    try:
        a = int(anio) if anio not in (None, "") else None
    except (TypeError, ValueError):
        a = None
    return (n, a)


def importar_libro_expedientes(conn, wb) -> dict:
    """Reemplaza los expedientes activos con los del libro de Excel. NO hace
    commit (lo decide quien llama). Reglas:
    - Detecta la hoja por encabezados ('Base Expedientes' o la primera hoja que
      tenga al menos 5 columnas reconocidas — p. ej. 'Hoja1' del Excel oficial).
    - Columnas que el Excel no trae (p. ej. OBSERVACIONES, ÁREA ORIGEN) conservan
      el valor que ya tenía ese mismo expediente (N° + año) en el sistema.
    - El Seguimiento Mensual se conserva y se re-vincula.
    - La papelera de reciclaje no se toca.
    """
    ws, col_campo = None, {}
    candidatas = (["Base Expedientes"] if "Base Expedientes" in wb.sheetnames else []) + \
                 [n for n in wb.sheetnames if n != "Base Expedientes"]
    for nombre in candidatas:
        hoja = wb[nombre]
        encabezados = [hoja.cell(1, c).value for c in range(1, hoja.max_column + 1)]
        mapa = {}
        for ci, h in enumerate(encabezados):
            campo = HEADER_CAMPO.get(_norm_header(h))
            if campo and campo not in mapa.values():
                mapa[ci] = campo
        if len(mapa) >= 5 and "n_expediente" in mapa.values():
            ws, col_campo = hoja, mapa
            break
    if ws is None:
        raise ValueError("hoja")

    etiquetas = {ci: str(ws.cell(1, ci + 1).value or "").strip() for ci in col_campo}
    campos_excel = set(col_campo.values())
    cols_bd = [r[1] for r in conn.execute("PRAGMA table_info(expedientes)").fetchall()]
    conservables = [c for c in cols_bd if c not in campos_excel
                    and c not in ("id", "eliminado_en", "eliminado_por", "updated_at")]

    anteriores = {}
    for r in conn.execute("SELECT * FROM expedientes WHERE eliminado_en IS NULL").fetchall():
        anteriores[_clave_exp(r["n_expediente"], r["anio"])] = dict(r)

    # Respaldo de Seguimiento Mensual ANTES del wipe: el DELETE de abajo dispara
    # ON DELETE CASCADE sobre seguimiento_mensual (FK a expedientes.id).
    seguimiento_backup = [dict(r) for r in conn.execute("""
        SELECT e.n_expediente, e.anio AS exp_anio,
               sm.anio AS sm_anio, sm.mes, sm.descripcion, sm.created_by
        FROM seguimiento_mensual sm
        JOIN expedientes e ON e.id = sm.expediente_id
        WHERE e.eliminado_en IS NULL
    """).fetchall()]

    conn.execute("DELETE FROM expedientes WHERE eliminado_en IS NULL")
    claves_papelera = {_clave_exp(r[0], r[1]) for r in conn.execute(
        "SELECT n_expediente, anio FROM expedientes WHERE eliminado_en IS NOT NULL").fetchall()}

    count, conservados, omitidos_papelera = 0, 0, 0
    correcciones, notas_total = [], 0
    nuevo_id_por_clave: dict[tuple, int] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(v not in (None, "") for v in row):
            continue
        notas: list[str] = []
        corr_fila: list[str] = []
        datos = {}
        for ci, campo in col_campo.items():
            val = row[ci] if ci < len(row) else None
            datos[campo] = _normalizar_import(campo, val, notas, corr_fila, etiquetas[ci])
        if not datos.get("n_expediente"):
            continue
        clave = _clave_exp(datos["n_expediente"], datos.get("anio"))
        if clave in nuevo_id_por_clave:
            raise ValueError(f"duplicado_{clave[0]}_{clave[1]}")
        if clave in claves_papelera:
            omitidos_papelera += 1
            continue
        if not datos.get("item") and "item" not in campos_excel and clave[0].isdigit() and clave[1]:
            datos["item"] = f"{int(clave[0]):03d}-{clave[1]}"
        previo = anteriores.get(clave)
        if previo:
            usados = False
            for c in conservables:
                if previo.get(c) not in (None, "") and c not in datos:
                    datos[c] = previo[c]
                    usados = True
            conservados += usados
        if notas:
            notas_total += len(notas)
            extra = " | ".join(f"[{n}]" for n in notas)
            obs = datos.get("observaciones")
            if not obs or extra not in obs:
                datos["observaciones"] = f"{obs} {extra}".strip() if obs else extra
        etiqueta_exp = datos.get("item") or f"{clave[0]}-{clave[1]}"
        correcciones += [f"{etiqueta_exp} — {c}" for c in corr_fila]

        campos_ins = list(datos.keys())
        cur = conn.execute(
            f"INSERT INTO expedientes ({', '.join(campos_ins)}) VALUES ({', '.join(['?']*len(campos_ins))})",
            [datos[c] for c in campos_ins],
        )
        nuevo_id_por_clave[clave] = cur.lastrowid
        count += 1

    restaurados = 0
    for sb in seguimiento_backup:
        nuevo_id = nuevo_id_por_clave.get(_clave_exp(sb["n_expediente"], sb["exp_anio"]))
        if nuevo_id:
            conn.execute(
                """INSERT INTO seguimiento_mensual
                       (expediente_id, anio, mes, descripcion, created_by)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(expediente_id, anio, mes) DO UPDATE SET
                       descripcion = excluded.descripcion,
                       created_by  = excluded.created_by""",
                (nuevo_id, sb["sm_anio"], sb["mes"], sb["descripcion"], sb["created_by"]),
            )
            restaurados += 1

    return {
        "hoja": ws.title, "insertados": count, "conservados": conservados,
        "seguimientos": restaurados, "correcciones": correcciones,
        "notas": notas_total, "omitidos_papelera": omitidos_papelera,
        "columnas": len(col_campo),
    }


@router.get("/importar", response_class=HTMLResponse)
async def importar_form(request: Request, msg: str = ""):
    user = getattr(request.state, "user", None)
    if not _pi(user, _MOD):
        return RedirectResponse("/expedientes?msg=sin_permiso", status_code=303)
    conn = get_db()
    total_bd = conn.execute("SELECT COUNT(*) FROM expedientes WHERE eliminado_en IS NULL").fetchone()[0]
    conn.close()
    return templates.TemplateResponse("importar.html", {
        "request": request,
        "active": "importar",
        "msg": msg,
        "total_bd": total_bd,
    })


@router.post("/importar", response_class=HTMLResponse)
async def importar_post(request: Request):
    user = getattr(request.state, "user", None)
    if not _pi(user, _MOD):
        return RedirectResponse("/expedientes?msg=sin_permiso", status_code=303)
    try:
        import openpyxl
    except ImportError:
        return RedirectResponse("/importar?msg=error_openpyxl", status_code=303)

    form = await request.form()
    archivo = form.get("archivo")
    if not archivo or not archivo.filename:
        return RedirectResponse("/importar?msg=error_vacio", status_code=303)

    contenido = await archivo.read()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception:
        return RedirectResponse("/importar?msg=error_archivo", status_code=303)

    conn = get_db()
    try:
        res = importar_libro_expedientes(conn, wb)
        conn.commit()
    except ValueError as e:
        conn.rollback()
        conn.close()
        motivo = str(e)
        if motivo == "hoja":
            return RedirectResponse("/importar?msg=error_hoja", status_code=303)
        return RedirectResponse(f"/importar?msg=error_{motivo}", status_code=303)
    except Exception:
        conn.rollback()
        conn.close()
        return RedirectResponse("/importar?msg=error_import", status_code=303)
    conn.close()
    registrar_log(
        user, "IMPORTAR", _MOD,
        f"{res['insertados']} expedientes (hoja '{res['hoja']}'), {res['seguimientos']} seguimientos preservados, "
        f"{len(res['correcciones'])} correcciones automáticas",
    )
    return RedirectResponse(f"/expedientes?msg=importado_{res['insertados']}", status_code=303)


@router.get("/autos", response_class=HTMLResponse)
async def autos_redirect(request: Request):
    return RedirectResponse("/control-autos/", status_code=302)
