"""
Búsqueda global — un solo cuadro de texto que busca cualquier palabra o número
en TODOS los campos de texto de todos los módulos con datos de casos/gestión.

Cómo funciona:
- No distingue mayúsculas ni tildes ("atencion" encuentra "ATENCIÓN" y al revés).
- Varias palabras se buscan todas (AND), en cualquier orden y en cualquier campo
  del registro: "fuga ambulancia" encuentra "OMISION DE SOCORRO Y FUGA AMBULANCIA".
- Las palabras con números ignoran guiones, puntos, barras y espacios:
  "2023-ER-8331" encuentra "2023ER8331" y al revés.
- Respeta los mismos permisos y aislamientos de cada módulo: puede_ver por
  módulo, la Matriz del abogado solo trae lo suyo y Compensatorios solo trae
  los registros propios (salvo admin/jefe). Lo que está en la papelera no sale.

Se filtra en Python y no con LIKE de SQLite porque LIKE no ignora tildes.
Las tablas son pequeñas (cientos/miles de filas), así que el costo es de
milisegundos. Las columnas se leen con SELECT *, de modo que una columna nueva
en cualquier módulo queda incluida en la búsqueda sin tocar este archivo.
"""
import re
import unicodedata
from urllib.parse import quote_plus

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pathlib import Path

from app.template_utils import make_templates
from app.database import get_db
from app.auth_utils import tpl, ROLES_SUPERUSUARIO

router = APIRouter()
templates = make_templates(str(Path(__file__).parent.parent / "templates"))

_LIMITE = 20          # resultados mostrados por módulo
_CTX = 70             # caracteres de contexto a cada lado del fragmento

# Columnas técnicas que nunca se buscan (no son contenido para el usuario).
_EXCLUIR = {"id", "created_at", "updated_at", "created_by", "eliminado_en", "eliminado_por",
            "password_hash", "token"}

_ETIQUETAS = {
    "n_expediente": "N° expediente", "n_radicado": "N° radicado", "anio": "Año",
    "sdqs": "N° SDQS", "bpm": "BPM", "n_bpm": "N° BPM", "caso_bmp": "Caso BPM",
    "rad_salida": "Radicado de salida", "sinproc_personeria": "SINPROC Personería",
    "cedula": "Cédula", "tipologia": "Tipología", "competencia_ocdi": "Competencia OCDI",
    "tramite_salida": "Trámite de salida", "descripcion": "Descripción",
    "descripcion_elemento": "Elemento", "descripcion_detallada": "Descripción detallada",
    "numero_placa_fisica": "Placa", "id_placa": "Placa (ID)", "numero_serial": "Serial",
    "equipo_descripcion": "Equipo", "_seguimiento": "Seguimiento mensual",
    "_radicados_salida": "Radicados de salida", "_comunicaciones": "Comunicaciones",
    # Base Expedientes (v5.7 — nombres del Excel oficial)
    # (solo columnas que no existen en otros módulos: la etiqueta es global)
    "item": "Expediente (ITEM)",
    "nombre_investigado": "Disciplinado(s)", "perfil_investigado": "Cargo del disciplinado",
    "entidad_origen": "Entidad remitente", "medio_ingreso": "Canal de ingreso",
    "tipo_conducta": "Tipo de conducta", "descripcion_tipologia": "Descripción tipologías",
    "responsable_maltrato": "Responsable del maltrato", "fecha_hechos_obs": "Fecha de los hechos",
    "fecha_posible_prescripcion": "Fecha posible prescripción",
    "descripcion_cargos": "Cargos formulados",
}


# ── Normalización ─────────────────────────────────────────────────────────────

_DIACRITICOS = re.compile(r"[̀-ͯ]")


def _norm_char(ch: str) -> str:
    return _DIACRITICOS.sub("", unicodedata.normalize("NFKD", ch)).lower()


def _norm(texto: str) -> str:
    # Versión rápida (texto completo de una vez); _norm_char solo se usa para
    # ubicar el fragmento a resaltar en los pocos registros que coinciden.
    return _DIACRITICOS.sub("", unicodedata.normalize("NFKD", texto)).lower()


def _norm_con_mapa(texto: str) -> tuple[str, list[int]]:
    """Texto normalizado + posición original de cada carácter normalizado
    (para poder resaltar el fragmento en el texto original con tildes)."""
    salida, mapa = [], []
    for i, ch in enumerate(texto):
        n = _norm_char(ch)
        salida.append(n)
        mapa.extend([i] * len(n))
    return "".join(salida), mapa


