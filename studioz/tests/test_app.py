"""Pruebas de Studio Z.  Ejecutar:  python -m unittest discover -s tests -v"""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ.update(STUDIOZ_DATA_DIR=TMP, ADMIN_PASSWORD="clave-test", SECRET_KEY="x",
                  FIREBASE_CREDENTIALS="", SMTP_HOST="", MP_ACCESS_TOKEN="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as studioz  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50
CLIENTE = {"nombre": "Ana Pérez", "email": "ana@correo.cl", "telefono": "+56 9 1234 5678", "rut": ""}
ENVIO = {"direccion": "Av. Siempre Viva 123", "comuna": "Ñuñoa", "region": "Metropolitana de Santiago"}


def sticker(cantidad=20, material="Papel adhesivo normal", **extra):
    return {"tipo": "producto", "producto_id": "stickers", "tamano": "5 x 5 cm",
            "material": material, "cantidad": cantidad, **extra}


class Base(unittest.TestCase):
    def setUp(self):
        studioz._repo = None
        studioz._hits.clear()
        for f in Path(TMP).glob("*.json"):
            f.unlink()
        self.c = studioz.app.test_client()

    def login(self):
        r = self.c.post("/black-studioz/login", json={"clave": "clave-test"})
        self.assertEqual(r.status_code, 200)


class TestPrecios(Base):
    """Los precios deben coincidir con tus tablas originales."""
    def precio(self, pid, cantidad, tamano, material):
        r = self.c.post("/api/calcular-precio", json={"producto_id": pid, "cantidad": cantidad,
                                                       "tamano": tamano, "material": material})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def test_stickers_20_unidades(self):
        self.assertEqual(self.precio("stickers", 20, "5 x 5 cm", "Papel adhesivo normal")["total"], 2000)

    def test_tarjetas_18_unidades(self):
        self.assertEqual(self.precio("tarjetas", 18, "9 x 5 cm (Estándar)", "Couché 300g (Tiro)")["total"], 1500)

    def test_dtf_1_metro(self):
        self.assertEqual(self.precio("dtf", 1, "58 x 100 cm (1 Metro)", "Film DTF Textil (Solo impresión)")["total"], 3375)

    def test_material_extra_fuerte_suma_25(self):
        self.assertEqual(self.precio("stickers", 20, "5 x 5 cm", "Papel adhesivo extra fuerte")["total"], 2500)

    def test_valores_invalidos_rechazados(self):
        r = self.c.post("/api/calcular-precio", json={"producto_id": "stickers", "cantidad": 7,
                                                       "tamano": "5 x 5 cm", "material": "Papel adhesivo normal"})
        self.assertEqual(r.status_code, 400)

    def test_producto_desactivado_no_se_vende(self):
        r = self.c.post("/api/resumen", json={"carrito": [{"tipo": "producto", "producto_id": "polera",
                       "tamano": "M", "material": "Algodón", "cantidad": 1}]})
        self.assertEqual(r.status_code, 400)


class TestValidacion(Base):
    def test_rut(self):
        self.assertTrue(studioz.validar_rut("11.111.111-1"))
        self.assertFalse(studioz.validar_rut("11.111.111-2"))

    def test_faltan_datos_dice_completa_los_datos(self):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "cliente": {}, "envio": {},
                                               "metodo_pago": "transbank"})
        self.assertEqual(r.status_code, 400)
        d = r.get_json()
        self.assertTrue(d["error"].startswith("Completa los datos"))
        for campo in ("nombre", "email", "telefono", "direccion", "comuna", "region"):
            self.assertIn(campo, d["campos"])

    def test_email_y_telefono_invalidos(self):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "metodo_pago": "transbank",
                        "cliente": {**CLIENTE, "email": "no-es-correo", "telefono": "123"}, "envio": ENVIO})
        self.assertEqual(set(r.get_json()["campos"]), {"email", "telefono"})

    def test_sin_medio_de_pago(self):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "cliente": CLIENTE, "envio": ENVIO})
        self.assertIn("metodo_pago", r.get_json()["campos"])

    def test_carrito_vacio(self):
        r = self.c.post("/api/checkout", json={"carrito": [], "cliente": CLIENTE, "envio": ENVIO})
        self.assertEqual(r.status_code, 400)

    def test_personalizado_incompleto(self):
        r = self.c.post("/api/resumen", json={"carrito": [{"tipo": "personalizado", "producto": "Taza",
                                                           "tamano": "", "cantidad": 5, "material": "Cerámica"}]})
        self.assertEqual(r.status_code, 400)

    def test_servicio_sin_envio_no_pide_direccion(self):
        item = {"tipo": "diseno", "opcion": "Diseño de logo", "tamano": "Personalizado"}
        r = self.c.post("/api/checkout", json={"carrito": [item], "cliente": CLIENTE, "metodo_pago": "transbank"})
        self.assertEqual(r.status_code, 200, r.get_json())


