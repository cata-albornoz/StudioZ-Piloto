"""
Studio Z - Backend (Flask)
==========================
Orden del archivo:
  1. Configuración
  2. Catálogo inicial y servicios (fuente ÚNICA de precios)
  3. Almacenamiento: LocalRepo (carpeta data/) y FirestoreRepo (Firebase)
  4. Validaciones y cálculo de precios / envío
  5. Pedidos, boleta y correos
  6. Pagos: Mercado Pago y Transbank (Webpay Plus)
  7. Rutas públicas
  8. Rutas de pago y pedido
  9. Panel Black Studio Z (admin)
"""
import hmac
import json
import os
import re
import secrets
import smtplib
import threading
import unicodedata
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from time import time
from urllib.parse import quote

from dotenv import load_dotenv
from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)

load_dotenv()

# ──────────────────────────────────────────────────────────────────────────
# 1. CONFIGURACIÓN
# ──────────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("STUDIOZ_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"

SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)  # sin .env las sesiones se reinician
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
MP_TOKEN = os.getenv("MP_ACCESS_TOKEN", "")
TBK_ENV = os.getenv("TBK_ENV", "TEST").upper()
TBK_CODE = os.getenv("TBK_COMMERCE_CODE", "")
TBK_KEY = os.getenv("TBK_API_KEY", "")
FIREBASE_CREDENTIALS = os.getenv("FIREBASE_CREDENTIALS", "")
FIREBASE_BUCKET = os.getenv("FIREBASE_BUCKET", "")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", SMTP_USER)

MAX_ARCHIVO = 10 * 1024 * 1024      # 10 MB por archivo
MAX_ARCHIVOS_ITEM = 5
IVA = 0.19

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config.update(
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)

REGIONES = [
    "Arica y Parinacota", "Tarapacá", "Antofagasta", "Atacama", "Coquimbo",
    "Valparaíso", "Metropolitana de Santiago", "O'Higgins", "Maule", "Ñuble",
    "Biobío", "La Araucanía", "Los Ríos", "Los Lagos", "Aysén", "Magallanes",
]
TRANSPORTISTAS = {"correos": "Correos de Chile", "bluex": "Bluexpress"}
ESTADOS = {
    "pendiente_pago": "Pendiente de pago", "por_cotizar": "En cotización",
    "pagado": "Pagado", "en_produccion": "En producción", "enviado": "Enviado",
    "entregado": "Entregado", "cancelado": "Cancelado", "pago_fallido": "Pago rechazado",
}
ESTADOS_PAGADOS = ("pagado", "en_produccion", "enviado", "entregado")
CONFIG_INICIAL = {"envio_correos": 3500, "envio_bluex": 4500}  # EDITABLE en Black Studio Z


# ──────────────────────────────────────────────────────────────────────────
# 2. CATÁLOGO INICIAL (se carga una sola vez; luego se edita desde el panel)
#    precio unitario = costo_unitario + ganancia_unitaria (IVA incluido)
#    Los precios salen de tus tablas originales. El "costo" real lo debes
#    completar en Black Studio Z (mientras tanto: costo 0, ganancia = precio).
# ──────────────────────────────────────────────────────────────────────────
CATALOGO_INICIAL = {
    "stickers": {
        "nombre": "Stickers Papel Cuadrados", "categoria": "Stickers",
        "imagen": "/static/img/stickers.png",
        "tamanos": ["5 x 5 cm", "7 x 7 cm", "10 x 10 cm"],
        "cantidades": [20, 40, 50, 60, 80, 100, 120, 140, 160, 180, 200],
        "materiales": {"Papel adhesivo normal": 1.0, "Papel adhesivo extra fuerte": 1.25},
        "costo_unitario": 0, "ganancia_unitaria": 100,       # 20 unid = $2.000
        "envio": "correos", "activo": True,
    },
    "tarjetas": {
        "nombre": "Tarjetas de Presentación", "categoria": "Tarjetas",
        "imagen": "/static/img/stickers.png",
        "tamanos": ["9 x 5 cm (Estándar)", "8.5 x 5.5 cm"],
        "cantidades": [18, 36, 54, 72, 90, 108, 126, 144, 162, 180, 198, 216],
        "materiales": {"Couché 300g (Tiro)": 1.0, "Couché 300g Termolaminado Mate": 1.2},
        "costo_unitario": 0, "ganancia_unitaria": 1500 / 18,  # 18 unid = $1.500
        "envio": "correos", "activo": True,
    },
    "dtf": {
        "nombre": "Impresión DTF", "categoria": "Estampados",
        "imagen": "/static/img/stickers.png",
        "tamanos": ["58 x 100 cm (1 Metro)", "58 x 50 cm (Medio Metro)"],
        "cantidades": list(range(1, 14)),
        "materiales": {"Film DTF Textil (Solo impresión)": 1.0},
        "costo_unitario": 0, "ganancia_unitaria": 3375,       # 1 unid = $3.375
        "envio": "correos", "activo": True,
    },
    "polera": {  # DESACTIVADA: ponle costo/ganancia reales en Black Studio Z y actívala
        "nombre": "Polera estampada", "categoria": "Estampados",
        "imagen": "/static/img/stickers.png",
        "tamanos": ["S", "M", "L", "XL"],
        "cantidades": [1, 2, 3, 5, 10, 20],
        "materiales": {"Algodón": 1.0},
        "costo_unitario": 0, "ganancia_unitaria": 0,
        "envio": "bluex", "activo": False,
    },
}

# Servicios (sin envío). Antes estaban escritos en el JS de Canva.
SERVICIOS = {
    "diseno": {
        "opciones": {"Diseño para redes": 5000, "Diseño de logo": 12000,
                     "Diseño de tarjetas": 6500, "Diseño de estampado": 8000},
        "tamanos": ["Cuadrado (1080 x 1080 px)", "Historia (1080 x 1920 px)",
                    "Horizontal (1920 x 1080 px)", "Personalizado"],
    },
    "asesoria": {
        "opciones": {"Redes sociales y contenido": 5000, "Identidad de marca": 8500,
                     "Estrategia de comunicación": 7500, "Producción gráfica": 6000},
    },
}