_SEP = re.compile(r"[\s\-./_#°º]+")


def _compacto(texto_norm: str) -> str:
    return _SEP.sub("", texto_norm)


def _terminos(q: str) -> list[dict]:
    terms = []
    for palabra in q.split():
        n = _norm(palabra)
        if not n:
            continue
        terms.append({"n": n, "c": _compacto(n) if any(ch.isdigit() for ch in n) else None})
    return terms


def _coincide(term: dict, texto_n: str, texto_c: str) -> bool:
    if term["n"] in texto_n:
        return True
    return bool(term["c"]) and term["c"] in texto_c


def _etiqueta(col: str) -> str:
    if col in _ETIQUETAS:
        return _ETIQUETAS[col]
    return col.replace("_", " ").strip().capitalize()


def _fragmento(campos: list[tuple[str, str]], terms: list[dict]) -> dict | None:
    """Primer campo donde aparece algún término, con el pedazo de texto alrededor."""
    for t in terms:
        for col, valor in campos:
            vn, mapa = _norm_con_mapa(valor)
            pos = vn.find(t["n"])
            if pos < 0:
                continue
            ini, fin = mapa[pos], mapa[pos + len(t["n"]) - 1] + 1
            a, b = max(0, ini - _CTX), min(len(valor), fin + _CTX)
            return {
                "campo": _etiqueta(col),
                "antes": ("…" if a > 0 else "") + valor[a:ini],
                "match": valor[ini:fin],
                "despues": valor[fin:b] + ("…" if b < len(valor) else ""),
            }
    # Coincidió solo en forma compacta (número escrito con otros separadores)
    for t in terms:
        if not t["c"]:
            continue
        for col, valor in campos:
            if t["c"] in _compacto(_norm(valor)):
                return {"campo": _etiqueta(col), "antes": "", "match": valor[:2 * _CTX + 20], "despues": ""}
    return None


# ── Fuentes (un bloque por módulo) ────────────────────────────────────────────

def _f(v) -> str:
    return "" if v in (None, "", "N/A") else str(v)


def _fecha(v) -> str:
    return _f(v)[:10]


def _sala_link(r):
    f = _fecha(r.get("fecha"))
    if len(f) == 10:
        return f"/sala/?year={int(f[:4])}&month={int(f[5:7])}"
    return "/sala/"


def _comp_link(r, user):
    if user and user.get("rol") in ROLES_SUPERUSUARIO:
        return f"/compensatorios/mis-horas?nombre={quote_plus(r.get('nombre_completo') or '')}"
    return "/compensatorios/mis-horas"


