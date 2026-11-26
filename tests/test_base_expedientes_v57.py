"""
Base Expedientes v5.7 (2026-11-26) — formato del Excel oficial "BASE
EXPEDIENTES 2026": fechas en texto libre, semáforos por etapa, importador por
encabezados y round-trip exportar → importar.

Todo con datos sintéticos (nombres ficticios) — SDS-TIC-LN-016 §5.4.3.a.
"""
import io
from datetime import date, datetime, timedelta

import openpyxl

from app.fechas_libres import interpretar_fecha_libre
from app.routers.expedientes import (
    _enriquecer, _add_months, _add_years, alertas_activas, calcular_prescripcion,
    COLUMNAS_EXCEL, importar_libro_expedientes,
)


# ── Fechas en texto libre ─────────────────────────────────────────────────────

def test_fecha_libre_exacta_en_espanol():
    assert interpretar_fecha_libre("18 DE AGOSTO DEL 2031") == (date(2031, 8, 18), True)
    assert interpretar_fecha_libre("ENERO 28 DE 2023") == (date(2023, 1, 28), True)
    assert interpretar_fecha_libre("27/06/2030") == (date(2030, 6, 27), True)
    assert interpretar_fecha_libre("2025-04-04") == (date(2025, 4, 4), True)


def test_fecha_libre_aproximada_toma_inicio_del_periodo():
    assert interpretar_fecha_libre("AÑO 2023") == (date(2023, 1, 1), False)
    assert interpretar_fecha_libre("marzo de 2029") == (date(2029, 3, 1), False)
    assert interpretar_fecha_libre("2031") == (date(2031, 1, 1), False)


def test_fecha_libre_rangos_primera_o_ultima():
    assert interpretar_fecha_libre("2022-2023", "primera")[0] == date(2022, 1, 1)
    assert interpretar_fecha_libre("2022-2023", "ultima")[0] == date(2023, 1, 1)
    assert interpretar_fecha_libre("6, 11, 13 y 18 de marzo de 2026", "ultima") == (date(2026, 3, 18), True)


def test_fecha_libre_texto_sin_fecha():
    assert interpretar_fecha_libre("SON VARIAS LAS CONDUCTAS") == (None, False)
    assert interpretar_fecha_libre("POR DETERMINAR") == (None, False)
    assert interpretar_fecha_libre(None) == (None, False)


# ── Prescripción ──────────────────────────────────────────────────────────────

def test_prescripcion_manda_la_fecha_registrada_por_el_abogado():
    p = calcular_prescripcion("18/08/2031", "2020", "CONDUCTA INSTANTÁNEA")
    assert p["fecha"] == "2031-08-18" and p["exacta"] is True
    assert "registrada" in p["fuente"]


def test_prescripcion_sin_fecha_registrada_usa_hechos_mas_5_anios():
    p = calcular_prescripcion(None, "15/03/2024", "CONDUCTA INSTANTÁNEA")
    assert p["fecha"] == _add_years(date(2024, 3, 15), 5).isoformat()


def test_prescripcion_conducta_continuada_cuenta_desde_el_ultimo_hecho():
    inst = calcular_prescripcion(None, "2022-2024", "CONDUCTA INSTANTÁNEA")
    cont = calcular_prescripcion(None, "2022-2024", "CONDUCTA PERMANENTE O CONTINUADA")
    assert inst["fecha"] == "2027-01-01"
    assert cont["fecha"] == "2029-01-01"


def test_prescripcion_aproximada_se_marca_en_el_semaforo():
    anio = date.today().year + 3
    out = _enriquecer({"fecha_posible_prescripcion": str(anio), "estado_proceso": "ABIERTO"})
    assert out["alerta_prescripcion"]["clase"] == "vigente"
    assert out["alerta_prescripcion"].get("aprox") is True
    assert out["alerta_prescripcion"]["texto"].startswith("≈")


# ── Semáforos por etapa ───────────────────────────────────────────────────────

def _hace(dias):
    return (date.today() - timedelta(days=dias)).isoformat()