# ──────────────────────────────────────────────────────────────────────────
# 3. ALMACENAMIENTO
# ──────────────────────────────────────────────────────────────────────────
class LocalRepo:
    """Guarda todo en data/*.json. Sirve para probar sin Firebase."""
    nombre = "local"

    def __init__(self, base: Path):
        self.base = base
        self.lock = threading.RLock()
        (base / "uploads").mkdir(parents=True, exist_ok=True)

    def _leer(self, archivo, defecto):
        ruta = self.base / archivo
        if not ruta.exists():
            return defecto
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)

    def _escribir(self, archivo, datos):
        tmp = self.base / (archivo + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.base / archivo)

    # productos
    def productos(self):
        return self._leer("productos.json", None)

    def guardar_producto(self, pid, data):
        with self.lock:
            p = self._leer("productos.json", {})
            p[pid] = data
            self._escribir("productos.json", p)

    def borrar_producto(self, pid):
        with self.lock:
            p = self._leer("productos.json", {})
            p.pop(pid, None)
            self._escribir("productos.json", p)

    # config
    def config(self):
        return self._leer("config.json", None)

    def guardar_config(self, cfg):
        with self.lock:
            self._escribir("config.json", cfg)

    # pedidos
    def pedidos(self):
        return sorted(self._leer("pedidos.json", []), key=lambda x: x["creado"], reverse=True)

    def crear_pedido(self, p):
        with self.lock:
            todos = self._leer("pedidos.json", [])
            todos.append(p)
            self._escribir("pedidos.json", todos)

    def obtener_pedido(self, pid):
        return next((p for p in self._leer("pedidos.json", []) if p["id"] == pid), None)

    def pedido_por_numero(self, numero):
        return next((p for p in self._leer("pedidos.json", []) if p["numero"] == numero), None)

    def actualizar_pedido(self, pid, cambios):
        with self.lock:
            todos = self._leer("pedidos.json", [])
            for p in todos:
                if p["id"] == pid:
                    p.update(cambios)
            self._escribir("pedidos.json", todos)

    # archivos subidos por clientes
    def guardar_archivo(self, datos: bytes, ref: str, content_type: str):
        (self.base / "uploads" / ref).write_bytes(datos)

    def existe_archivo(self, ref):
        return (self.base / "uploads" / ref).exists()

    def url_archivo(self, ref):
        return url_for("admin_archivo", ref=ref)


class FirestoreRepo:
    """Firebase: Firestore (productos, pedidos, config) + Storage (imágenes/PDF)."""
    nombre = "firebase"

    def __init__(self, cred_path, bucket):
        import firebase_admin
        from firebase_admin import credentials, firestore, storage
        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(cred_path),
                                          {"storageBucket": bucket})
        self._fs = firestore
        self.db = firestore.client()
        self.bucket = storage.bucket()
        self._cache = (0, None)

    def productos(self):
        if self._cache[1] is not None and time() - self._cache[0] < 30:
            return self._cache[1]
        datos = {d.id: d.to_dict() for d in self.db.collection("productos").stream()} or None
        self._cache = (time(), datos)
        return datos

    def guardar_producto(self, pid, data):
        self.db.collection("productos").document(pid).set(data)
        self._cache = (0, None)

    def borrar_producto(self, pid):
        self.db.collection("productos").document(pid).delete()
        self._cache = (0, None)

    def config(self):
        d = self.db.collection("config").document("general").get()
        return d.to_dict() if d.exists else None

    def guardar_config(self, cfg):
        self.db.collection("config").document("general").set(cfg)

    def pedidos(self):
        q = self.db.collection("pedidos").order_by("creado", direction=self._fs.Query.DESCENDING)
        return [d.to_dict() for d in q.stream()]

    def crear_pedido(self, p):
        self.db.collection("pedidos").document(p["id"]).set(p)

    def obtener_pedido(self, pid):
        d = self.db.collection("pedidos").document(pid).get()
        return d.to_dict() if d.exists else None

    def pedido_por_numero(self, numero):
        for d in self.db.collection("pedidos").where("numero", "==", numero).limit(1).stream():
            return d.to_dict()
        return None

    def actualizar_pedido(self, pid, cambios):
        self.db.collection("pedidos").document(pid).update(cambios)

    def guardar_archivo(self, datos: bytes, ref: str, content_type: str):
        self.bucket.blob("pedidos/" + ref).upload_from_string(datos, content_type=content_type)

    def existe_archivo(self, ref):
        return self.bucket.blob("pedidos/" + ref).exists()

    def url_archivo(self, ref):  # enlace temporal (1 hora) solo para el admin
        return self.bucket.blob("pedidos/" + ref).generate_signed_url(
            version="v4", expiration=timedelta(hours=1), method="GET")


_repo = None


def get_repo():
    """Usa Firebase si hay credenciales; si no (o si falla), usa la carpeta data/."""
    global _repo
    if _repo is None:
        if FIREBASE_CREDENTIALS and FIREBASE_BUCKET and Path(FIREBASE_CREDENTIALS).exists():
            try:
                _repo = FirestoreRepo(FIREBASE_CREDENTIALS, FIREBASE_BUCKET)
            except Exception as e:  # noqa: BLE001
                app.logger.error("Firebase no disponible, uso almacenamiento local: %s", e)
        if _repo is None:
            _repo = LocalRepo(DATA_DIR)
        if not _repo.productos():
            for pid, prod in CATALOGO_INICIAL.items():
                _repo.guardar_producto(pid, prod)
        if not _repo.config():
            _repo.guardar_config(CONFIG_INICIAL)
    return _repo


