import os
import sqlite3
from pathlib import Path
from datetime import date, timedelta

from app.dias_habiles import dias_habiles_diff as _dias_habiles_diff

# SDS-TIC-LN-016 §5.4.3.a: ningún ambiente de pruebas debe usar datos reales
# de producción. OCDI corre en un solo PC con una sola BD por diseño (no hay
# ambientes separados de infraestructura), así que la variable de entorno
# OCDI_DB_PATH es el mecanismo para levantar la app contra una base de datos
# de prueba (ver crear_bd_prueba.py) sin tocar nunca data/ocdi.db real. Sin
# esa variable, el comportamiento es exactamente el de siempre.
DB_PATH = Path(os.environ.get("OCDI_DB_PATH") or (Path(__file__).parent.parent / "data" / "ocdi.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS expedientes (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    n_expediente                    TEXT NOT NULL,
    anio                            INTEGER,
    mes                             TEXT,
    medio_ingreso                   TEXT,
    n_radicado                      TEXT,
    fecha_radicado                  TEXT,
    abogado_asignado                TEXT,
    entidad_origen                  TEXT,
    quejoso                         TEXT,
    asunto                          TEXT,
    impedimento                     TEXT DEFAULT 'NO',
    fecha_apertura_expediente       TEXT,
    numero_auto_apertura_ind        TEXT,
    fecha_auto_apertura_ind         TEXT,
    tipo_expediente                 TEXT,
    tipologia                       TEXT,
    relacionado_siniestro           TEXT DEFAULT 'NO',
    responsable_siniestro           TEXT,
    relacionado_maltrato            TEXT DEFAULT 'NO',
    relacionado_corrupcion          TEXT DEFAULT 'NO',
    valores_institucionales         TEXT,
    fecha_hechos_obs                TEXT,
    fecha_hechos                    TEXT,
    fecha_ultima_act_indagacion     TEXT,
    numero_auto_ultima_act_ind      TEXT,
    fecha_apertura_investigacion    TEXT,
    numero_auto_apertura_inv        TEXT,
    nombre_investigado              TEXT,
    cedula                          TEXT,
    perfil_investigado              TEXT,
    area_origen_investigado         TEXT,
    fecha_prorroga                  TEXT,
    numero_auto_prorroga            TEXT,
    tiempo_prorroga                 TEXT,
    fecha_ultima_act_investigacion  TEXT,
    numero_auto_ultima_act_inv      TEXT,
    numero_auto_traslado            TEXT,
    fecha_auto_traslado             TEXT,
    numero_auto_acumulacion         TEXT,
    fecha_auto_acumulacion          TEXT,
    expediente_acumula              TEXT,
    fecha_auto_archivo              TEXT,
    numero_auto_archivo             TEXT,
    fecha_auto_pliego_cargos        TEXT,
    numero_auto_pliego_cargos       TEXT,
    etapa_actual                    TEXT,
    estado_proceso                  TEXT,
    observaciones                   TEXT,
    created_at                      TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at                      TEXT DEFAULT (datetime('now', 'localtime')),
    created_by                      TEXT,
    -- v5.7 (2026-11-26): columnas del Excel oficial "BASE EXPEDIENTES 2026"
    item                            TEXT,
    fecha_reparto                   TEXT,
    tipo_conducta                   TEXT,
    descripcion_tipologia           TEXT,
    responsable_maltrato            TEXT,
    fecha_posible_prescripcion      TEXT,
    prorroga                        TEXT,
    ultima_actuacion                TEXT,
    fecha_ultimo_impulso            TEXT,
    descripcion_cargos              TEXT
);

-- ── ABOGADOS DIGITALES ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS abogados_digitales (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

-- ── EXPEDIENTES DIGITALES ─────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS exp_digitales (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    n_expediente        TEXT,
    anio                INTEGER,
    abogado             TEXT,
    etapa               TEXT,
    queja_inicial       TEXT DEFAULT 'No',
    radicado_auto       TEXT,
    nombre_auto         TEXT,
    fecha_auto          TEXT,
    observaciones       TEXT,
    created_at          TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at          TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS exp_comunicaciones (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_digital_id          INTEGER NOT NULL REFERENCES exp_digitales(id) ON DELETE CASCADE,
    radicado_comunicacion   TEXT,
    dependencia             TEXT,
    fecha_envio             TEXT,
    fecha_seguimiento       TEXT,
    radicado_respuesta      TEXT,
    fecha_respuesta         TEXT,
    responsable             TEXT,
    observaciones           TEXT,
    created_at              TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS exp_revisiones (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exp_digital_id  INTEGER NOT NULL REFERENCES exp_digitales(id) ON DELETE CASCADE,
    fecha_revision  TEXT DEFAULT (datetime('now', 'localtime'))
);

-- ── SALA DE AUDIENCIAS ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS sala_agenda (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha           TEXT NOT NULL,
    franja          TEXT NOT NULL,
    titulo          TEXT,
    descripcion     TEXT,
    estado          TEXT DEFAULT 'Ocupado',
    responsable     TEXT,
    created_at      TEXT DEFAULT (datetime('now', 'localtime'))
);

-- ── CONTROL DE AUTOS DE SUSTANCIACIÓN Y/O TRÁMITES ──────────────────────────
CREATE TABLE IF NOT EXISTS control_autos_sustanciacion (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    expediente          TEXT,
    numero_auto         TEXT,
    fecha_auto          TEXT,
    asunto_auto         TEXT,
    abogado_responsable TEXT,
    observaciones       TEXT,
    created_at          TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at          TEXT DEFAULT (datetime('now', 'localtime')),
    created_by          TEXT
);

-- ── AUTENTICACIÓN Y AUDITORÍA ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS usuarios (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT UNIQUE,
    password_hash   TEXT,
    nombre_completo TEXT NOT NULL,
    rol             TEXT NOT NULL CHECK(rol IN ('admin','jefe','secretario','auxiliar','abogado')),
    activo          INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS sesiones (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    token       TEXT UNIQUE NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    created_at  TEXT DEFAULT (datetime('now', 'localtime')),
    last_seen   TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS permisos_modulo (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    modulo          TEXT NOT NULL,
    puede_escribir  INTEGER DEFAULT 0,
    puede_importar  INTEGER DEFAULT 0,
    UNIQUE(user_id, modulo)
);

CREATE TABLE IF NOT EXISTS logs_actividad (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER,
    nombre_usuario  TEXT NOT NULL,
    rol             TEXT,
    accion          TEXT NOT NULL,
    modulo          TEXT,
    detalle         TEXT,
    ip              TEXT,
    created_at      TEXT DEFAULT (datetime('now', 'localtime'))
);

-- ── SEGUIMIENTO MENSUAL DE EXPEDIENTES ───────────────────────────────────────
CREATE TABLE IF NOT EXISTS seguimiento_mensual (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    expediente_id   INTEGER NOT NULL REFERENCES expedientes(id) ON DELETE CASCADE,
    anio            INTEGER NOT NULL,
    mes             TEXT NOT NULL,
    descripcion     TEXT,
    created_by      TEXT,
    created_at      TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at      TEXT DEFAULT (datetime('now', 'localtime')),
    UNIQUE(expediente_id, anio, mes)
);

-- ── SDQS (Sistema de Quejas y Solicitudes) ───────────────────────────────────
CREATE TABLE IF NOT EXISTS sdqs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    mes                 TEXT NOT NULL,
    fecha_asignacion    TEXT NOT NULL,
    sdqs                TEXT NOT NULL UNIQUE,
    url_sdqs            TEXT,
    fecha_vencimiento   TEXT,
    quejoso             TEXT NOT NULL,
    correo              TEXT,
    tema                TEXT NOT NULL,
    competencia_ocdi    TEXT NOT NULL DEFAULT 'NO',
    bpm                 TEXT,
    responsable         TEXT,
    rad_salida          TEXT,
    url_rad_salida      TEXT,
    fecha_respuesta     TEXT,
    observaciones       TEXT,
    estado_proceso      TEXT,
    hecho_corrupto      TEXT,
    valor_institucional TEXT,
    tipologia           TEXT,
    created_at          TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at          TEXT DEFAULT (datetime('now', 'localtime')),
    created_by          TEXT
);

-- ── CORRESPONDENCIA / LISTA DE REPARTO DE ABOGADOS ───────────────────────────
CREATE TABLE IF NOT EXISTS correspondencia (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    anio                    INTEGER,
    mes                     TEXT,
    fecha_ingreso           TEXT,
    n_radicado              TEXT,
    origen                  TEXT,
    asunto                  TEXT,
    tipo_documento          TEXT,
    responsable             TEXT,
    caso_bmp                TEXT,
    fecha_radicado_salida   TEXT,
    tipo_respuesta          TEXT,
    tramite_salida          TEXT,
    correo_remitente        TEXT,
    sinproc_personeria      TEXT,
    tipo_requerimiento      TEXT,
    termino_dias            INTEGER,
    created_at              TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at              TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS correspondencia_radicados_salida (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    correspondencia_id  INTEGER NOT NULL REFERENCES correspondencia(id) ON DELETE CASCADE,
    radicado            TEXT NOT NULL,
    url                 TEXT,
    created_at          TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS corr_responsables (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS corr_tipos_documento (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS corr_tipos_respuesta (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS corr_tipos_requerimiento (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS personal_oficina (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE,
    activo  INTEGER DEFAULT 1
);


-- ── BIENES MUEBLES OCDI Y PRÉSTAMO DE EQUIPOS ────────────────────────────────
CREATE TABLE IF NOT EXISTS bienes_muebles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    id_placa TEXT,
    numero_placa_fisica TEXT,
    marca TEXT,
    modelo TEXT,
    numero_serial TEXT,
    id_elemento TEXT,
    descripcion_elemento TEXT,
    descripcion_detallada TEXT,
    interno_funcionario TEXT,
    nombre_responsable TEXT,
    numero_ingreso TEXT,
    fecha_ingreso TEXT,
    fecha_servicio TEXT,
    identificacion_funcionario TEXT,
    cantidad_vida_util INTEGER,
    numero_contrato TEXT,
    proveedor TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ── MATRIZ DE SEGUIMIENTO DE ABOGADOS (traza manual de trámites en BPM) ──────
CREATE TABLE IF NOT EXISTS matriz_seguimiento (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    abogado                 TEXT NOT NULL,
    n_expediente            TEXT,
    n_bpm                   TEXT,
    tipo_tramite            TEXT,
    etapa_bpm               TEXT,
    asunto                  TEXT,
    ultima_actuacion        TEXT,
    fecha_ultima_actuacion  TEXT,
    proxima_actuacion       TEXT,
    fecha_limite            TEXT,
    estado                  TEXT DEFAULT 'EN TRÁMITE',
    observaciones           TEXT,
    eliminado_en            TEXT,
    eliminado_por           TEXT,
    created_at              TEXT DEFAULT (datetime('now', 'localtime')),
    updated_at              TEXT DEFAULT (datetime('now', 'localtime')),
    created_by              TEXT
);

CREATE TABLE IF NOT EXISTS prestamos_equipos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bien_id INTEGER REFERENCES bienes_muebles(id) ON DELETE SET NULL,
    equipo_descripcion TEXT NOT NULL,
    funcionario TEXT NOT NULL,
    entregado_por TEXT,
    fecha_prestamo TEXT NOT NULL,
    hora_prestamo TEXT,
    fecha_devolucion_estimada TEXT,
    fecha_devolucion_real TEXT,
    estado TEXT NOT NULL DEFAULT 'Prestado',
    observaciones TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime')),
    created_by TEXT
);

-- ── COMPENSATORIOS FIN DE AÑO (Resolución 2307 de 2026 / modifica 2316 de 2023) ──
-- Ciclo = una instancia del esquema de descanso+compensación (uno por cada
-- fin de año en que la Secretaría emita una resolución similar). Los turnos,
-- sábados habilitados y metas quedan como datos editables por admin/jefe —
-- NO hardcoded — para poder reutilizar el módulo el próximo año sin tocar código.
CREATE TABLE IF NOT EXISTS comp_ciclos (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre              TEXT NOT NULL,
    resolucion          TEXT,
    activo              INTEGER DEFAULT 1,
    meta_horas_turno    REAL NOT NULL DEFAULT 34,
    meta_horas_dic      REAL NOT NULL DEFAULT 3,
    ventana_ini         TEXT,
    ventana_fin         TEXT,
    ventana_dic_ini     TEXT,
    ventana_dic_fin     TEXT,
    fecha_tope_reporte  TEXT,
    created_at          TEXT DEFAULT (datetime('now','localtime')),
    created_by          TEXT
);

CREATE TABLE IF NOT EXISTS comp_turnos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id        INTEGER NOT NULL REFERENCES comp_ciclos(id) ON DELETE CASCADE,
    nombre          TEXT NOT NULL,
    fecha_inicio    TEXT NOT NULL,
    fecha_fin       TEXT NOT NULL,
    orden           INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS comp_sabados (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id    INTEGER NOT NULL REFERENCES comp_ciclos(id) ON DELETE CASCADE,
    fecha       TEXT NOT NULL
);

-- Elección de turno y ajustes por funcionario dentro de un ciclo. Se crea
-- "on demand" (get-or-create) cuando la persona entra por primera vez a
-- "Mis horas" — no se preseedea para no ensuciar el ciclo con gente que
-- nunca participó.
CREATE TABLE IF NOT EXISTS comp_funcionarios (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id                        INTEGER NOT NULL REFERENCES comp_ciclos(id) ON DELETE CASCADE,
    nombre_completo                 TEXT NOT NULL,
    turno_id                        INTEGER REFERENCES comp_turnos(id) ON DELETE SET NULL,
    participa                       INTEGER DEFAULT 1,
    tiene_compensatorios_previos    INTEGER DEFAULT 0,
    ajuste_horas_turno              REAL DEFAULT 0,
    ajuste_horas_dic                REAL DEFAULT 0,
    motivo_ajuste                   TEXT,
    observaciones                   TEXT,
    updated_at                      TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(ciclo_id, nombre_completo)
);

-- Bitácora diaria de horas compensadas (autogestión: cada funcionario
-- registra la suya; admin/jefe pueden registrar/editar la de cualquiera).
CREATE TABLE IF NOT EXISTS comp_registro (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ciclo_id            INTEGER NOT NULL REFERENCES comp_ciclos(id) ON DELETE CASCADE,
    nombre_completo     TEXT NOT NULL,
    fecha               TEXT NOT NULL,
    tipo                TEXT NOT NULL,
    horas               REAL NOT NULL,
    aplica_a            TEXT NOT NULL DEFAULT 'TURNO',
    actividad           TEXT,
    observaciones       TEXT,
    eliminado_en        TEXT,
    eliminado_por       TEXT,
    created_at          TEXT DEFAULT (datetime('now','localtime')),
    updated_at          TEXT DEFAULT (datetime('now','localtime')),
    created_by          TEXT
);
"""

# Índices — ejecutados al final de init_db(), después de que todas las
# migraciones ALTER TABLE hayan corrido. CREATE INDEX IF NOT EXISTS es
# idempotente, no necesita try/except.
INDEXES = """
CREATE INDEX IF NOT EXISTS ix_sesiones_token ON sesiones(token);

CREATE INDEX IF NOT EXISTS ix_expedientes_n_expediente ON expedientes(n_expediente);
CREATE INDEX IF NOT EXISTS ix_expedientes_anio ON expedientes(anio);
CREATE INDEX IF NOT EXISTS ix_expedientes_etapa_actual ON expedientes(etapa_actual);
CREATE INDEX IF NOT EXISTS ix_expedientes_estado_proceso ON expedientes(estado_proceso);

CREATE INDEX IF NOT EXISTS ix_sdqs_fecha_vencimiento ON sdqs(fecha_vencimiento);

CREATE INDEX IF NOT EXISTS ix_correspondencia_n_radicado ON correspondencia(n_radicado);
CREATE INDEX IF NOT EXISTS ix_correspondencia_responsable ON correspondencia(responsable);
CREATE INDEX IF NOT EXISTS ix_correspondencia_anio ON correspondencia(anio);
CREATE INDEX IF NOT EXISTS ix_corr_radicados_salida_corr_id ON correspondencia_radicados_salida(correspondencia_id);

CREATE INDEX IF NOT EXISTS ix_exp_digitales_n_expediente ON exp_digitales(n_expediente);
CREATE INDEX IF NOT EXISTS ix_exp_digitales_anio ON exp_digitales(anio);
CREATE INDEX IF NOT EXISTS ix_exp_comunicaciones_exp_digital_id ON exp_comunicaciones(exp_digital_id);

CREATE INDEX IF NOT EXISTS ix_control_autos_abogado ON control_autos_sustanciacion(abogado_responsable);

CREATE INDEX IF NOT EXISTS ix_sala_agenda_fecha ON sala_agenda(fecha);

CREATE INDEX IF NOT EXISTS ix_logs_actividad_modulo_created ON logs_actividad(modulo, created_at);
CREATE INDEX IF NOT EXISTS ix_logs_actividad_modulo_registro ON logs_actividad(modulo, registro_id);

CREATE INDEX IF NOT EXISTS ix_expedientes_eliminado_en ON expedientes(eliminado_en);
CREATE INDEX IF NOT EXISTS ix_sdqs_eliminado_en ON sdqs(eliminado_en);
CREATE INDEX IF NOT EXISTS ix_correspondencia_eliminado_en ON correspondencia(eliminado_en);
CREATE INDEX IF NOT EXISTS ix_exp_digitales_eliminado_en ON exp_digitales(eliminado_en);
CREATE INDEX IF NOT EXISTS ix_control_autos_eliminado_en ON control_autos_sustanciacion(eliminado_en);

CREATE INDEX IF NOT EXISTS ix_matriz_seguimiento_abogado ON matriz_seguimiento(abogado);
CREATE INDEX IF NOT EXISTS ix_matriz_seguimiento_eliminado_en ON matriz_seguimiento(eliminado_en);
CREATE INDEX IF NOT EXISTS ix_matriz_seguimiento_fecha_limite ON matriz_seguimiento(fecha_limite);

CREATE INDEX IF NOT EXISTS ix_comp_turnos_ciclo ON comp_turnos(ciclo_id);
CREATE INDEX IF NOT EXISTS ix_comp_sabados_ciclo ON comp_sabados(ciclo_id);
CREATE INDEX IF NOT EXISTS ix_comp_funcionarios_ciclo ON comp_funcionarios(ciclo_id);
CREATE INDEX IF NOT EXISTS ix_comp_registro_ciclo_nombre ON comp_registro(ciclo_id, nombre_completo);
CREATE INDEX IF NOT EXISTS ix_comp_registro_eliminado_en ON comp_registro(eliminado_en);
"""


def get_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def get_personal_oficina(conn):
    """Devuelve lista de nombres activos desde la tabla usuarios, ordenados alfabéticamente."""
    return [r[0] for r in conn.execute(
        "SELECT nombre_completo FROM usuarios WHERE activo=1 ORDER BY nombre_completo"
    ).fetchall()]


def init_db():
    conn = get_db()

    # Migración v4: reemplazar tabla expedientes si tiene el schema antiguo
    old_cols = [r[1] for r in conn.execute("PRAGMA table_info(expedientes)").fetchall()]
    if old_cols and "ingreso_siias" in old_cols:
        conn.execute("DROP TABLE IF EXISTS escaneos")
        conn.execute("DROP TABLE IF EXISTS actuaciones")
        conn.execute("DROP TABLE IF EXISTS expedientes")
        conn.commit()

    conn.executescript(SCHEMA)
    # Migraciones: agregar columnas nuevas a tablas existentes
    try:
        conn.execute("ALTER TABLE exp_digitales ADD COLUMN observaciones TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE correspondencia ADD COLUMN correo_remitente TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE correspondencia ADD COLUMN sinproc_personeria TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE correspondencia ADD COLUMN tipo_requerimiento TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE correspondencia ADD COLUMN termino_dias INTEGER")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE correspondencia_radicados_salida ADD COLUMN url TEXT")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE permisos_modulo ADD COLUMN puede_ver INTEGER DEFAULT 1")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE permisos_modulo ADD COLUMN puede_importar INTEGER DEFAULT 0")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE logs_actividad ADD COLUMN registro_id INTEGER")
    except Exception:
        pass

    # Migración v5.7 (2026-11-26): columnas nuevas de Base Expedientes tomadas
    # del Excel oficial "BASE EXPEDIENTES 2026" (ITEM, fecha de reparto, tipo de
    # conducta, descripción de tipologías, responsable del maltrato, fecha posible
    # de prescripción (texto libre), prórroga SI/NO, última actuación procesal,
    # fecha de último impulso y descripción de los cargos formulados).
    for _col in (
        "item", "fecha_reparto", "tipo_conducta", "descripcion_tipologia",
        "responsable_maltrato", "fecha_posible_prescripcion", "prorroga",
        "ultima_actuacion", "fecha_ultimo_impulso", "descripcion_cargos",
    ):
        try:
            conn.execute(f"ALTER TABLE expedientes ADD COLUMN {_col} TEXT")
        except Exception:
            pass

    # Migración: papelera de reciclaje (soft-delete) en los 5 módulos de casos.
    # "Eliminar" pasa a marcar eliminado_en/eliminado_por en vez de borrar la fila;
    # todas las consultas de lista/dashboard/export deben excluir eliminado_en IS NOT NULL.
    for _tabla_papelera in (
        "expedientes", "sdqs", "correspondencia",
        "exp_digitales", "control_autos_sustanciacion",
    ):
        try:
            conn.execute(f"ALTER TABLE {_tabla_papelera} ADD COLUMN eliminado_en TEXT")
        except Exception:
            pass
        try:
            conn.execute(f"ALTER TABLE {_tabla_papelera} ADD COLUMN eliminado_por TEXT")
        except Exception:
            pass
    # Migrar corr_responsables a nombres completos oficiales
    nombres_completos = [
        "ANDRES EDUARDO SANDOVAL MAYORGA",
        "CARLOS ALFONSO PARRA MALAVER",
        "CESAR IVAN RODRIGUEZ DAMIAN",
        "DAVID FELIPE MORALES NOGUERA",
        "JANIK HERNANDO DE LA HOZ RIOS",
        "JOSE DE JESUS BARAJAS SOTELO",
        "LUNA GICELL GUZMAN YATE",
        "LUZ ALBA FARFAN CASALLAS",
        "MABEL GICELLA HURTADO SANCHEZ",
        "MAGDA XIMENA PAREDES LIEVANO",
        "MARA LUCIA UCROS MERLANO",
        "MARTHA PATRICIA AÑEZ MAESTRE",
        "RODOLFO CARRILLO QUINTERO",
        "CARMEN ROSA AVILA ROBLES",
        "TODOS LOS PROFESIONALES",
    ]
    conn.execute("DELETE FROM corr_responsables")
    for nombre in nombres_completos:
        try:
            conn.execute("INSERT INTO corr_responsables (nombre) VALUES (?)", (nombre,))
        except Exception:
            pass
    # Normalizar responsables en registros existentes de correspondencia
    responsables_map = [
        ("ANDRES SANDOVAL",             "ANDRES EDUARDO SANDOVAL MAYORGA"),
        ("ANDRES EDUARDO SANDOVAL",     "ANDRES EDUARDO SANDOVAL MAYORGA"),
        ("CARLOS PARRA",                "CARLOS ALFONSO PARRA MALAVER"),
        ("CARLOS ALFONSO PARRA",        "CARLOS ALFONSO PARRA MALAVER"),
        ("CESAR IVAN",                  "CESAR IVAN RODRIGUEZ DAMIAN"),
        ("CESAR IVAN RODRIGUEZ",        "CESAR IVAN RODRIGUEZ DAMIAN"),
        ("CESAR RODRIGUEZ",             "CESAR IVAN RODRIGUEZ DAMIAN"),
        ("DAVID FELIPE  MORALES",       "DAVID FELIPE MORALES NOGUERA"),
        ("DAVID FELIPE MORALES",        "DAVID FELIPE MORALES NOGUERA"),
        ("DAVID MORALES",               "DAVID FELIPE MORALES NOGUERA"),
        ("DE LA HOZ",                   "JANIK HERNANDO DE LA HOZ RIOS"),
        ("JANIK DE LA HOZ",             "JANIK HERNANDO DE LA HOZ RIOS"),
        ("JANIK HERNANDO DE LA HOZ",    "JANIK HERNANDO DE LA HOZ RIOS"),
        ("JOSE BARAJAS",                "JOSE DE JESUS BARAJAS SOTELO"),
        ("LUNA GUZMAN",                 "LUNA GICELL GUZMAN YATE"),
        ("LUNA GICELL GUZMAN",          "LUNA GICELL GUZMAN YATE"),
        ("LUZ ALBA FARFAN",             "LUZ ALBA FARFAN CASALLAS"),
        ("LUZ FARFAN",                  "LUZ ALBA FARFAN CASALLAS"),
        ("CARMEN AVILA",                "CARMEN ROSA AVILA ROBLES"),
        ("CARMEN ROSA AVILA",           "CARMEN ROSA AVILA ROBLES"),
        ("MABEL HURTADO",               "MABEL GICELLA HURTADO SANCHEZ"),
        ("MABEL GICELLA HURTADO",       "MABEL GICELLA HURTADO SANCHEZ"),
        ("GICELLA HURTADO",             "MABEL GICELLA HURTADO SANCHEZ"),
        ("MABEL GICELA HURTADO SANCHEZ","MABEL GICELLA HURTADO SANCHEZ"),
        ("MAGDA PAREDES",               "MAGDA XIMENA PAREDES LIEVANO"),
        ("MAGDA XIMENA PAREDES",        "MAGDA XIMENA PAREDES LIEVANO"),
        ("MARA UCROS",                  "MARA LUCIA UCROS MERLANO"),
        ("MARA LUCIA UCROS",            "MARA LUCIA UCROS MERLANO"),
        ("MARTHA AÑEZ",                 "MARTHA PATRICIA AÑEZ MAESTRE"),
        ("MARTHA PATRICIA AÑEZ",        "MARTHA PATRICIA AÑEZ MAESTRE"),
        ("RODOLFO CARRILLO",             "RODOLFO CARRILLO QUINTERO"),
        ("TODOS LO PROFESIONALES",      "TODOS LOS PROFESIONALES"),
    ]
    for old, new in responsables_map:
        conn.execute(
            "UPDATE correspondencia SET responsable=? WHERE UPPER(TRIM(responsable))=?",
            (new, old.upper()),
        )

    # Normalizar origen y asunto a mayúsculas en todos los registros históricos
    conn.execute("UPDATE correspondencia SET origen = UPPER(origen) WHERE origen IS NOT NULL AND origen != UPPER(origen)")
    conn.execute("UPDATE correspondencia SET asunto = UPPER(asunto) WHERE asunto IS NOT NULL AND asunto != UPPER(asunto)")

    # Migración: índice único en sdqs.sdqs para deduplicación en importación
    try:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_sdqs_sdqs ON sdqs(sdqs)")
    except Exception:
        pass

    # Migración: índice único en expedientes(n_expediente, anio) — evita duplicar
    # el mismo número de expediente dentro del mismo año (H11). Solo se aplica si
    # no hay duplicados existentes; si los hubiera, queda documentado sin romper el arranque.
    dups_exp = conn.execute("""
        SELECT 1 FROM expedientes WHERE n_expediente IS NOT NULL AND anio IS NOT NULL
        GROUP BY n_expediente, anio HAVING COUNT(*) > 1 LIMIT 1
    """).fetchone()
    if not dups_exp:
        try:
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_expedientes_n_anio ON expedientes(n_expediente, anio)")
        except Exception:
            pass
    # Migración sdqs v2: renombrar fecha_radicado → fecha_asignacion, agregar fecha_vencimiento
    sdqs_cols = [r[1] for r in conn.execute("PRAGMA table_info(sdqs)").fetchall()]
    if "fecha_radicado" in sdqs_cols:
        try:
            conn.execute("ALTER TABLE sdqs RENAME COLUMN fecha_radicado TO fecha_asignacion")
        except Exception:
            pass
    if "fecha_vencimiento" not in sdqs_cols:
        try:
            conn.execute("ALTER TABLE sdqs ADD COLUMN fecha_vencimiento TEXT")
        except Exception:
            pass
    if "url_rad_salida" not in sdqs_cols:
        try:
            conn.execute("ALTER TABLE sdqs ADD COLUMN url_rad_salida TEXT")
        except Exception:
            pass
    if "url_sdqs" not in sdqs_cols:
        try:
            conn.execute("ALTER TABLE sdqs ADD COLUMN url_sdqs TEXT")
        except Exception:
            pass

    # Migración: tipo de contrato por abogado
    try:
        conn.execute("ALTER TABLE usuarios ADD COLUMN tipo_contrato TEXT")
    except Exception:
        pass

    # Migración LN-016 Fase 2: bloqueo temporal por intentos fallidos de login
    try:
        conn.execute("ALTER TABLE usuarios ADD COLUMN intentos_fallidos INTEGER DEFAULT 0")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE usuarios ADD COLUMN bloqueado_hasta TEXT")
    except Exception:
        pass
    _abogados_planta = [
        "DAVID FELIPE MORALES NOGUERA",
        "JANIK HERNANDO DE LA HOZ RIOS",
        "MABEL GICELLA HURTADO SANCHEZ",
        "RODOLFO CARRILLO QUINTERO",
        "LUZ ALBA FARFAN CASALLAS",
    ]
    _abogados_contratista = [
        "CARLOS ALFONSO PARRA MALAVER",
        "CESAR IVAN RODRIGUEZ DAMIAN",
        "MARA LUCIA UCROS MERLANO",
        "CARMEN ROSA AVILA ROBLES",
    ]
    for nombre in _abogados_planta:
        conn.execute(
            "UPDATE usuarios SET tipo_contrato='planta' WHERE nombre_completo=? AND tipo_contrato IS NULL",
            (nombre,),
        )
    for nombre in _abogados_contratista:
        conn.execute(
            "UPDATE usuarios SET tipo_contrato='contratista' WHERE nombre_completo=? AND tipo_contrato IS NULL",
            (nombre,),
        )

    for nombre in ["RADICADO", "CORREO ELECTRONICO", "SDQS"]:
        try:
            conn.execute("INSERT INTO corr_tipos_documento (nombre) VALUES (?)", (nombre,))
        except Exception:
            pass

    # Seed corr_tipos_respuesta (solo si está vacía)
    if conn.execute("SELECT COUNT(*) FROM corr_tipos_respuesta").fetchone()[0] == 0:
        for nombre in [
            "RESPUESTA", "TRASLADO", "ANEXO EXPEDIENTE", "ANEXO AL EXPEDIENTE",
            "DEVOLUCION", "INFORMATIVO", "REUNION", "APERTURA EXPEDIENTE",
            "AUTO INHIBITORIO", "ANTECEDENTES", "RESPUESTA CORREO ELECTRONICO",
        ]:
            try:
                conn.execute("INSERT INTO corr_tipos_respuesta (nombre) VALUES (?)", (nombre,))
            except Exception:
                pass

    # Seed corr_tipos_requerimiento (solo si está vacía)
    if conn.execute("SELECT COUNT(*) FROM corr_tipos_requerimiento").fetchone()[0] == 0:
        for nombre in [
            "DERECHO DE PETICION", "TUTELA", "PROPOSICION DEL CONSEJO",
            "REQUERIMIENTO ENTES DE CONTROL", "COMUNICACION INTERNA", "COMUNICACION EXTERNA",
        ]:
            try:
                conn.execute("INSERT INTO corr_tipos_requerimiento (nombre) VALUES (?)", (nombre,))
            except Exception:
                pass

    # Seed personal_oficina (solo si está vacía)
    if conn.execute("SELECT COUNT(*) FROM personal_oficina").fetchone()[0] == 0:
        for nombre in [
            "ANDRES EDUARDO SANDOVAL MAYORGA",
            "CARLOS ALFONSO PARRA MALAVER",
            "CESAR IVAN RODRIGUEZ DAMIAN",
            "DAVID FELIPE MORALES NOGUERA",
            "JANIK HERNANDO DE LA HOZ RIOS",
            "JOSE DE JESUS BARAJAS SOTELO",
            "LUNA GICELL GUZMAN YATE",
            "MABEL GICELLA HURTADO SANCHEZ",
            "MAGDA XIMENA PAREDES LIEVANO",
            "MARA LUCIA UCROS MERLANO",
            "MARTHA PATRICIA AÑEZ MAESTRE",
            "RODOLFO CARRILLO QUINTERO",
        ]:
            try:
                conn.execute("INSERT INTO personal_oficina (nombre, activo) VALUES (?, 1)", (nombre,))
            except Exception:
                pass

    # Migración: permisos por defecto del módulo "equipos" para usuarios ya
    # existentes (creados antes de que este módulo existiera). admin/jefe no
    # necesitan fila (bypasean permisos_modulo). secretario/auxiliar quedan
    # con escritura habilitada por defecto, igual que el resto de módulos.
    for u in conn.execute("SELECT id, rol FROM usuarios").fetchall():
        if u["rol"] in ("admin", "jefe"):
            continue
        ya_existe = conn.execute(
            "SELECT 1 FROM permisos_modulo WHERE user_id=? AND modulo='equipos'", (u["id"],)
        ).fetchone()
        if not ya_existe:
            escribir = 1 if u["rol"] in ("secretario", "auxiliar") else 0
            conn.execute(
                "INSERT INTO permisos_modulo (user_id, modulo, puede_escribir, puede_ver) VALUES (?,?,?,1)",
                (u["id"], "equipos", escribir),
            )

    # Migración: permisos por defecto del módulo "matriz" (Matriz de Seguimiento)
    # para usuarios ya existentes. A diferencia de los demás módulos, aquí son
    # los ABOGADOS quienes tienen escritura por defecto (es su bitácora manual
    # de trámites en BPM); secretario/auxiliar quedan solo con visibilidad
    # (supervisión), ajustable luego desde el panel de admin.
    for u in conn.execute("SELECT id, rol FROM usuarios").fetchall():
        if u["rol"] in ("admin", "jefe"):
            continue
        ya_existe = conn.execute(
            "SELECT 1 FROM permisos_modulo WHERE user_id=? AND modulo='matriz'", (u["id"],)
        ).fetchone()
        if not ya_existe:
            escribir = 1 if u["rol"] == "abogado" else 0
            conn.execute(
                "INSERT INTO permisos_modulo (user_id, modulo, puede_escribir, puede_ver) VALUES (?,?,?,1)",
                (u["id"], "matriz", escribir),
            )

    # Migración: permisos por defecto del módulo "compensatorios" (Control de
    # Compensatorios Fin de Año) para usuarios ya existentes. A diferencia de
    # todos los demás módulos, TODOS los roles no-superusuario (secretario,
    # auxiliar Y abogado) tienen escritura por defecto — es autogestión: cada
    # funcionario registra sus propias horas compensadas.
    for u in conn.execute("SELECT id, rol FROM usuarios").fetchall():
        if u["rol"] in ("admin", "jefe"):
            continue
        ya_existe = conn.execute(
            "SELECT 1 FROM permisos_modulo WHERE user_id=? AND modulo='compensatorios'", (u["id"],)
        ).fetchone()
        if not ya_existe:
            conn.execute(
                "INSERT INTO permisos_modulo (user_id, modulo, puede_escribir, puede_ver) VALUES (?,?,1,1)",
                (u["id"], "compensatorios"),
            )

    # Seed del ciclo "Fin de año 2026-2027" (Resolución 2307 de 2026) — solo
    # si no existe todavía ningún ciclo. Los 3 turnos y los 6 sábados quedan
    # cargados tal como los define la resolución, pero son editables desde
    # /compensatorios/ciclo por admin/jefe (p.ej. para el ciclo 2027-2028).
    if conn.execute("SELECT COUNT(*) FROM comp_ciclos").fetchone()[0] == 0:
        cur = conn.execute(
            """INSERT INTO comp_ciclos
               (nombre, resolucion, activo, meta_horas_turno, meta_horas_dic,
                ventana_ini, ventana_fin, ventana_dic_ini, ventana_dic_fin, fecha_tope_reporte)
               VALUES (?,?,1,?,?,?,?,?,?,?)""",
            ("Fin de año 2026-2027", "Resolución 2307 de 2026 (modifica Resolución 2316 de 2023)",
             34, 3, "2026-09-17", "2026-11-05", "2026-11-06", "2026-11-10", "2026-11-13"),
        )
        ciclo_id = cur.lastrowid
        for nombre, ini, fin, orden in [
            ("Turno 1", "2026-12-21", "2026-12-24", 1),
            ("Turno 2", "2026-12-28", "2026-12-31", 2),
            ("Turno 3", "2027-01-04", "2027-01-07", 3),
        ]:
            conn.execute(
                "INSERT INTO comp_turnos (ciclo_id, nombre, fecha_inicio, fecha_fin, orden) VALUES (?,?,?,?,?)",
                (ciclo_id, nombre, ini, fin, orden),
            )
        for fecha in ["2026-09-19", "2026-09-26", "2026-10-03", "2026-10-10", "2026-10-17", "2026-10-24"]:
            conn.execute("INSERT INTO comp_sabados (ciclo_id, fecha) VALUES (?,?)", (ciclo_id, fecha))

    # Seed inicial de usuarios (solo si la tabla está vacía)
    if conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0] == 0:
        _seed_usuarios(conn)

    # Datos demo (solo si la tabla de expedientes está vacía)
    if conn.execute("SELECT COUNT(*) FROM expedientes").fetchone()[0] == 0:
        _seed_expedientes_demo(conn)

    conn.executescript(INDEXES)

    conn.commit()
    conn.close()


def _seed_usuarios(conn):
    """Crea los usuarios iniciales del sistema con contraseñas hasheadas.

    Las contraseñas de arranque NUNCA se hardcodean en el código fuente
    (SDS-TIC-LN-016 §5.4.2.c): se leen de variables de entorno y, si faltan,
    se genera una contraseña aleatoria fuerte que se imprime una sola vez en
    consola para que el operador la guarde y la cambie desde /admin/usuarios.
    """
    import os
    import secrets
    from app.auth_utils import hash_password, MODULOS_SISTEMA

    _generadas: dict[str, str] = {}

    def _pwd_inicial(env_var: str, username: str) -> str:
        pwd = os.environ.get(env_var)
        if pwd:
            return pwd
        pwd = secrets.token_urlsafe(12)
        _generadas[username] = pwd
        print(
            f"[SEED] {env_var} no está definida en el entorno. "
            f"Se generó una contraseña temporal para este usuario: {pwd} "
            f"— cámbiala de inmediato desde /admin/usuarios."
        )
        return pwd

    # (username, password_plaintext, nombre_completo, rol)
    usuarios_credencial = [
        ("Admin",           _pwd_inicial("OCDI_SEED_PWD_ADMIN", "Admin"),                     "JOSE DE JESUS BARAJAS SOTELO",    "admin"),
        ("JefeOficinaOcdi", _pwd_inicial("OCDI_SEED_PWD_JEFE", "JefeOficinaOcdi"),             "MARTHA PATRICIA AÑEZ MAESTRE",    "jefe"),
        ("Secretario1",     _pwd_inicial("OCDI_SEED_PWD_SECRETARIO1", "Secretario1"),         "ANDRES EDUARDO SANDOVAL MAYORGA", "secretario"),
        ("Secretario2",     _pwd_inicial("OCDI_SEED_PWD_SECRETARIO2", "Secretario2"),         "MAGDA XIMENA PAREDES LIEVANO",    "secretario"),
        ("AuxSecretario",   _pwd_inicial("OCDI_SEED_PWD_AUXSECRETARIO", "AuxSecretario"),     "LUNA GICELL GUZMAN YATE",         "auxiliar"),
    ]

    # Si alguna contraseña se generó automáticamente (no vino de env var), se
    # persiste también en un archivo local — igual que backup_password.key en
    # backup_diario.py — para que no se pierda si se cierra la consola antes
    # de copiarla. Fuera de git (toda la carpeta data/ está en .gitignore).
    if _generadas:
        archivo = Path(__file__).parent.parent / "data" / "seed_passwords_iniciales.txt"
        archivo.parent.mkdir(parents=True, exist_ok=True)
        with open(archivo, "w", encoding="utf-8") as f:
            f.write(
                "Contraseñas iniciales generadas automáticamente al primer arranque.\n"
                "Cámbialas desde /admin/usuarios y luego borra este archivo.\n\n"
            )
            for username, pwd in _generadas.items():
                f.write(f"{username}: {pwd}\n")
        print(f"[SEED] Contraseñas generadas también guardadas en: {archivo}")
    # Abogados (sin contraseña, solo seleccionan su nombre)
    abogados = [
        "CARLOS ALFONSO PARRA MALAVER",
        "CARMEN ROSA AVILA ROBLES",
        "CESAR IVAN RODRIGUEZ DAMIAN",
        "DAVID FELIPE MORALES NOGUERA",
        "JANIK HERNANDO DE LA HOZ RIOS",
        "LUZ ALBA FARFAN CASALLAS",
        "MABEL GICELLA HURTADO SANCHEZ",
        "MARA LUCIA UCROS MERLANO",
        "RODOLFO CARRILLO QUINTERO",
    ]

    modulos = [m for m, _ in MODULOS_SISTEMA]

    for username, pwd, nombre, rol in usuarios_credencial:
        cur = conn.execute(
            "INSERT INTO usuarios (username, password_hash, nombre_completo, rol) VALUES (?,?,?,?)",
            (username, hash_password(pwd), nombre, rol),
        )
        uid = cur.lastrowid
        # admin y jefe no necesitan filas de permisos (bypasean la verificación)
        if rol not in ("admin", "jefe"):
            for modulo in modulos:
                # "matriz" (Matriz de Seguimiento): es la bitácora manual del
                # abogado, secretario/auxiliar solo la supervisan sin editarla.
                # "compensatorios": autogestión de TODOS los roles (cada uno
                # registra sus propias horas), no solo abogados.
                escribir = 0 if modulo == "matriz" else 1
                conn.execute(
                    "INSERT INTO permisos_modulo (user_id, modulo, puede_escribir, puede_ver) VALUES (?,?,?,1)",
                    (uid, modulo, escribir),
                )

    for nombre in abogados:
        cur = conn.execute(
            "INSERT INTO usuarios (username, password_hash, nombre_completo, rol) VALUES (?,?,?,?)",
            (None, None, nombre, "abogado"),
        )
        uid = cur.lastrowid
        for modulo in modulos:
            # Los abogados sí tienen escritura por defecto en su propia matriz
            # y en su propia bitácora de compensatorios.
            escribir = 1 if modulo in ("matriz", "compensatorios") else 0
            conn.execute(
                "INSERT INTO permisos_modulo (user_id, modulo, puede_escribir, puede_ver) VALUES (?,?,?,1)",
                (uid, modulo, escribir),
            )


def _seed_expedientes_demo(conn):
    """Inserta 3 expedientes de ejemplo para mostrar el formato de datos."""
    registros = [
        {
            "n_expediente": "001",
            "anio": 2024,
            "mes": "ENERO",
            "medio_ingreso": "RADICADO",
            "n_radicado": "2024-001-SDS",
            "fecha_radicado": "2024-01-15",
            "abogado_asignado": "MABEL GICELLA HURTADO SANCHEZ",
            "impedimento": "NO",
            "tipo_expediente": "DISCIPLINARIO",
            "nombre_investigado": "JUAN CARLOS PÉREZ LÓPEZ",
            "cedula": "12345678",
            "perfil_investigado": "SERVIDOR PÚBLICO",
            "area_origen_investigado": "SECRETARÍA DE SALUD",
            "entidad_origen": "SECRETARÍA DE SALUD DISTRITAL",
            "quejoso": "ANÓNIMO",
            "asunto": "INCUMPLIMIENTO DE FUNCIONES Y RESPONSABILIDADES EN EL CARGO DE ENFERMERO JEFE",
            "tipologia": "INCUMPLIMIENTO DE DEBERES",
            "relacionado_siniestro": "NO",
            "relacionado_maltrato": "NO",
            "relacionado_corrupcion": "NO",
            "valores_institucionales": "RESPONSABILIDAD",
            "fecha_hechos_obs": "2023-11-20",
            "fecha_hechos": "2023-11-20",
            "fecha_apertura_expediente": "2024-01-15",
            "numero_auto_apertura_ind": "AUTO-001-2024",
            "fecha_auto_apertura_ind": "2024-01-15",
            "etapa_actual": "INDAGACIÓN PREVIA",
            "estado_proceso": "ABIERTO",
            "observaciones": "Expediente de ejemplo — indagación en curso.",
            "created_by": "SISTEMA",
        },
        {
            "n_expediente": "002",
            "anio": 2024,
            "mes": "MARZO",
            "medio_ingreso": "CORREO ELECTRÓNICO",
            "n_radicado": "2024-025-SDS",
            "fecha_radicado": "2024-03-10",
            "abogado_asignado": "CARLOS ALFONSO PARRA MALAVER",
            "impedimento": "NO",
            "tipo_expediente": "DISCIPLINARIO",
            "nombre_investigado": "MARÍA ELENA GARCÍA RODRÍGUEZ",
            "cedula": "87654321",
            "perfil_investigado": "SERVIDOR PÚBLICO",
            "area_origen_investigado": "HOSPITAL SANTA CLARA",
            "entidad_origen": "HOSPITAL SANTA CLARA E.S.E.",
            "quejoso": "PEDRO RUIZ MARTÍNEZ",
            "asunto": "TRATO INDEBIDO Y MALTRATO A USUARIOS DEL SERVICIO DE URGENCIAS",
            "tipologia": "MALTRATO",
            "relacionado_siniestro": "NO",
            "relacionado_maltrato": "SI",
            "relacionado_corrupcion": "NO",
            "valores_institucionales": "RESPETO",
            "fecha_hechos_obs": "2024-02-15",
            "fecha_hechos": "2024-02-15",
            "fecha_apertura_expediente": "2024-03-10",
            "numero_auto_apertura_ind": "AUTO-025-2024",
            "fecha_auto_apertura_ind": "2024-03-10",
            "fecha_ultima_act_indagacion": "2024-05-20",
            "numero_auto_ultima_act_ind": "AUTO-025-A-2024",
            "fecha_apertura_investigacion": "2024-06-01",
            "numero_auto_apertura_inv": "AUTO-025-INV-2024",
            "etapa_actual": "INVESTIGACIÓN DISCIPLINARIA",
            "estado_proceso": "ABIERTO",
            "observaciones": "Expediente de ejemplo — investigación abierta por maltrato.",
            "created_by": "SISTEMA",
        },
        {
            "n_expediente": "003",
            "anio": 2023,
            "mes": "JULIO",
            "medio_ingreso": "SDQS",
            "n_radicado": "2023-089-SDS",
            "fecha_radicado": "2023-07-05",
            "abogado_asignado": "DAVID FELIPE MORALES NOGUERA",
            "impedimento": "NO",
            "tipo_expediente": "DISCIPLINARIO",
            "nombre_investigado": "CARLOS AUGUSTO MÉNDEZ TORRES",
            "cedula": "11223344",
            "perfil_investigado": "CONTRATISTA",
            "area_origen_investigado": "SUBSECRETARÍA ADMINISTRATIVA",
            "entidad_origen": "SECRETARÍA DE SALUD DISTRITAL",
            "quejoso": "AUDITORÍA INTERNA",
            "asunto": "IRREGULARIDADES EN CONTRATACIÓN Y POSIBLE CORRUPCIÓN EN PROCESO DE SELECCIÓN DE PROVEEDORES",
            "tipologia": "CORRUPCIÓN",
            "relacionado_siniestro": "NO",
            "relacionado_maltrato": "NO",
            "relacionado_corrupcion": "SI",
            "valores_institucionales": "TRANSPARENCIA, INTEGRIDAD",
            "fecha_hechos_obs": "2023-05-10",
            "fecha_hechos": "2023-05-10",
            "fecha_apertura_expediente": "2023-07-05",
            "numero_auto_apertura_ind": "AUTO-089-2023",
            "fecha_auto_apertura_ind": "2023-07-05",
            "fecha_ultima_act_indagacion": "2023-09-15",
            "numero_auto_ultima_act_ind": "AUTO-089-A-2023",
            "fecha_apertura_investigacion": "2023-10-01",
            "numero_auto_apertura_inv": "AUTO-089-INV-2023",
            "fecha_ultima_act_investigacion": "2024-01-20",
            "numero_auto_ultima_act_inv": "AUTO-089-INV-A-2023",
            "fecha_auto_archivo": "2024-02-01",
            "numero_auto_archivo": "AUTO-089-ARCH-2024",
            "etapa_actual": "ARCHIVO",
            "estado_proceso": "AUTO DE ARCHIVO",
            "observaciones": "Expediente de ejemplo — archivado por prescripción de la acción disciplinaria.",
            "created_by": "SISTEMA",
        },
    ]

    campos = [
        "n_expediente", "anio", "mes", "medio_ingreso", "n_radicado", "fecha_radicado",
        "abogado_asignado", "impedimento", "tipo_expediente", "nombre_investigado", "cedula",
        "perfil_investigado", "area_origen_investigado", "entidad_origen", "quejoso", "asunto",
        "tipologia", "relacionado_siniestro", "relacionado_maltrato", "relacionado_corrupcion",
        "valores_institucionales", "fecha_hechos_obs", "fecha_hechos", "fecha_apertura_expediente",
        "numero_auto_apertura_ind", "fecha_auto_apertura_ind", "fecha_ultima_act_indagacion",
        "numero_auto_ultima_act_ind", "fecha_apertura_investigacion", "numero_auto_apertura_inv",
        "fecha_ultima_act_investigacion", "numero_auto_ultima_act_inv",
        "fecha_auto_archivo", "numero_auto_archivo",
        "etapa_actual", "estado_proceso", "observaciones", "created_by",
    ]
    placeholders = ", ".join("?" * len(campos))
    cols = ", ".join(campos)
    sql = f"INSERT INTO expedientes ({cols}) VALUES ({placeholders})"
    for r in registros:
        vals = [r.get(c) for c in campos]
        conn.execute(sql, vals)


def calcular_alerta(fecha_vencimiento: str | None) -> dict:
    """Retorna días hábiles restantes (calendario colombiano) y clase CSS de
    alerta para una fecha de vencimiento. El conteo no incluye hoy — arranca
    el día hábil siguiente."""
    if not fecha_vencimiento:
        return {"dias": None, "clase": "sin-plazo", "texto": "Sin plazo"}
    try:
        fv = date.fromisoformat(fecha_vencimiento)
        dias = _dias_habiles_diff(date.today(), fv)
        if dias < 0:
            return {"dias": dias, "clase": "vencido", "texto": f"Vencido hace {abs(dias)} días hábiles"}
        elif dias <= 30:
            return {"dias": dias, "clase": "proximo", "texto": f"Vence en {dias} días hábiles"}
        else:
            return {"dias": dias, "clase": "vigente", "texto": f"{dias} días hábiles restantes"}
    except (ValueError, TypeError):
        return {"dias": None, "clase": "sin-plazo", "texto": "Sin plazo"}


def row_to_dict(row) -> dict:
    if row is None:
        return {}
    return dict(row)