def test_indagacion_solo_alerta_mientras_esta_en_indagacion():
    base = {"fecha_auto_apertura_ind": _hace(400), "estado_proceso": "ABIERTO"}
    en_ip = _enriquecer(dict(base, etapa_actual="INDAGACION PREVIA"))
    assert en_ip["alerta_ind"]["clase"] == "vencido"
    en_id = _enriquecer(dict(base, etapa_actual="INVESTIGACION DISCIPLINARIA",
                             fecha_apertura_investigacion=_hace(10)))
    assert en_id["alerta_ind"]["dias"] is None
    assert en_id["alerta_ind"]["texto"] == "Etapa superada"
    assert en_id["alerta_inv"]["clase"] in ("vigente", "proximo")


def test_prorroga_reemplaza_el_vencimiento_de_investigacion():
    exp = {"etapa_actual": "INVESTIGACION DISCIPLINARIA", "estado_proceso": "ABIERTO",
           "fecha_apertura_investigacion": _hace(300), "fecha_prorroga": _hace(5)}
    out = _enriquecer(exp)
    assert out["alerta_inv"]["dias"] is None
    assert out["fecha_vencimiento_prorroga"] == _add_months(date.fromisoformat(_hace(5)), 6).isoformat()
    assert out["alerta_prorroga"]["dias"] is not None


def test_prorroga_respeta_tiempo_en_meses():
    exp = {"etapa_actual": "INVESTIGACION DISCIPLINARIA", "fecha_prorroga": "2026-01-10", "tiempo_prorroga": "3"}
    assert _enriquecer(exp)["fecha_vencimiento_prorroga"] == "2026-04-10"


def test_trasladado_y_archivo_cierran_todos_los_semaforos():
    for estado in ("TRASLADADO - PERSONERIA", "AUTO DE ARCHIVO", "ACUMULADO"):
        out = _enriquecer({"estado_proceso": estado, "etapa_actual": "INDAGACION PREVIA",
                           "fecha_auto_apertura_ind": _hace(400), "fecha_posible_prescripcion": "2020"})
        assert all(a["dias"] is None for a in alertas_activas(out)), estado


# ── Importador (formato oficial) ──────────────────────────────────────────────

ENCABEZADOS_OFICIALES = [
    "N. Expediente", "AÑO", "ITEM", "MES", "TIPO DE EXPEDIENTE", "CANAL DE INGRESO DE  PROCESO",
    "N. RADICADO COMUNICACIÓN INICIAL", "FECHA RADICADO COMUNICACIÓN", "FECHA DE REPARTO",
    "CONDUCTA INSTANTANEA/CONDUCTA PERMANENTE O CONTINUADA/ CONDUCTA OMISIVA",
    "NOMBRE ABOGADO RESPONSABLE", "ENTIDAD REMITENTE", "QUEJOSO Y /O INFORMANTE",
    "Descripción clara y detallada de los hechos", "IMPEDIMENTO", "ETAPA PROCESAL ACTUAL",
    "FECHA DE APERTURA INDAGACION PREVIA", "NUMERO DE  AUTO DE APERTURA INDAGACION PREVIA",
    "FECHA DE VENCIMIENTO INDAGACION PREVIA", "FECHA DE LOS HECHOS ", "FECHA POSIBLE PRESCRIPCION",
    "PRORROGA SI/NO", "FECHA DE PRORROGA  (DD/MM/AA=", "FECHA AUTO ARCHIVO", "ESTADO FINAL DEL PROCESO",
]