def ahora():
    return datetime.now().isoformat(timespec="seconds")


# ──────────────────────────────────────────────────────────────────────────
# 4. VALIDACIONES, PRECIOS Y ENVÍO
# ──────────────────────────────────────────────────────────────────────────
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
ETIQUETAS = {
    "nombre": "Nombre completo", "email": "Correo electrónico", "telefono": "Teléfono",
    "rut": "RUT", "direccion": "Dirección", "comuna": "Comuna", "region": "Región",
}


def validar_rut(rut: str) -> bool:
    limpio = re.sub(r"[^0-9kK]", "", rut or "").upper()
    if len(limpio) < 2 or not limpio[:-1].isdigit():
        return False
    cuerpo, dv = limpio[:-1], limpio[-1]
    suma, mult = 0, 2
    for d in reversed(cuerpo):
        suma += int(d) * mult
        mult = 2 if mult == 7 else mult + 1
    r = 11 - suma % 11
    return dv == ("0" if r == 11 else "K" if r == 10 else str(r))


def validar_cliente(cliente: dict, envio: dict, necesita_envio: bool) -> dict:
    """Devuelve {campo: mensaje}. Vacío = todo correcto."""
    err = {}
    c = {k: str(v or "").strip() for k, v in (cliente or {}).items()}
    e = {k: str(v or "").strip() for k, v in (envio or {}).items()}
    if len(c.get("nombre", "")) < 3:
        err["nombre"] = "Ingresa tu nombre completo"
    if not EMAIL_RE.match(c.get("email", "")):
        err["email"] = "Ingresa un correo válido"
    digitos = re.sub(r"\D", "", c.get("telefono", ""))
    if digitos.startswith("56") and len(digitos) > 9:
        digitos = digitos[2:]
    if not 8 <= len(digitos) <= 9:
        err["telefono"] = "Ingresa un teléfono válido (ej: +56 9 1234 5678)"
    if c.get("rut") and not validar_rut(c["rut"]):
        err["rut"] = "El RUT no es válido"
    if necesita_envio:
        if len(e.get("direccion", "")) < 5:
            err["direccion"] = "Ingresa calle y número"
        if len(e.get("comuna", "")) < 2:
            err["comuna"] = "Ingresa tu comuna"
        if e.get("region") not in REGIONES:
            err["region"] = "Selecciona tu región"
    return err


def _entero(valor, nombre, minimo=1, maximo=10**6):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{nombre} no es válida") from None
    if not minimo <= n <= maximo:
        raise ValueError(f"{nombre} debe estar entre {minimo} y {maximo}")
    return n


def _texto(valor, nombre, minimo=1, maximo=120):
    t = str(valor or "").strip()
    if len(t) < minimo:
        raise ValueError(f"Completa {nombre}")
    return t[:maximo]


def _archivos(lista):
    salida = []
    for a in (lista or [])[:MAX_ARCHIVOS_ITEM]:
        a = a if isinstance(a, dict) else {}
        ref = str(a.get("ref", ""))
        if re.fullmatch(r"[a-f0-9]{32}\.(jpg|png|pdf)", ref) and get_repo().existe_archivo(ref):
            salida.append({"ref": ref, "nombre": str(a.get("nombre", ref))[:120]})
    return salida


def procesar_item(raw: dict, productos: dict) -> dict:
    """Valida un ítem del carrito y recalcula su precio en el servidor."""
    tipo = raw.get("tipo")
    lotes = _entero(raw.get("lotes", 1), "La cantidad de repeticiones", 1, 99)
    base = {"tipo": tipo, "notas": str(raw.get("notas", "")).strip()[:1000],
            "archivos": _archivos(raw.get("archivos")), "lotes": lotes,
            "por_cotizar": False, "envio": None}

    if tipo == "producto":
        prod = productos.get(raw.get("producto_id"))
        if not prod or not prod.get("activo", True):
            raise ValueError("Uno de los productos ya no está disponible")
        tamano, material = raw.get("tamano"), raw.get("material")
        cantidad = _entero(raw.get("cantidad"), "La cantidad")
        if tamano not in prod["tamanos"]:
            raise ValueError(f"Tamaño no válido para {prod['nombre']}")
        if material not in prod["materiales"]:
            raise ValueError(f"Material no válido para {prod['nombre']}")
        if cantidad not in prod["cantidades"]:
            raise ValueError(f"Cantidad no válida para {prod['nombre']}")
        mult = float(prod["materiales"][material])
        # Se redondea solo el TOTAL (no el unitario) para que 18 tarjetas den exactamente $1.500
        exacto = (prod["costo_unitario"] + prod["ganancia_unitaria"]) * mult
        unit = round(exacto)                      # solo para mostrar
        total = round(exacto * cantidad * lotes)
        costo_total = round(prod["costo_unitario"] * mult * cantidad * lotes)
        base.update(titulo=prod["nombre"], detalles=[tamano, f"{cantidad} unidades", material],
                    cantidad=cantidad, precio_unitario=unit, subtotal=total,
                    costo_total=costo_total, ganancia_total=total - costo_total,
                    envio=prod.get("envio", "correos"), producto_id=raw["producto_id"],
                    imagen=prod.get("imagen"))

    elif tipo == "personalizado":
        producto = _texto(raw.get("producto"), "el producto que necesitas", 2)
        tamano = _texto(raw.get("tamano"), "el tamaño", 1, 80)
        material = _texto(raw.get("material"), "el material", 1, 80)
        cantidad = _entero(raw.get("cantidad"), "La cantidad", 1, 100000)
        envio = raw.get("envio") if raw.get("envio") in TRANSPORTISTAS else "correos"
        base.update(titulo="Personalizado: " + producto, lotes=1,
                    detalles=[tamano, f"{cantidad} unidades", material, "Precio por cotizar"],
                    cantidad=cantidad, precio_unitario=0, subtotal=0, costo_total=0,
                    ganancia_total=0, envio=envio, por_cotizar=True)

    elif tipo == "diseno":
        opcion, tamano = raw.get("opcion"), raw.get("tamano")
        if opcion not in SERVICIOS["diseno"]["opciones"] or tamano not in SERVICIOS["diseno"]["tamanos"]:
            raise ValueError("Opción de diseño no válida")
        precio = SERVICIOS["diseno"]["opciones"][opcion]
        base.update(titulo="Diseño: " + opcion, detalles=[tamano], cantidad=1, lotes=1,
                    precio_unitario=precio, subtotal=precio, costo_total=0, ganancia_total=precio)

    elif tipo == "asesoria":
        opcion = raw.get("opcion")
        if opcion not in SERVICIOS["asesoria"]["opciones"]:
            raise ValueError("Opción de asesoramiento no válida")
        precio = SERVICIOS["asesoria"]["opciones"][opcion]
        det = ["Tengo una marca: " + ("Sí" if raw.get("tiene_marca") == "Sí" else "No")]
        if str(raw.get("nombre_marca", "")).strip():
            det.append("Marca: " + str(raw["nombre_marca"]).strip()[:80])
        det.append("Tengo identificador de marca: " + ("Sí" if raw.get("tiene_identidad") == "Sí" else "No"))
        base.update(titulo="Asesoramiento: " + opcion, detalles=det, cantidad=1, lotes=1,
                    precio_unitario=precio, subtotal=precio, costo_total=0, ganancia_total=precio)
    else:
        raise ValueError("Ítem no válido en el carrito")
    return base