FUENTES = [
    {
        "clave": "expedientes", "modulo": "expedientes", "icono": "📁", "titulo": "Base Expedientes",
        "sql": "SELECT * FROM expedientes WHERE eliminado_en IS NULL",
        "hijos": [("_seguimiento", "SELECT expediente_id AS pid, descripcion AS v FROM seguimiento_mensual")],
        "link": lambda r, u: f"/expediente/{r['id']}",
        "nombre": lambda r: (f"Expediente {_f(r.get('item'))}" if _f(r.get("item")) else
                             f"Expediente {_f(r.get('n_expediente')) or '—'}" + (f" / {r['anio']}" if _f(r.get('anio')) else "")),
        "sub": lambda r: " · ".join(x for x in [_f(r.get("n_radicado")), _f(r.get("nombre_investigado")),
                                               _f(r.get("quejoso")), _f(r.get("etapa_actual"))] if x),
    },
    {
        "clave": "sdqs", "modulo": "sdqs", "icono": "📩", "titulo": "SDQS",
        "sql": "SELECT * FROM sdqs WHERE eliminado_en IS NULL",
        "excluir": {"url_sdqs", "url_rad_salida"},
        "link": lambda r, u: f"/sdqs/{r['id']}",
        "nombre": lambda r: f"SDQS {_f(r.get('sdqs')) or '—'}",
        "sub": lambda r: " · ".join(x for x in [_fecha(r.get("fecha_asignacion")), _f(r.get("quejoso")),
                                               _f(r.get("responsable"))] if x),
    },
    {
        "clave": "correspondencia", "modulo": "correspondencia", "icono": "📋", "titulo": "Control Trámites Internos",
        "sql": "SELECT * FROM correspondencia WHERE eliminado_en IS NULL",
        "hijos": [("_radicados_salida",
                   "SELECT correspondencia_id AS pid, radicado AS v FROM correspondencia_radicados_salida")],
        "link": lambda r, u: f"/correspondencia/{r['id']}",
        "nombre": lambda r: f"Radicado {_f(r.get('n_radicado')) or '—'}" + (f" / {r['anio']}" if _f(r.get('anio')) else ""),
        "sub": lambda r: " · ".join(x for x in [_fecha(r.get("fecha_ingreso")), _f(r.get("origen")),
                                               _f(r.get("responsable"))] if x),
    },
    {
        "clave": "digitales", "modulo": "digitales", "icono": "💻", "titulo": "Expedientes Digitales",
        "sql": "SELECT * FROM exp_digitales WHERE eliminado_en IS NULL",
        "hijos": [("_comunicaciones",
                   "SELECT exp_digital_id AS pid, "
                   "COALESCE(radicado_comunicacion,'') || ' ' || COALESCE(dependencia,'') || ' ' || "
                   "COALESCE(radicado_respuesta,'') || ' ' || COALESCE(responsable,'') || ' ' || "
                   "COALESCE(observaciones,'') AS v FROM exp_comunicaciones")],
        "link": lambda r, u: f"/digitales/{r['id']}",
        "nombre": lambda r: (f"Expediente {_f(r.get('item'))}" if _f(r.get("item")) else
                             f"Expediente {_f(r.get('n_expediente')) or '—'}" + (f" / {r['anio']}" if _f(r.get('anio')) else "")),
        "sub": lambda r: " · ".join(x for x in [_f(r.get("abogado")), _f(r.get("etapa"))] if x),
    },
    {
        "clave": "control_autos", "modulo": "control_autos", "icono": "⚖️", "titulo": "Control de Autos",
        "sql": "SELECT * FROM control_autos_sustanciacion WHERE eliminado_en IS NULL",
        "link": lambda r, u: f"/control-autos/{r['id']}",
        "nombre": lambda r: f"Auto {_f(r.get('numero_auto')) or '—'}" + (f" — Exp. {r['expediente']}" if _f(r.get('expediente')) else ""),
        "sub": lambda r: " · ".join(x for x in [_fecha(r.get("fecha_auto")), _f(r.get("abogado_responsable"))] if x),
    },
    {
        "clave": "matriz", "modulo": "matriz", "icono": "🗂️", "titulo": "Matriz de Seguimiento",
        "sql": "SELECT * FROM matriz_seguimiento WHERE eliminado_en IS NULL",
        # El abogado solo ve su propia matriz (mismo aislamiento que el módulo).
        "filtro": lambda r, u: not (u and u.get("rol") == "abogado")
                               or (r.get("abogado") or "").strip().upper() == (u.get("nombre_completo") or "").strip().upper(),
        "link": lambda r, u: f"/matriz/{r['id']}",
        "nombre": lambda r: f"BPM {r['n_bpm']}" if _f(r.get("n_bpm")) else (_f(r.get("n_expediente")) or f"Trámite #{r['id']}"),
        "sub": lambda r: " · ".join(x for x in [_f(r.get("abogado")), _f(r.get("etapa_bpm")), _f(r.get("estado"))] if x),
    },
    {
        "clave": "sala", "modulo": "sala", "icono": "📅", "titulo": "Sala de Audiencias",
        "sql": "SELECT * FROM sala_agenda",
        "link": lambda r, u: _sala_link(r),
        "nombre": lambda r: _f(r.get("titulo")) or "Evento",
        "sub": lambda r: " · ".join(x for x in [_fecha(r.get("fecha")), _f(r.get("franja")), _f(r.get("responsable"))] if x),
    },
    {
        "clave": "prestamos", "modulo": "equipos", "icono": "💼", "titulo": "Préstamo de Equipos",
        "sql": "SELECT * FROM prestamos_equipos",
        "excluir": {"bien_id"},
        "link": lambda r, u: f"/equipos/{r['id']}",
        "nombre": lambda r: _f(r.get("equipo_descripcion")) or f"Préstamo #{r['id']}",
        "sub": lambda r: " · ".join(x for x in [_f(r.get("funcionario")), _fecha(r.get("fecha_prestamo")), _f(r.get("estado"))] if x),
    },
    {
        "clave": "bienes", "modulo": "equipos", "icono": "🖥️", "titulo": "Bienes Muebles (Inventario)",
        "sql": "SELECT * FROM bienes_muebles",
        "link": lambda r, u: "/equipos/bienes/lista?q=" + quote_plus(_f(r.get("numero_placa_fisica")) or _f(r.get("numero_serial"))),
        "nombre": lambda r: " ".join(x for x in [_f(r.get("descripcion_elemento")), _f(r.get("marca")), _f(r.get("modelo"))] if x) or f"Bien #{r['id']}",
        "sub": lambda r: " · ".join(x for x in [("Placa " + _f(r.get("numero_placa_fisica"))) if _f(r.get("numero_placa_fisica")) else "",
                                               _f(r.get("nombre_responsable"))] if x),
    },
    {
        "clave": "compensatorios", "modulo": "compensatorios", "icono": "⏱️", "titulo": "Compensatorios",
        "sql": "SELECT * FROM comp_registro WHERE eliminado_en IS NULL",
        "excluir": {"ciclo_id"},
        # Autogestión: cada quien solo ve sus registros; admin/jefe ven todos.
        "filtro": lambda r, u: bool(u) and (u.get("rol") in ROLES_SUPERUSUARIO
                               or (r.get("nombre_completo") or "").strip().upper() == (u.get("nombre_completo") or "").strip().upper()),
        "link": _comp_link,
        "nombre": lambda r: f"Registro del {_fecha(r.get('fecha'))}",
        "sub": lambda r: " · ".join(x for x in [_f(r.get("nombre_completo")), _f(r.get("tipo")),
                                               (f"{r['horas']} h" if r.get("horas") not in (None, "") else "")] if x),
    },
]