def _libro_oficial(filas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Hoja1"
    ws.append(ENCABEZADOS_OFICIALES)
    for f in filas:
        ws.append(f)
    return wb


def _fila(n, anio, **kw):
    base = {
        "N. Expediente": n, "AÑO": anio, "ITEM": f"{n:03d}-{anio}", "MES": "ENERO",
        "TIPO DE EXPEDIENTE": "FISICO", "CANAL DE INGRESO DE  PROCESO": "OFICIO",
        "N. RADICADO COMUNICACIÓN INICIAL": 123456, "FECHA RADICADO COMUNICACIÓN": datetime(anio, 1, 10),
        "FECHA DE REPARTO": None,
        "CONDUCTA INSTANTANEA/CONDUCTA PERMANENTE O CONTINUADA/ CONDUCTA OMISIVA": "Conducta Permanente o continuda",
        "NOMBRE ABOGADO RESPONSABLE": "JANIK DE LA HOZ ", "ENTIDAD REMITENTE": "PERSONA PARTICULAR",
        "QUEJOSO Y /O INFORMANTE": "QUEJOSO FICTICIO", "Descripción clara y detallada de los hechos": "HECHOS DE PRUEBA",
        "IMPEDIMENTO": "NO", "ETAPA PROCESAL ACTUAL": "INDAGACION PREVIA",
        "FECHA DE APERTURA INDAGACION PREVIA": datetime(anio, 1, 20),
        "NUMERO DE  AUTO DE APERTURA INDAGACION PREVIA": "SIN NUMERO DE AUTO",
        "FECHA DE VENCIMIENTO INDAGACION PREVIA": datetime(anio, 7, 19),
        "FECHA DE LOS HECHOS ": "AÑO 2023", "FECHA POSIBLE PRESCRIPCION": 2028,
        "PRORROGA SI/NO": "N/A", "FECHA DE PRORROGA  (DD/MM/AA=": "N/A",
        "FECHA AUTO ARCHIVO": None, "ESTADO FINAL DEL PROCESO": "ABIERTO",
    }
    base.update(kw)
    return [base[h] for h in ENCABEZADOS_OFICIALES]


def test_importa_excel_oficial_hoja1_y_normaliza(db_temporal):
    from app.database import init_db, get_db
    init_db()
    wb = _libro_oficial([
        _fila(1, 2026),
        _fila(2, 2026, **{"FECHA POSIBLE PRESCRIPCION": datetime(1930, 6, 27),
                          "FECHA AUTO ARCHIVO": "DEVUELTO DE LA PROCURADURIA"}),
        _fila(3, 2026, **{"FECHA POSIBLE PRESCRIPCION": "203O", "PRORROGA SI/NO": "Si",
                          "FECHA DE PRORROGA  (DD/MM/AA=": datetime(2026, 3, 1)}),
    ])
    conn = get_db()
    res = importar_libro_expedientes(conn, wb)
    conn.commit()
    assert res["hoja"] == "Hoja1"
    assert res["insertados"] == 3
    assert len(res["correcciones"]) == 2      # 1930→2030 y '203O'→'2030'
    rows = {r["n_expediente"]: dict(r) for r in conn.execute(
        "SELECT * FROM expedientes WHERE anio = 2026 AND item LIKE '%-2026'")}
    conn.close()

    r1, r2, r3 = rows["1"], rows["2"], rows["3"]
    assert r1["abogado_asignado"] == "JANIK HERNANDO DE LA HOZ RIOS"
    assert r1["tipo_conducta"] == "CONDUCTA PERMANENTE O CONTINUADA"
    assert r1["fecha_radicado"] == "2026-01-10"
    assert r1["fecha_hechos_obs"] == "AÑO 2023"            # texto libre, tal cual
    assert r1["fecha_posible_prescripcion"] == "2028"
    assert r1["n_radicado"] == "123456"
    assert r1["fecha_prorroga"] is None                    # 'N/A' en columna de fecha = vacío
    assert r1["prorroga"] == "N/A"                          # opción válida de la lista
    assert r1["numero_auto_apertura_ind"] == "SIN NUMERO DE AUTO"
    assert r2["fecha_posible_prescripcion"] == "27/06/2030"
    assert r2["fecha_auto_archivo"] is None
    assert "DEVUELTO DE LA PROCURADURIA" in (r2["observaciones"] or "")   # no se pierde
    assert r3["fecha_posible_prescripcion"] == "2030"
    assert r3["prorroga"] == "SI" and r3["fecha_prorroga"] == "2026-03-01"


def test_reimportar_conserva_columnas_que_el_excel_no_trae(db_temporal):
    from app.database import init_db, get_db
    init_db()
    conn = get_db()
    importar_libro_expedientes(conn, _libro_oficial([_fila(7, 2025)]))
    conn.execute("UPDATE expedientes SET observaciones='NOTA INTERNA', area_origen_investigado='AREA X' "
                 "WHERE n_expediente='7' AND anio=2025")
    importar_libro_expedientes(conn, _libro_oficial([_fila(7, 2025, **{"ESTADO FINAL DEL PROCESO": "AUTO DE ARCHIVO"})]))
    r = conn.execute("SELECT * FROM expedientes WHERE n_expediente='7' AND anio=2025").fetchone()
    conn.close()
    assert r["estado_proceso"] == "AUTO DE ARCHIVO"
    assert r["observaciones"] == "NOTA INTERNA"
    assert r["area_origen_investigado"] == "AREA X"


def test_roundtrip_exportar_e_importar(admin_client):
    from app.database import get_db
    conn = get_db()
    importar_libro_expedientes(conn, _libro_oficial([
        _fila(5, 2024, **{"FECHA DE LOS HECHOS ": "2022-2023", "FECHA POSIBLE PRESCRIPCION": "marzo de 2029"}),
    ]))
    conn.commit()
    antes = dict(conn.execute("SELECT * FROM expedientes WHERE n_expediente='5' AND anio=2024").fetchone())
    conn.close()

    r = admin_client.get("/exportar-filtrado/descargar")
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content), data_only=True)
    encabezados = [c.value for c in wb.active[1]]
    oficiales = [h for _, h, _, _ in COLUMNAS_EXCEL]
    assert encabezados[:len(oficiales)] == oficiales

    conn = get_db()
    importar_libro_expedientes(conn, wb)
    conn.commit()
    despues = dict(conn.execute("SELECT * FROM expedientes WHERE n_expediente='5' AND anio=2024").fetchone())
    conn.close()
    for campo in ("item", "abogado_asignado", "fecha_radicado", "fecha_auto_apertura_ind", "tipo_conducta",
                  "fecha_hechos_obs", "fecha_posible_prescripcion", "etapa_actual", "estado_proceso",
                  "asunto", "prorroga"):
        assert despues[campo] == antes[campo], campo