class TestArchivos(Base):
    def subir(self, nombre, datos):
        return self.c.post("/api/subir-archivo", data={"archivo": (io.BytesIO(datos), nombre)},
                           content_type="multipart/form-data")

    def test_png_ok(self):
        self.assertEqual(self.subir("logo.png", PNG).status_code, 200)

    def test_exe_disfrazado_rechazado(self):
        self.assertEqual(self.subir("virus.png", b"MZ\x90\x00 malo").status_code, 400)

    def test_archivo_grande_rechazado(self):
        self.assertEqual(self.subir("a.pdf", b"%PDF" + b"0" * (11 * 1024 * 1024)).status_code, 400)


class TestEnvioYPedido(Base):
    def test_impreso_usa_correos(self):
        r = self.c.post("/api/resumen", json={"carrito": [sticker()]}).get_json()
        self.assertEqual([e["clave"] for e in r["envios"]], ["correos"])
        self.assertEqual(r["total"], 2000 + 3500)

    def test_polera_usa_bluexpress_y_mixto_suma_ambos(self):
        self.login()
        pol = {"nombre": "Polera Z", "categoria": "Estampados", "tamanos": ["M"], "cantidades": [1, 2],
               "materiales": {"Algodón": 1}, "costo_unitario": 6000, "ganancia_unitaria": 4000,
               "envio": "bluex", "activo": True}
        pid = self.c.post("/black-studioz/api/productos", json=pol).get_json()["id"]
        item = {"tipo": "producto", "producto_id": pid, "tamano": "M", "material": "Algodón", "cantidad": 1}
        r = self.c.post("/api/resumen", json={"carrito": [item]}).get_json()
        self.assertEqual([e["nombre"] for e in r["envios"]], ["Bluexpress"])
        r = self.c.post("/api/resumen", json={"carrito": [item, sticker()]}).get_json()
        self.assertEqual({e["clave"] for e in r["envios"]}, {"bluex", "correos"})
        self.assertEqual(r["total"], 10000 + 2000 + 4500 + 3500)

    def test_checkout_guarda_pedido_y_redirige_al_pago(self):
        ref = self.c.post("/api/subir-archivo", data={"archivo": (io.BytesIO(PNG), "a.png")},
                          content_type="multipart/form-data").get_json()
        r = self.c.post("/api/checkout", json={"carrito": [sticker(archivos=[ref], notas="Fondo negro")],
                        "cliente": CLIENTE, "envio": ENVIO, "metodo_pago": "transbank"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn("/pagar?metodo=transbank", r.get_json()["url"])
        self.login()
        pedidos = self.c.get("/black-studioz/api/pedidos").get_json()
        self.assertEqual(len(pedidos["pedidos"]), 1)
        det = self.c.get("/black-studioz/api/pedidos/" + pedidos["pedidos"][0]["id"]).get_json()
        self.assertEqual(det["items"][0]["archivos"][0]["nombre"], "a.png")
        self.assertEqual(det["total"], 5500)

    def test_el_cliente_no_puede_manipular_precios(self):
        r = self.c.post("/api/resumen", json={"carrito": [sticker(precio_unitario=1, subtotal=1)]}).get_json()
        self.assertEqual(r["subtotal"], 2000)

    def test_pago_aprobado_marca_pagado_una_sola_vez(self):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "cliente": CLIENTE, "envio": ENVIO,
                                               "metodo_pago": "transbank"}).get_json()
        oid = r["url"].split("/")[2]
        with mock.patch.object(studioz, "notificar") as n:
            studioz.marcar_pagado(oid, "transbank", {"autorizacion": "123"})
            studioz.marcar_pagado(oid, "transbank", {"autorizacion": "123"})
            self.assertEqual(n.call_count, 1)
        self.assertEqual(studioz.get_repo().obtener_pedido(oid)["estado"], "pagado")

    def test_pagina_de_pedido_exige_token_y_muestra_boleta(self):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "cliente": CLIENTE, "envio": ENVIO,
                                               "metodo_pago": "mercadopago"}).get_json()
        oid = r["url"].split("/")[2]
        self.assertEqual(self.c.get(f"/pedido/{oid}?t=malo").status_code, 404)
        orden = studioz.get_repo().obtener_pedido(oid)
        html = self.c.get(f"/pedido/{oid}?t={orden['token']}").get_data(as_text=True)
        self.assertIn(orden["numero"], html)
        self.assertIn("Correos de Chile", html)
        self.assertIn("$5.500", html)

    def test_cotizacion_personalizada_flujo_completo(self):
        item = {"tipo": "personalizado", "producto": "Tote bag", "tamano": "35x40", "cantidad": 10,
                "material": "Algodón crudo", "envio": "bluex"}
        r = self.c.post("/api/checkout", json={"carrito": [item], "cliente": CLIENTE, "envio": ENVIO})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.login()
        pid = self.c.get("/black-studioz/api/pedidos").get_json()["pedidos"][0]["id"]
        self.assertEqual(self.c.get("/black-studioz/api/pedidos/" + pid).get_json()["estado"], "por_cotizar")
        mala = self.c.post(f"/black-studioz/api/pedidos/{pid}/cotizar", json={"precios": {"0": {"precio": "abc"}}})
        self.assertEqual(mala.status_code, 400)
        ok = self.c.post(f"/black-studioz/api/pedidos/{pid}/cotizar", json={"precios": {"0": {"precio": 30000, "costo": 18000}}})
        self.assertEqual(ok.status_code, 200)
        det = self.c.get("/black-studioz/api/pedidos/" + pid).get_json()
        self.assertEqual((det["estado"], det["total"]), ("pendiente_pago", 30000 + 4500))


