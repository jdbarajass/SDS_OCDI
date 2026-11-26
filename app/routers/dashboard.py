from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pathlib import Path
from app.template_utils import make_templates
from datetime import date

from app.database import get_db, row_to_dict
from app.routers.expedientes import _enriquecer, alertas_activas

router = APIRouter()
templates = make_templates(str(Path(__file__).parent.parent / "templates"))

MESES_CORTO = {
    "ENERO": "Ene", "FEBRERO": "Feb", "MARZO": "Mar", "ABRIL": "Abr",
    "MAYO": "May", "JUNIO": "Jun", "JULIO": "Jul", "AGOSTO": "Ago",
    "SEPTIEMBRE": "Sep", "OCTUBRE": "Oct", "NOVIEMBRE": "Nov", "DICIEMBRE": "Dic",
}
MESES_NUM = {
    "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6,
    "JULIO": 7, "AGOSTO": 8, "SEPTIEMBRE": 9, "OCTUBRE": 10, "NOVIEMBRE": 11, "DICIEMBRE": 12,
}


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    conn = get_db()
    hoy = date.today().isoformat()

    total = conn.execute("SELECT COUNT(*) FROM expedientes WHERE eliminado_en IS NULL").fetchone()[0]

    por_etapa = [{"etapa": r[0] or "Sin etapa", "cantidad": r[1]}
        for r in conn.execute(
            "SELECT etapa_actual, COUNT(*) FROM expedientes WHERE eliminado_en IS NULL GROUP BY etapa_actual ORDER BY COUNT(*) DESC"
        ).fetchall()]

    por_estado = [{"estado": r[0] or "Sin estado", "cantidad": r[1]}
        for r in conn.execute(
            "SELECT estado_proceso, COUNT(*) FROM expedientes WHERE eliminado_en IS NULL GROUP BY estado_proceso ORDER BY COUNT(*) DESC"
        ).fetchall()]

    por_abogado = [{"abogado": r[0] or "Sin asignar", "cantidad": r[1]}
        for r in conn.execute(
            "SELECT abogado_asignado, COUNT(*) FROM expedientes WHERE eliminado_en IS NULL GROUP BY abogado_asignado ORDER BY COUNT(*) DESC"
        ).fetchall()]

    por_anio = [{"anio": r[0] or "Sin año", "cantidad": r[1]}
        for r in conn.execute(
            "SELECT anio, COUNT(*) FROM expedientes WHERE eliminado_en IS NULL GROUP BY anio ORDER BY anio DESC"
        ).fetchall()]

    por_tipologia = [{"tipologia": r[0] or "Sin especificar", "cantidad": r[1]}
        for r in conn.execute(
            "SELECT tipologia, COUNT(*) FROM expedientes WHERE tipologia IS NOT NULL AND eliminado_en IS NULL GROUP BY tipologia ORDER BY COUNT(*) DESC LIMIT 8"
        ).fetchall()]

    filas_tendencia = conn.execute("""
        SELECT anio, mes, COUNT(*) as cantidad FROM expedientes
        WHERE anio IS NOT NULL AND mes IS NOT NULL AND eliminado_en IS NULL GROUP BY anio, mes
    """).fetchall()
    tendencia_raw = []
    for r in filas_tendencia:
        mes_num = MESES_NUM.get(str(r[1]).upper(), 0)
        tendencia_raw.append({
            "anio": r[0], "mes_num": mes_num,
            "etiqueta": f"{MESES_CORTO.get(str(r[1]).upper(), str(r[1])[:3])} {r[0]}",
            "cantidad": r[2],
        })
    tendencia_raw.sort(key=lambda x: (x["anio"], x["mes_num"]))
    tendencia = tendencia_raw[-24:]
    tendencia_max = max((t["cantidad"] for t in tendencia), default=1)

    # Alertas: misma fuente de verdad que Lista y Exportar-filtrado (_enriquecer/
    # alertas_activas), para que "vencidos" signifique exactamente lo mismo en
    # todas las vistas — indagación + investigación + prórroga + prescripción,
    # solo de la etapa en curso, y excluye expedientes cerrados (archivo,
    # acumulado, incorporado, trasladado).
    todos_enriquecidos = [_enriquecer(dict(r)) for r in conn.execute(
        "SELECT * FROM expedientes WHERE eliminado_en IS NULL"
    ).fetchall()]

    _alertas = alertas_activas

    vencidos = sum(1 for e in todos_enriquecidos if any(a["clase"] == "vencido" for a in _alertas(e)))
    prox30 = sum(1 for e in todos_enriquecidos if any(
        a["dias"] is not None and 0 <= a["dias"] <= 30 for a in _alertas(e)
    ))
    prox60 = sum(1 for e in todos_enriquecidos if any(
        a["dias"] is not None and 31 <= a["dias"] <= 60 for a in _alertas(e)
    ))

    def _min_dias_indinv(e):
        vals = [a["dias"] for a in (e["alerta_ind"], e["alerta_inv"], e["alerta_prorroga"]) if a["dias"] is not None]
        return min(vals) if vals else None

    proximos_lista = sorted(
        (e for e in todos_enriquecidos if (_min_dias_indinv(e) is not None and _min_dias_indinv(e) <= 60)),
        key=_min_dias_indinv,
    )[:15]

    recientes = [row_to_dict(r) for r in conn.execute(
        "SELECT * FROM expedientes WHERE eliminado_en IS NULL "
        "ORDER BY anio DESC, CAST(n_expediente AS INTEGER) DESC LIMIT 10"
    ).fetchall()]
    abiertos = sum(1 for e in todos_enriquecidos if (e.get("estado_proceso") or "").strip().upper() == "ABIERTO")

    conn.close()

    return templates.TemplateResponse("dashboard.html", {
        "request": request, "active": "dashboard",
        "total": total, "por_etapa": por_etapa, "por_estado": por_estado,
        "por_abogado": por_abogado, "por_anio": por_anio,
        "por_tipologia": por_tipologia,
        "tendencia": tendencia, "tendencia_max": tendencia_max,
        "vencidos": vencidos, "prox30": prox30, "prox60": prox60,
        "proximos_lista": proximos_lista, "recientes": recientes, "hoy": hoy,
        "abiertos": abiertos,
    })
