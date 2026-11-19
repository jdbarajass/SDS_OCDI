"""
Búsqueda global (/buscar): busca en todos los campos de todos los módulos,
sin distinguir mayúsculas ni tildes, y respeta papelera y aislamientos.
Corre contra la BD temporal de conftest (nunca data/ocdi.db), con datos ficticios.
"""
import pytest

from app.routers.buscar import _norm, _terminos, _coincide, _compacto, _fragmento


# ── Funciones puras ───────────────────────────────────────────────────────────

def test_norm_quita_tildes_y_mayusculas():
    assert _norm("ATENCIÓN Señora Ü") == "atencion senora u"


@pytest.mark.parametrize("q,texto", [
    ("atencion", "ATENCIÓN AL CIUDADANO"),
    ("atención", "ATENCION AL CIUDADANO"),
    ("AMBULAN", "fuga de ambulancia"),
    ("2023-ER-8331", "Radicado 2023ER8331"),
    ("2023ER8331", "Radicado 2023-ER-8331"),
])
def test_coincide(q, texto):
    tn = _norm(texto)
    assert all(_coincide(t, tn, _compacto(tn)) for t in _terminos(q))


def test_varias_palabras_en_cualquier_orden_y_todas_obligatorias():
    tn = _norm("OMISION DE SOCORRO Y FUGA AMBULANCIA")
    assert all(_coincide(t, tn, _compacto(tn)) for t in _terminos("ambulancia fuga"))
    assert not all(_coincide(t, tn, _compacto(tn)) for t in _terminos("ambulancia moto"))


def test_fragmento_resalta_texto_original_con_tildes():
    f = _fragmento([("asunto", "Queja por la ATENCIÓN recibida")], _terminos("atencion"))
    assert f["campo"] == "Asunto"
    assert f["match"] == "ATENCIÓN"
    assert f["antes"].endswith("la ") and f["despues"].startswith(" recibida")


# ── Integración (app completa, BD temporal) ───────────────────────────────────

def _sembrar(conn):
    conn.execute("INSERT INTO sdqs (mes, fecha_asignacion, sdqs, quejoso, tema) VALUES "
                 "('ENERO','2026-01-10','111112026','CIUDADANO FICTICIO','OMISIÓN DE SOCORRO Y FUGA AMBULANCIA')")
    conn.execute("INSERT INTO sdqs (mes, fecha_asignacion, sdqs, quejoso, tema, eliminado_en) VALUES "
                 "('ENERO','2026-01-11','222222026','OTRO','AMBULANCIA EN PAPELERA','2026-02-01')")
    conn.execute("INSERT INTO correspondencia (anio, n_radicado, origen, asunto) VALUES "
                 "(2026,'RAD-PRUEBA-1','SUBRED FICTICIA','Lineamientos de ambulancias APH')")
    cid = conn.execute("INSERT INTO comp_ciclos (nombre) VALUES ('CICLO PRUEBA')").lastrowid
    for nombre in ("CARLOS ALFONSO PARRA MALAVER", "MABEL GICELLA HURTADO SANCHEZ"):
        conn.execute("INSERT INTO comp_registro (ciclo_id, nombre_completo, fecha, tipo, horas, observaciones) "
                     "VALUES (?,?,?,?,?,?)", (cid, nombre, "2026-10-06", "HORAS", 2, "Traslado en ambulancia " + nombre))
    conn.commit()


def test_buscar_admin_trae_asuntos_y_temas_sin_tildes(admin_client):
    import app.database as dbmod
    conn = dbmod.get_db(); _sembrar(conn); conn.close()

    r = admin_client.get("/buscar", params={"q": "ambulancía"})
    assert r.status_code == 200
    assert "SDQS 111112026" in r.text                 # tema de SDQS
    assert "RAD-PRUEBA-1" in r.text                   # asunto de Control Trámites
    assert "222222026" not in r.text                  # en papelera: no sale
    assert "<mark>AMBULANCIA</mark>" in r.text        # fragmento resaltado
    assert r.text.count("Registro del 2026-10-06") == 2   # admin ve compensatorios de todos


def test_buscar_abogado_solo_ve_sus_compensatorios(client):
    import app.database as dbmod
    from app.auth_utils import new_token
    conn = dbmod.get_db(); _sembrar(conn)
    uid = conn.execute("SELECT id FROM usuarios WHERE nombre_completo='CARLOS ALFONSO PARRA MALAVER'").fetchone()["id"]
    token = new_token()
    conn.execute("INSERT INTO sesiones (token, user_id) VALUES (?,?)", (token, uid))
    conn.commit(); conn.close()
    client.cookies.set("ocdi_session", token)

    r = client.get("/buscar", params={"q": "traslado ambulancia"})
    assert r.status_code == 200
    assert "CARLOS ALFONSO PARRA MALAVER" in r.text
    assert "MABEL GICELLA HURTADO SANCHEZ" not in r.text


def test_buscar_sin_resultados(admin_client):
    r = admin_client.get("/buscar", params={"q": "zzzxxqq"})
    assert r.status_code == 200 and "Sin resultados" in r.text