def calcular_totales(subtotal: int, envio_costo: int) -> dict:
    total = subtotal + envio_costo
    neto = round(total / (1 + IVA))
    return {"subtotal": subtotal, "envio_costo": envio_costo, "total": total,
            "neto": neto, "iva": total - neto}


def armar_resumen(carrito) -> dict:
    """Calcula ítems, envío y totales. Es la ÚNICA fuente de precios del carrito."""
    if not isinstance(carrito, list) or not carrito:
        raise ValueError("Tu carrito está vacío")
    if len(carrito) > 30:
        raise ValueError("El carrito tiene demasiados ítems")
    productos, cfg = get_repo().productos(), get_repo().config() or CONFIG_INICIAL
    items = []
    for i, raw in enumerate(carrito, 1):
        try:
            items.append(procesar_item(raw if isinstance(raw, dict) else {}, productos))
        except ValueError as e:
            raise ValueError(f"Ítem {i}: {e}") from None
    claves = []
    for it in items:
        if it["envio"] and it["envio"] not in claves:
            claves.append(it["envio"])
    envios = [{"clave": c, "nombre": TRANSPORTISTAS[c], "costo": int(cfg.get(f"envio_{c}", 0))}
              for c in claves]
    resumen = calcular_totales(sum(i["subtotal"] for i in items), sum(e["costo"] for e in envios))
    resumen.update(items=items, envios=envios, necesita_envio=bool(envios),
                   tiene_cotizacion=any(i["por_cotizar"] for i in items))
    return resumen


_hits = {}


def limitar(clave, maximo, ventana):
    """Límite simple por IP (en memoria)."""
    t = time()
    lst = [x for x in _hits.get(clave, []) if t - x < ventana]
    ok = len(lst) < maximo
    if ok:
        lst.append(t)
    _hits[clave] = lst
    return ok


def ip_cliente():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()


# ──────────────────────────────────────────────────────────────────────────
# 5. PEDIDOS, BOLETA Y CORREOS
# ──────────────────────────────────────────────────────────────────────────
@app.template_filter("clp")
def clp(n):
    return "$" + f"{int(n or 0):,}".replace(",", ".")