class TestPagos(Base):
    def crear(self, metodo):
        r = self.c.post("/api/checkout", json={"carrito": [sticker()], "cliente": CLIENTE, "envio": ENVIO,
                                               "metodo_pago": metodo}).get_json()
        return r["url"]

    def test_redirige_a_mercadopago(self):
        with mock.patch.object(studioz, "crear_pago_mp", return_value="https://mp.test/pagar"):
            r = self.c.get(self.crear("mercadopago"))
        self.assertEqual(r.headers["Location"], "https://mp.test/pagar")

    def test_webpay_autoenvia_token(self):
        with mock.patch.object(studioz, "crear_pago_tbk", return_value=("https://tbk.test/init", "TOK123")):
            html = self.c.get(self.crear("transbank")).get_data(as_text=True)
        self.assertIn("https://tbk.test/init", html)
        self.assertIn("TOK123", html)

    def test_error_de_pasarela_vuelve_con_mensaje(self):
        with mock.patch.object(studioz, "crear_pago_mp", side_effect=studioz.PagoError("Mercado Pago aún no está configurado")):
            r = self.c.get(self.crear("mercadopago"))
        self.assertIn("msg=", r.headers["Location"])

    def test_retorno_webpay_aprobado(self):
        oid = self.crear("transbank").split("/")[2]
        orden = studioz.get_repo().obtener_pedido(oid)
        resp = {"status": "AUTHORIZED", "response_code": 0, "amount": orden["total"],
                "buy_order": orden["numero"], "authorization_code": "9999", "card_detail": {"card_number": "6623"}}
        tx = mock.Mock(commit=mock.Mock(return_value=resp))
        with mock.patch.object(studioz, "_tbk", return_value=tx), mock.patch.object(studioz, "notificar"):
            r = self.c.post("/pago/transbank/retorno", data={"token_ws": "abc"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(studioz.get_repo().obtener_pedido(oid)["estado"], "pagado")

    def test_retorno_webpay_monto_distinto_no_paga(self):
        oid = self.crear("transbank").split("/")[2]
        orden = studioz.get_repo().obtener_pedido(oid)
        resp = {"status": "AUTHORIZED", "response_code": 0, "amount": 1, "buy_order": orden["numero"]}
        with mock.patch.object(studioz, "_tbk", return_value=mock.Mock(commit=mock.Mock(return_value=resp))):
            self.c.post("/pago/transbank/retorno", data={"token_ws": "abc"})
        self.assertEqual(studioz.get_repo().obtener_pedido(oid)["estado"], "pago_fallido")

    def test_webpay_anulado_por_el_cliente(self):
        oid = self.crear("transbank").split("/")[2]
        numero = studioz.get_repo().obtener_pedido(oid)["numero"]
        self.c.post("/pago/transbank/retorno", data={"TBK_TOKEN": "t", "TBK_ORDEN_COMPRA": numero})
        self.assertEqual(studioz.get_repo().obtener_pedido(oid)["estado"], "pago_fallido")


class TestAdmin(Base):
    def test_exige_login(self):
        for url in ("/black-studioz/api/pedidos", "/black-studioz/api/productos", "/black-studioz/api/config"):
            self.assertEqual(self.c.get(url).status_code, 401)

    def test_clave_incorrecta_y_bloqueo(self):
        for _ in range(5):
            self.assertEqual(self.c.post("/black-studioz/login", json={"clave": "mala"}).status_code, 401)
        self.assertEqual(self.c.post("/black-studioz/login", json={"clave": "clave-test"}).status_code, 429)

    def test_agregar_editar_y_quitar_producto(self):
        self.login()
        datos = {"nombre": "Stickers Vinilo", "categoria": "Stickers", "tamanos": ["5 x 5 cm"], "cantidades": [10, 20],
                 "materiales": {"Vinilo": 1.5}, "costo_unitario": 60, "ganancia_unitaria": 90, "envio": "correos", "activo": True}
        pid = self.c.post("/black-studioz/api/productos", json=datos).get_json()["id"]
        tienda = self.c.get("/api/catalogo").get_json()["productos"]
        self.assertIn(pid, [p["id"] for p in tienda])
        self.assertEqual(self.c.post("/api/calcular-precio", json={"producto_id": pid, "cantidad": 10,
                         "tamano": "5 x 5 cm", "material": "Vinilo"}).get_json()["precio_unitario"], 225)
        datos["costo_unitario"], datos["ganancia_unitaria"] = 100, 200
        self.assertEqual(self.c.put("/black-studioz/api/productos/" + pid, json=datos).status_code, 200)
        self.assertEqual(self.c.post("/api/calcular-precio", json={"producto_id": pid, "cantidad": 10,
                         "tamano": "5 x 5 cm", "material": "Vinilo"}).get_json()["precio_unitario"], 450)
        self.assertEqual(self.c.delete("/black-studioz/api/productos/" + pid).status_code, 200)
        self.assertNotIn(pid, [p["id"] for p in self.c.get("/api/catalogo").get_json()["productos"]])

    def test_producto_incompleto_o_sin_precio(self):
        self.login()
        self.assertEqual(self.c.post("/black-studioz/api/productos", json={"nombre": "X"}).status_code, 400)
        malo = {"nombre": "Algo", "categoria": "Cat", "tamanos": ["M"], "cantidades": [1], "materiales": {"A": 1},
                "costo_unitario": 0, "ganancia_unitaria": 0, "activo": True}
        self.assertEqual(self.c.post("/black-studioz/api/productos", json=malo).status_code, 400)

    def test_cambiar_costo_de_envio(self):
        self.login()
        self.c.post("/black-studioz/api/config", json={"envio_correos": 2990, "envio_bluex": 5990})
        r = self.c.post("/api/resumen", json={"carrito": [sticker()]}).get_json()
        self.assertEqual(r["envio_costo"], 2990)

    def test_panel_y_tienda_cargan(self):
        self.assertIn("Black Studio Z", self.c.get("/").get_data(as_text=True))
        self.assertIn("Clave de acceso", self.c.get("/black-studioz").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