def _puede_ver(request: Request, modulo: str) -> bool:
    user = getattr(request.state, "user", None)
    if user and user.get("rol") in ROLES_SUPERUSUARIO:
        return True
    permisos = getattr(request.state, "permisos", {})
    return permisos.get(modulo, {}).get("puede_ver", True)


def _buscar_fuente(conn, fuente: dict, terms: list[dict], user) -> tuple[list[dict], int]:
    excluir = _EXCLUIR | fuente.get("excluir", set())
    hijos: dict[str, dict[int, list[str]]] = {}
    for alias, sql in fuente.get("hijos", []):
        d: dict[int, list[str]] = {}
        for h in conn.execute(sql).fetchall():
            if h["v"] and h["v"].strip():
                d.setdefault(h["pid"], []).append(h["v"].strip())
        hijos[alias] = d

    encontrados, total = [], 0
    for row in conn.execute(fuente["sql"] + " ORDER BY id DESC").fetchall():
        r = dict(row)
        if "filtro" in fuente and not fuente["filtro"](r, user):
            continue
        campos = [(c, str(v)) for c, v in r.items()
                  if c not in excluir and v not in (None, "") and str(v).strip() not in ("", "N/A")]
        for alias, d in hijos.items():
            if r["id"] in d:
                campos.append((alias, " | ".join(d[r["id"]])))
        texto_n = _norm(" \n ".join(v for _, v in campos))
        texto_c = _compacto(texto_n)
        if not all(_coincide(t, texto_n, texto_c) for t in terms):
            continue
        total += 1
        if len(encontrados) < _LIMITE:
            encontrados.append({
                "link": fuente["link"](r, user),
                "nombre": fuente["nombre"](r),
                "sub": fuente["sub"](r),
                "frag": _fragmento(campos, terms),
            })
    return encontrados, total


@router.get("/buscar", response_class=HTMLResponse)
async def buscar(request: Request, q: str = ""):
    q = (q or "").strip()[:200]
    grupos = []
    terms = _terminos(q) if len(q) >= 2 else []

    if terms:
        user = getattr(request.state, "user", None)
        conn = get_db()
        try:
            for fuente in FUENTES:
                if not _puede_ver(request, fuente["modulo"]):
                    continue
                items, total = _buscar_fuente(conn, fuente, terms, user)
                if total:
                    grupos.append({"clave": fuente["clave"], "icono": fuente["icono"],
                                   "titulo": fuente["titulo"], "items": items, "total": total})
        finally:
            conn.close()

    total = sum(g["total"] for g in grupos)
    return templates.TemplateResponse("buscar.html", tpl(request, None,
        q=q, grupos=grupos, total=total, limite=_LIMITE, active="buscar",
    ))