@app.template_filter("fecha")
def fecha(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%d-%m-%Y %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def base_url():
    return (os.getenv("BASE_URL") or request.host_url).rstrip("/")


def crear_orden(cliente: dict, envio: dict, resumen: dict, metodo: str) -> dict:
    cotiza = resumen["tiene_cotizacion"]
    orden = {
        "id": uuid.uuid4().hex,
        "numero": "SZ-" + datetime.now().strftime("%y%m%d") + "-" + secrets.token_hex(2).upper(),
        "token": secrets.token_urlsafe(16),
        "creado": ahora(),
        "estado": "por_cotizar" if cotiza else "pendiente_pago",
        "cliente": {k: str(cliente.get(k, "")).strip()[:120] for k in ("nombre", "email", "telefono", "rut")},
        "despacho": {
            "requiere": resumen["necesita_envio"], "transportistas": resumen["envios"],
            "direccion": str(envio.get("direccion", "")).strip()[:160],
            "comuna": str(envio.get("comuna", "")).strip()[:80],
            "region": str(envio.get("region", "")).strip(),
            "observaciones": str(envio.get("observaciones", "")).strip()[:500],
            "seguimiento": "",
        },
        "items": resumen["items"],
        "subtotal": resumen["subtotal"], "envio_costo": resumen["envio_costo"],
        "total": resumen["total"], "neto": resumen["neto"], "iva": resumen["iva"],
        "pago": {"metodo": "cotizacion" if cotiza else metodo, "estado": "pendiente"},
        "email_enviado": False,
    }
    get_repo().crear_pedido(orden)
    return orden


def recalcular_orden(orden: dict) -> dict:
    orden.update(calcular_totales(sum(i["subtotal"] for i in orden["items"]), orden["envio_costo"]))
    return orden


def enviar_correo(destinos, asunto, html, texto) -> bool:
    destinos = [d for d in destinos if d]
    if not (SMTP_HOST and SMTP_USER and destinos):
        app.logger.warning("Correo NO enviado (SMTP sin configurar): %s", asunto)
        return False
    try:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = asunto, f"Studio Z <{SMTP_USER}>", ", ".join(destinos)
        msg.set_content(texto)
        msg.add_alternative(html, subtype="html")
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        app.logger.error("Error enviando correo: %s", e)
        return False


def notificar(orden: dict, evento: str):
    """evento: pagado | cotizacion | cotizado. Envía la boleta al cliente y a Studio Z."""
    titulos = {
        "pagado": "Pago recibido - Comprobante de compra",
        "cotizacion": "Recibimos tu solicitud de cotización",
        "cotizado": "Tu cotización está lista para pagar",
    }
    titulo = titulos[evento]
    enlace = f"{base_url()}/pedido/{orden['id']}?t={orden['token']}"
    html = render_template("_boleta.html", p=orden, titulo=titulo, link=enlace, estados=ESTADOS)
    texto = (f"{titulo}\nPedido {orden['numero']}\nTotal: {clp(orden['total'])}\n"
             f"Detalle completo: {enlace}")
    ok = enviar_correo([orden["cliente"]["email"]], f"Studio Z - {titulo} ({orden['numero']})", html, texto)
    if evento != "cotizado":
        adm = render_template("_boleta.html", p=orden, titulo="NUEVO PEDIDO: " + titulo,
                              link=f"{base_url()}/black-studioz", estados=ESTADOS)
        enviar_correo([ADMIN_EMAIL], f"[Pedido] {orden['numero']} - {orden['cliente']['nombre']}", adm, texto)
    get_repo().actualizar_pedido(orden["id"], {"email_enviado": ok})


_lock_pago = threading.Lock()


def marcar_pagado(orden_id: str, metodo: str, detalle: dict):
    """Idempotente: si Mercado Pago avisa dos veces, solo se confirma y notifica una vez."""
    with _lock_pago:
        orden = get_repo().obtener_pedido(orden_id)
        if not orden or orden["estado"] in ESTADOS_PAGADOS:
            return orden
        pago = {"metodo": metodo, "estado": "aprobado", "detalle": detalle, "fecha": ahora()}
        get_repo().actualizar_pedido(orden_id, {"estado": "pagado", "pago": pago})
        orden = get_repo().obtener_pedido(orden_id)
    notificar(orden, "pagado")
    return orden


def registrar_fallo(orden_id: str, metodo: str, motivo: str):
    orden = get_repo().obtener_pedido(orden_id)
    if orden and orden["estado"] not in ESTADOS_PAGADOS:
        get_repo().actualizar_pedido(orden_id, {
            "estado": "pago_fallido",
            "pago": {"metodo": metodo, "estado": "rechazado", "detalle": {"motivo": motivo}, "fecha": ahora()}})


# ──────────────────────────────────────────────────────────────────────────
# 6. PAGOS
# ──────────────────────────────────────────────────────────────────────────
class PagoError(Exception):
    pass


def crear_pago_mp(orden: dict) -> str:
    """Crea la preferencia de Mercado Pago y devuelve el link de pago."""
    if not MP_TOKEN:
        raise PagoError("Mercado Pago aún no está configurado")
    import mercadopago
    sdk = mercadopago.SDK(MP_TOKEN)
    items = [{"id": str(i), "title": it["titulo"][:250], "quantity": 1,
              "unit_price": float(it["subtotal"]), "currency_id": "CLP"}
             for i, it in enumerate(orden["items"]) if it["subtotal"] > 0]
    if orden["envio_costo"] > 0:
        items.append({"id": "envio", "title": "Envío", "quantity": 1,
                      "unit_price": float(orden["envio_costo"]), "currency_id": "CLP"})
    base = base_url()
    retorno = f"{base}/pago/mercadopago/retorno"
    pref = {"items": items, "external_reference": orden["id"],
            "payer": {"name": orden["cliente"]["nombre"], "email": orden["cliente"]["email"]},
            "back_urls": {"success": retorno, "failure": retorno, "pending": retorno}}
    if base.startswith("https"):   # MP exige URLs públicas https para auto_return y webhook
        pref["auto_return"] = "approved"
        pref["notification_url"] = f"{base}/webhook/mercadopago"
    resp = sdk.preference().create(pref)
    if resp.get("status") not in (200, 201):
        app.logger.error("MP preference error: %s", resp)
        raise PagoError("No pudimos iniciar el pago con Mercado Pago")
    r = resp["response"]
    return r["sandbox_init_point"] if MP_TOKEN.startswith("TEST-") else r["init_point"]


def procesar_pago_mp(payment_id):
    """Consulta el pago directamente a Mercado Pago (no confía en lo que envía el navegador)."""
    import mercadopago
    pago = mercadopago.SDK(MP_TOKEN).payment().get(payment_id).get("response", {})
    orden = get_repo().obtener_pedido(pago.get("external_reference", ""))
    if not orden:
        return None
    estado = pago.get("status")
    if estado == "approved" and round(float(pago.get("transaction_amount", 0))) == orden["total"]:
        return marcar_pagado(orden["id"], "mercadopago", {"payment_id": str(payment_id)})
    if estado in ("rejected", "cancelled"):
        registrar_fallo(orden["id"], "mercadopago", pago.get("status_detail", estado))
    return get_repo().obtener_pedido(orden["id"])


def _tbk():
    from transbank.common.integration_type import IntegrationType
    from transbank.common.options import WebpayOptions
    from transbank.webpay.webpay_plus.transaction import Transaction
    if TBK_ENV == "LIVE" and TBK_CODE and TBK_KEY:
        return Transaction(WebpayOptions(TBK_CODE, TBK_KEY, IntegrationType.LIVE))
    # Credenciales públicas de integración de Transbank (solo pruebas)
    return Transaction(WebpayOptions("597055555532",
                                     "579B532A7440BB0C9079DED94D31EA1615BACEB56610332264630D42D0A36B1C",
                                     IntegrationType.TEST))


def crear_pago_tbk(orden: dict):
    try:
        r = _tbk().create(orden["numero"], orden["id"][:26], orden["total"],
                          f"{base_url()}/pago/transbank/retorno")
        return r["url"], r["token"]
    except Exception as e:  # noqa: BLE001
        app.logger.error("Transbank create error: %s", e)
        raise PagoError("No pudimos iniciar el pago con Webpay") from None


# ──────────────────────────────────────────────────────────────────────────
# 7. RUTAS PÚBLICAS
# ──────────────────────────────────────────────────────────────────────────
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/arma-tu-producto")
def arma_tu_producto():
    return redirect("/#production")


def producto_publico(pid, p):
    return {"id": pid, **{k: p[k] for k in ("nombre", "categoria", "imagen", "tamanos",
                                           "cantidades", "materiales", "envio")}}


@app.route("/api/catalogo")
def api_catalogo():
    repo, cfg = get_repo(), get_repo().config() or CONFIG_INICIAL
    return jsonify({
        "productos": [producto_publico(i, p) for i, p in repo.productos().items() if p.get("activo", True)],
        "servicios": SERVICIOS, "regiones": REGIONES,
        "envios": {c: {"nombre": n, "costo": int(cfg.get(f"envio_{c}", 0))} for c, n in TRANSPORTISTAS.items()},
        "pagos": {"mercadopago": bool(MP_TOKEN), "transbank": True},
    })


@app.route("/api/calcular-precio", methods=["POST"])
def calcular_precio():
    d = request.get_json(silent=True) or {}
    pid = d.get("producto_id") or d.get("categoria")
    try:
        item = procesar_item({"tipo": "producto", "producto_id": pid, "tamano": d.get("tamano"),
                              "material": d.get("material"), "cantidad": d.get("cantidad")},
                             get_repo().productos())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"precio_unitario": item["precio_unitario"], "total": item["subtotal"],
                    "imagen": item["imagen"]})