def test_roundtrip_no_inventa_na_ni_altera_espacios(admin_client):
    """Regresión (verificación 2026-11-26): el export llenaba con "N/A" el tipo
    de conducta vacío y al reimportar quedaba "N/A"; y el importador colapsaba
    los espacios dobles de las observaciones."""
    from app.database import get_db
    conn = get_db()
    importar_libro_expedientes(conn, _libro_oficial([
        _fila(9, 2024, **{"CONDUCTA INSTANTANEA/CONDUCTA PERMANENTE O CONTINUADA/ CONDUCTA OMISIVA": None,
                          "PRORROGA SI/NO": None}),
    ]))
    conn.execute("UPDATE expedientes SET observaciones='RAD 1  DEL  DIA' WHERE n_expediente='9' AND anio=2024")
    conn.commit()
    conn.close()
    wb = openpyxl.load_workbook(io.BytesIO(admin_client.get("/exportar-filtrado/descargar").content), data_only=True)
    conn = get_db()
    importar_libro_expedientes(conn, wb)
    conn.commit()
    r = conn.execute("SELECT * FROM expedientes WHERE n_expediente='9' AND anio=2024").fetchone()
    conn.close()
    assert r["tipo_conducta"] is None
    assert r["prorroga"] is None
    assert r["observaciones"] == "RAD 1  DEL  DIA"


def test_formulario_y_lista_cargan(admin_client):
    r = admin_client.get("/expediente/nuevo")
    assert r.status_code == 200 and "FECHA POSIBLE PRESCRIPCIÓN" in r.text
    r = admin_client.get("/expedientes?alerta=vencido")
    assert r.status_code == 200
    r = admin_client.get("/expedientes/api/prescripcion?presc=2031&hechos=&conducta=")
    assert r.status_code == 200 and r.json()["fecha"] == "2031-01-01"
