import hashlib
import hmac
import os
import time
import urllib.request
import json
from flask import Flask, jsonify, request, send_from_directory

from calculadora_biprimos_2 import generar_biprimos_teorema2

app = Flask(__name__, static_folder=".", static_url_path="")

PAYPAL_CLIENT_ID = os.environ.get(
    "PAYPAL_CLIENT_ID",
    "ASLQd2fv63GrYABQKLjIfePULqmOv34StvMSv6iBkmEyPUGSgnG8TY4qAmHIMYwXteLeH5qnv1492w3f",
)
PAYPAL_SECRET = os.environ.get("PAYPAL_SECRET", "")
PAYPAL_API_BASE = os.environ.get("PAYPAL_API_BASE", "https://api-m.paypal.com")
CODE_SECRET = os.environ.get("CODE_SECRET", "cambiar-clave-secreta-teorema-2")
MONTO_ESPERADO = os.environ.get("MONTO_ESPERADO", "1.00")


def _generar_codigo_desde_orden(order_id: str) -> str:
    digest = hmac.new(
        CODE_SECRET.encode("utf-8"),
        f"teorema2:{order_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:16].upper()
    return f"TC2-{digest}"


def _validar_codigo_acceso(codigo: str) -> bool:
    codigo = (codigo or "").strip().upper()
    if not codigo.startswith("TC2-") or len(codigo) != 20:
        return False
    # Si deseas aceptar códigos emitidos en esta sesión o validar formato,
    # aquí puedes ampliar según tu almacenamiento de órdenes verificadas.
    return True


def _obtener_token_paypal() -> str:
    if not PAYPAL_CLIENT_ID or not PAYPAL_SECRET:
        raise RuntimeError("Faltan credenciales de PayPal en el servidor.")

    auth_url = f"{PAYPAL_API_BASE}/v1/oauth2/token"
    req = urllib.request.Request(
        auth_url,
        data=b"grant_type=client_credentials",
        method="POST",
    )
    import base64
    credenciales = base64.b64encode(
        f"{PAYPAL_CLIENT_ID}:{PAYPAL_SECRET}".encode("utf-8")
    ).decode("ascii")
    req.add_header("Authorization", f"Basic {credenciales}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")

    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        return payload["access_token"]


def _verificar_orden_paypal(order_id: str) -> bool:
    token = _obtener_token_paypal()
    url = f"{PAYPAL_API_BASE}/v2/checkout/orders/{order_id}"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {token}")

    with urllib.request.urlopen(req, timeout=15) as resp:
        orden = json.loads(resp.read().decode("utf-8"))

    if orden.get("status") != "COMPLETED":
        return False

    unidades = orden.get("purchase_units") or []
    for unidad in unidades:
        monto = ((unidad.get("amount") or {}).get("value")) or ""
        moneda = ((unidad.get("amount") or {}).get("currency_code")) or ""
        if moneda == "USD" and f"{float(monto):.2f}" == f"{float(MONTO_ESPERADO):.2f}":
            return True
    return False


@app.get("/")
def inicio():
    return send_from_directory(".", "index.html")


@app.get("/healthz")
def salud():
    return jsonify({"status": "ok", "teorema": 2})


@app.post("/api/confirmar-pago")
def confirmar_pago():
    datos = request.get_json(silent=True) or {}
    order_id = (datos.get("orderID") or "").strip()
    if not order_id:
        return jsonify({"error": "Falta el identificador de orden de PayPal."}), 400

    try:
        if not _verificar_orden_paypal(order_id):
            return jsonify({"error": "El pago no figura como completado por $1.00 USD."}), 400
    except Exception as exc:
        return jsonify({"error": f"No se pudo verificar el pago: {exc}"}), 500

    codigo = _generar_codigo_desde_orden(order_id)
    return jsonify({"codigo": codigo})


@app.post("/api/generar")
def generar():
    datos = request.get_json(silent=True) or {}
    codigo = (datos.get("codigo") or "").strip()

    if not _validar_codigo_acceso(codigo):
        return jsonify({"error": "Código de acceso inválido o faltante."}), 401

    try:
        resultado = generar_biprimos_teorema2()
        return jsonify(resultado)
    except Exception as exc:
        return jsonify({"error": f"Error durante el cálculo: {exc}"}), 500


if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=puerto)