@app.route("/api/resumen", methods=["POST"])
def api_resumen():
    try:
        r = armar_resumen((request.get_json(silent=True) or {}).get("carrito"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(r)


@app.route("/api/subir-archivo", methods=["POST"])
def subir_archivo():
    if not limitar("up:" + ip_cliente(), 40, 600):
        return jsonify({"error": "Demasiados archivos, espera unos minutos"}), 429
    f = request.files.get("archivo")
    if not f or not f.filename:
        return jsonify({"error": "Selecciona un archivo"}), 400
    datos = f.read(MAX_ARCHIVO + 1)
    if not datos or len(datos) > MAX_ARCHIVO:
        return jsonify({"error": "El archivo debe pesar menos de 10 MB"}), 400
    # Se valida el contenido real, no solo la extensión
    if datos.startswith(b"\xff\xd8\xff"):
        ext, ctype = "jpg", "image/jpeg"
    elif datos.startswith(b"\x89PNG\r\n\x1a\n"):
        ext, ctype = "png", "image/png"
    elif datos.startswith(b"%PDF"):
        ext, ctype = "pdf", "application/pdf"
    else:
        return jsonify({"error": "Formato no permitido. Sube JPG, PNG o PDF"}), 400
    ref = f"{uuid.uuid4().hex}.{ext}"
    get_repo().guardar_archivo(datos, ref, ctype)
    return jsonify({"ref": ref, "nombre": os.path.basename(f.filename)[:120]})


@app.route("/api/checkout", methods=["POST"])
def checkout():
    if not limitar("co:" + ip_cliente(), 15, 600):
        return jsonify({"error": "Demasiados intentos, espera unos minutos"}), 429
    d = request.get_json(silent=True) or {}
    try:
        resumen = armar_resumen(d.get("carrito"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    errores = validar_cliente(d.get("cliente"), d.get("envio"), resumen["necesita_envio"])
    metodo = d.get("metodo_pago")
    if not resumen["tiene_cotizacion"] and metodo not in ("mercadopago", "transbank"):
        errores["metodo_pago"] = "Elige un medio de pago"
    if errores:
        faltan = ", ".join(ETIQUETAS.get(k, "Medio de pago") for k in errores)
        return jsonify({"error": f"Completa los datos: {faltan}", "campos": errores}), 400
    orden = crear_orden(d["cliente"], d.get("envio") or {}, resumen, metodo)
    if resumen["tiene_cotizacion"]:
        notificar(orden, "cotizacion")
        return jsonify({"url": f"/pedido/{orden['id']}?t={orden['token']}"})
    return jsonify({"url": f"/pedido/{orden['id']}/pagar?metodo={metodo}&t={orden['token']}"})


# ──────────────────────────────────────────────────────────────────────────
# 8. RUTAS DE PAGO Y PEDIDO
# ──────────────────────────────────────────────────────────────────────────
def pedido_autorizado(oid):
    orden = get_repo().obtener_pedido(oid)
    if not orden or not hmac.compare_digest(orden["token"], request.args.get("t", "")):
        abort(404)
    return orden


@app.route("/pedido/<oid>")
def ver_pedido(oid):
    orden = pedido_autorizado(oid)
    return render_template("resultado.html", p=orden, estados=ESTADOS, mensaje=request.args.get("msg"))


@app.route("/pedido/<oid>/pagar")
def pagar_pedido(oid):
    orden = pedido_autorizado(oid)
    volver = f"/pedido/{oid}?t={orden['token']}"
    if orden["estado"] not in ("pendiente_pago", "pago_fallido") or orden["total"] <= 0:
        return redirect(volver)
    metodo = request.args.get("metodo")
    try:
        if metodo == "mercadopago":
            return redirect(crear_pago_mp(orden))
        if metodo == "transbank":
            url, token = crear_pago_tbk(orden)
            return render_template("tbk_redirect.html", url=url, token=token)
    except PagoError as e:
        return redirect(volver + "&msg=" + quote(str(e)))
    return redirect(volver + "&msg=" + quote("Elige un medio de pago"))


@app.route("/pago/mercadopago/retorno")
def retorno_mp():
    pid = request.args.get("payment_id") or request.args.get("collection_id")
    orden = get_repo().obtener_pedido(request.args.get("external_reference", ""))
    if not orden:
        abort(404)
    if pid and pid != "null" and MP_TOKEN:
        try:
            procesar_pago_mp(pid)
        except Exception as e:  # noqa: BLE001
            app.logger.error("MP retorno: %s", e)
    return redirect(f"/pedido/{orden['id']}?t={orden['token']}")


@app.route("/webhook/mercadopago", methods=["POST"])
def webhook_mp():
    body = request.get_json(silent=True) or {}
    tipo = request.args.get("type") or body.get("type") or request.args.get("topic")
    pid = request.args.get("data.id") or (body.get("data") or {}).get("id")
    if tipo == "payment" and pid and MP_TOKEN:
        try:
            procesar_pago_mp(pid)
        except Exception as e:  # noqa: BLE001
            app.logger.error("MP webhook: %s", e)
            return "", 500   # MP reintentará
    return "", 200


@app.route("/pago/transbank/retorno", methods=["GET", "POST"])
def retorno_tbk():
    datos = {**request.args, **request.form}
    token, anulado = datos.get("token_ws"), datos.get("TBK_TOKEN")
    if token and not anulado:
        try:
            r = _tbk().commit(token)
        except Exception as e:  # noqa: BLE001
            app.logger.error("TBK commit: %s", e)
            abort(502)
        orden = get_repo().pedido_por_numero(r.get("buy_order", ""))
        if not orden:
            abort(404)
        if (r.get("status") == "AUTHORIZED" and r.get("response_code") == 0
                and int(r.get("amount", 0)) == orden["total"]):
            marcar_pagado(orden["id"], "transbank", {
                "buy_order": r.get("buy_order"), "autorizacion": r.get("authorization_code"),
                "tarjeta": (r.get("card_detail") or {}).get("card_number"),
                "tipo": r.get("payment_type_code")})
        else:
            registrar_fallo(orden["id"], "transbank", f"codigo {r.get('response_code')}")
    else:  # el cliente anuló o expiró el pago en Webpay
        orden = get_repo().pedido_por_numero(datos.get("TBK_ORDEN_COMPRA", ""))
        if not orden:
            abort(404)
        registrar_fallo(orden["id"], "transbank", "Pago anulado o expirado")
    orden = get_repo().obtener_pedido(orden["id"])
    return redirect(f"/pedido/{orden['id']}?t={orden['token']}")


# ──────────────────────────────────────────────────────────────────────────
# 9. PANEL BLACK STUDIO Z
# ──────────────────────────────────────────────────────────────────────────
def admin_requerido(f):
    @wraps(f)
    def interno(*a, **k):
        if not session.get("admin"):
            return jsonify({"error": "Sesión expirada, vuelve a ingresar"}), 401
        return f(*a, **k)
    return interno


@app.route("/black-studioz")
def admin_panel():
    logueado = bool(session.get("admin"))
    return render_template("admin.html", logueado=logueado, configurado=bool(ADMIN_PASSWORD),
                           estados=ESTADOS, transportistas=TRANSPORTISTAS,
                           almacenamiento=get_repo().nombre if logueado else "")


@app.route("/black-studioz/login", methods=["POST"])
def admin_login():
    if not ADMIN_PASSWORD:
        return jsonify({"error": "Define ADMIN_PASSWORD en el archivo .env"}), 503
    if not limitar("login:" + ip_cliente(), 5, 300):
        return jsonify({"error": "Demasiados intentos. Espera 5 minutos"}), 429
    clave = (request.get_json(silent=True) or {}).get("clave", "")
    if not hmac.compare_digest(str(clave).encode(), ADMIN_PASSWORD.encode()):
        return jsonify({"error": "Clave incorrecta"}), 401
    session.clear()
    session.permanent = True
    session["admin"] = True
    return jsonify({"ok": True})


@app.route("/black-studioz/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/black-studioz/api/pedidos")
@admin_requerido
def admin_pedidos():
    pedidos = get_repo().pedidos()
    pagados = [p for p in pedidos if p["estado"] in ESTADOS_PAGADOS]
    resumen = {
        "ventas": sum(p["total"] for p in pagados),
        "costos": sum(i.get("costo_total", 0) for p in pagados for i in p["items"]),
        "ganancia": sum(i.get("ganancia_total", 0) for p in pagados for i in p["items"]),
        "por_atender": sum(1 for p in pedidos if p["estado"] in ("pagado", "por_cotizar")),
        "pedidos": len(pedidos),
    }
    lista = [{"id": p["id"], "numero": p["numero"], "creado": p["creado"], "estado": p["estado"],
              "cliente": p["cliente"]["nombre"], "total": p["total"], "items": len(p["items"]),
              "metodo": p["pago"].get("metodo"),
              "envios": [t["nombre"] for t in p["despacho"]["transportistas"]]} for p in pedidos]
    return jsonify({"resumen": resumen, "pedidos": lista})


@app.route("/black-studioz/api/pedidos/<oid>", methods=["GET", "POST"])
@admin_requerido
def admin_pedido(oid):
    orden = get_repo().obtener_pedido(oid)
    if not orden:
        return jsonify({"error": "Pedido no encontrado"}), 404
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        cambios = {}
        if d.get("estado") in ESTADOS:
            cambios["estado"] = d["estado"]
        if "seguimiento" in d:
            cambios["despacho"] = {**orden["despacho"], "seguimiento": str(d["seguimiento"]).strip()[:80]}
        if cambios:
            get_repo().actualizar_pedido(oid, cambios)
        orden = get_repo().obtener_pedido(oid)
    for it in orden["items"]:
        for a in it.get("archivos", []):
            try:
                a["url"] = get_repo().url_archivo(a["ref"])
            except Exception:  # noqa: BLE001
                a["url"] = ""
    return jsonify(orden)


@app.route("/black-studioz/api/pedidos/<oid>/cotizar", methods=["POST"])
@admin_requerido
def admin_cotizar(oid):
    """Ponle precio a los ítems 'por cotizar' y envíale al cliente el link para pagar."""
    orden = get_repo().obtener_pedido(oid)
    if not orden:
        return jsonify({"error": "Pedido no encontrado"}), 404
    precios = (request.get_json(silent=True) or {}).get("precios", {})
    try:
        for idx, it in enumerate(orden["items"]):
            if it.get("por_cotizar"):
                datos = precios.get(str(idx)) or {}
                precio = _entero(datos.get("precio"), f"El precio del ítem {idx + 1}", 1)
                costo = _entero(datos.get("costo", 0), f"El costo del ítem {idx + 1}", 0)
                it.update(subtotal=precio, precio_unitario=round(precio / it["cantidad"]),
                          costo_total=costo, ganancia_total=precio - costo, por_cotizar=False)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    recalcular_orden(orden)
    get_repo().actualizar_pedido(oid, {
        "items": orden["items"], "estado": "pendiente_pago", "subtotal": orden["subtotal"],
        "total": orden["total"], "neto": orden["neto"], "iva": orden["iva"],
        "pago": {"metodo": "pendiente", "estado": "pendiente"}})
    orden = get_repo().obtener_pedido(oid)
    notificar(orden, "cotizado")
    return jsonify({"ok": True, "link": f"{base_url()}/pedido/{oid}?t={orden['token']}",
                    "email_enviado": get_repo().obtener_pedido(oid)["email_enviado"]})


def normalizar_producto(d: dict) -> dict:
    """Valida lo que escribes en el panel antes de poner algo a la venta."""
    nombre = _texto(d.get("nombre"), "el nombre del producto", 2, 80)
    categoria = _texto(d.get("categoria"), "la categoría", 2, 40)
    tamanos = [str(t).strip() for t in d.get("tamanos", []) if str(t).strip()]
    if not tamanos:
        raise ValueError("Agrega al menos un tamaño")
    cantidades = sorted({_entero(c, "Una de las cantidades") for c in d.get("cantidades", [])})
    if not cantidades:
        raise ValueError("Agrega al menos una cantidad")
    materiales = {}
    for nombre_m, mult in (d.get("materiales") or {}).items():
        try:
            mult = float(mult)
        except (TypeError, ValueError):
            raise ValueError(f"Multiplicador inválido en «{nombre_m}»") from None
        if mult <= 0 or not str(nombre_m).strip():
            raise ValueError("Cada material necesita nombre y multiplicador mayor a 0")
        materiales[str(nombre_m).strip()] = mult
    if not materiales:
        raise ValueError("Agrega al menos un material")
    try:
        costo, ganancia = float(d.get("costo_unitario", 0)), float(d.get("ganancia_unitaria", 0))
    except (TypeError, ValueError):
        raise ValueError("Costo y ganancia deben ser números") from None
    if costo < 0 or ganancia < 0:
        raise ValueError("Costo y ganancia no pueden ser negativos")
    activo = bool(d.get("activo", True))
    if activo and costo + ganancia <= 0:
        raise ValueError("Para activar el producto, el precio (costo + ganancia) debe ser mayor a 0")
    envio = d.get("envio") if d.get("envio") in TRANSPORTISTAS else "correos"
    return {"nombre": nombre, "categoria": categoria, "tamanos": tamanos, "cantidades": cantidades,
            "materiales": materiales, "costo_unitario": costo, "ganancia_unitaria": ganancia,
            "envio": envio, "activo": activo,
            "imagen": str(d.get("imagen") or "/static/img/stickers.png").strip()[:300]}


def _slug(texto):
    s = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or uuid.uuid4().hex[:8]


@app.route("/black-studioz/api/productos", methods=["GET", "POST"])
@admin_requerido
def admin_productos():
    repo = get_repo()
    if request.method == "POST":
        try:
            prod = normalizar_producto(request.get_json(silent=True) or {})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        pid, existentes = _slug(prod["nombre"]), repo.productos()
        while pid in existentes:
            pid += "-" + uuid.uuid4().hex[:3]
        repo.guardar_producto(pid, prod)
        return jsonify({"ok": True, "id": pid})
    return jsonify(repo.productos())


@app.route("/black-studioz/api/productos/<pid>", methods=["PUT", "DELETE"])
@admin_requerido
def admin_producto(pid):
    repo = get_repo()
    if pid not in repo.productos():
        return jsonify({"error": "Producto no encontrado"}), 404
    if request.method == "DELETE":
        repo.borrar_producto(pid)   # los pedidos antiguos conservan su propia copia del detalle
        return jsonify({"ok": True})
    try:
        repo.guardar_producto(pid, normalizar_producto(request.get_json(silent=True) or {}))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True})


@app.route("/black-studioz/api/config", methods=["GET", "POST"])
@admin_requerido
def admin_config():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            cfg = {f"envio_{c}": _entero(d.get(f"envio_{c}"), f"El envío {n}", 0, 100000)
                   for c, n in TRANSPORTISTAS.items()}
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        get_repo().guardar_config(cfg)
    return jsonify(get_repo().config())


@app.route("/black-studioz/archivo/<ref>")
@admin_requerido
def admin_archivo(ref):
    if not re.fullmatch(r"[a-f0-9]{32}\.(jpg|png|pdf)", ref) or get_repo().nombre != "local":
        abort(404)
    return send_from_directory(UPLOAD_DIR, ref)


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "0") == "1")
