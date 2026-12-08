import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from flask import Flask, jsonify, request, send_from_directory

from calculadora_biprimos_2 import generar_biprimos_teorema2

app = Flask(__name__, static_folder=None)

PAYPAL_CLIENT_ID = (
    os.environ.get(
        "PAYPAL_CLIENT_ID",
        "BAAbXunz5uFwPkv1uOP92gm9SJj6WRIX4cUT_ItPE97o7VmcUnGo91QA1TIGSAI_JwjaY_xDTmtCOQLEBc",
    )
    or ""
).strip()
PAYPAL_SECRET = (os.environ.get("PAYPAL_SECRET") or "").strip()
PAYPAL_API_BASE = (os.environ.get("PAYPAL_API_BASE") or "https://api-m.paypal.com").strip()
CODE_SECRET = (os.environ.get("CODE_SECRET") or "").strip()
MONTO_ESPERADO = (os.environ.get("MONTO_ESPERADO") or "1.00").strip()

# Vigencia fija: 3 minutos (180 segundos)
TTL_CODIGOS_SEGUNDOS = int(os.environ.get("TTL_CODIGOS_SEGUNDOS", "180"))

# Registro en memoria de códigos emitidos: {codigo: timestamp_expiracion}
CODIGOS_EMITIDOS = {}


def _clave_firma() -> bytes:
    if CODE_SECRET:
        return CODE_SECRET.encode("utf-8")
    if PAYPAL_SECRET:
        return hashlib.sha256(f"code-secret:{PAYPAL_SECRET}".encode("utf-8")).digest()
    raise RuntimeError("Falta configurar CODE_SECRET o PAYPAL_SECRET en el entorno.")


def _generar_codigo_desde_orden(order_id: str) -> str:
    digest = (
        hmac.new(
            _clave_firma(),
            f"teorema2:{order_id}".encode("utf-8"),
            hashlib.sha256,
        )
        .hexdigest()[:16]
        .upper()
    )
    return f"TC2-{digest}"


def _limpiar_codigos_vencidos(ahora: float) -> None:
    vencidos = [cod for cod, exp in CODIGOS_EMITIDOS.items() if exp <= ahora]
    for cod in vencidos:
        CODIGOS_EMITIDOS.pop(cod, None)


def _registrar_codigo_acceso(codigo: str) -> float:
    ahora = time.time()
    _limpiar_codigos_vencidos(ahora)
    expiracion = ahora + TTL_CODIGOS_SEGUNDOS
    CODIGOS_EMITIDOS[codigo] = expiracion
    return expiracion


def _validar_codigo_acceso(codigo: str) -> bool:
    codigo = (codigo or "").strip().upper()
    if not codigo.startswith("TC2-") or len(codigo) != 20:
        return False
    ahora = time.time()
    _limpiar_codigos_vencidos(ahora)
    exp = CODIGOS_EMITIDOS.get(codigo)
    return exp is not None and exp > ahora


def _obtener_token_paypal() -> str:
    if not PAYPAL_CLIENT_ID or not PAYPAL_SECRET:
        raise RuntimeError("Faltan PAYPAL_CLIENT_ID o PAYPAL_SECRET en el servidor.")

    auth_url = f"{PAYPAL_API_BASE.rstrip('/')}/v1/oauth2/token"
    credenciales = base64.b64encode(
        f"{PAYPAL_CLIENT_ID}:{PAYPAL_SECRET}".encode("utf-8")
    ).decode("ascii")

    req = urllib.request.Request(
        auth_url,
        data=b"grant_type=client_credentials",
        method="POST",
    )
    req.add_header("Authorization", f"Basic {credenciales}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            token = payload.get("access_token")
            if not token:
                raise RuntimeError("PayPal no devolvió access_token.")
            return token
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Error HTTP de PayPal al autenticar ({exc.code}): {detalle}") from exc


def _verificar_orden_paypal(order_id: str) -> bool:
    token = _obtener_token_paypal()
    url = f"{PAYPAL_API_BASE.rstrip('/')}/v2/checkout/orders/{order_id}"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {token}")

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            orden = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Error HTTP de PayPal al consultar orden ({exc.code}): {detalle}") from exc

    if orden.get("status") != "COMPLETED":
        return False

    unidades = orden.get("purchase_units") or []
    try:
        monto_esperado_num = round(float(MONTO_ESPERADO), 2)
    except ValueError:
        monto_esperado_num = 1.00

    for unidad in unidades:
        monto_raw = ((unidad.get("amount") or {}).get("value")) or ""
        moneda = ((unidad.get("amount") or {}).get("currency_code")) or ""
        try:
            monto_ok = round(float(monto_raw), 2) == monto_esperado_num
        except ValueError:
            monto_ok = False
        if moneda == "USD" and monto_ok:
            return True
    return False


@app.get("/")
def inicio():
    return send_from_directory(".", "index.html")


@app.get("/styles.css")
def estilos():
    return send_from_directory(".", "styles.css")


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
            monto_fmt = f"{round(float(MONTO_ESPERADO), 2):.2f}"
            return jsonify(
                {"error": f"El pago no figura como completado por ${monto_fmt} USD."}
            ), 400
        codigo = _generar_codigo_desde_orden(order_id)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500
    except Exception as exc:
        return jsonify({"error": f"No se pudo verificar el pago: {exc}"}), 500

    _registrar_codigo_acceso(codigo)
    return jsonify({"codigo": codigo, "expires_in": TTL_CODIGOS_SEGUNDOS})


@app.post("/api/generar")
def generar():
    datos = request.get_json(silent=True) or {}
    codigo = (datos.get("codigo") or "").strip()

    if not _validar_codigo_acceso(codigo):
        return jsonify({"error": "Código de acceso inválido, vencido o no registrado."}), 401

    try:
        resultado = generar_biprimos_teorema2()
        return jsonify(resultado)
    except Exception as exc:
        return jsonify({"error": f"Error durante el cálculo: {exc}"}), 500


if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=puerto)
