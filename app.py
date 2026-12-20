import hmac
import logging
import secrets
import sys
import os
from urllib.parse import urlparse
from flask import Flask, request, jsonify
import configuracao
from rotas.geral import bp_geral
from rotas.publicacao import bp_publicacao
from rotas.configuracao import bp_configuracao
from rotas.categorias import bp_categorias

# Configuração de logging profissional
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Determinar os caminhos de templates e estáticos (compatível com PyInstaller)
if getattr(sys, 'frozen', False):
    # Se estiver rodando como executável compilado (.exe) pelo PyInstaller
    diretorio_templates = os.path.join(sys._MEIPASS, 'modelos')
    diretorio_estatico = os.path.join(sys._MEIPASS, 'estatico')
else:
    # Se estiver rodando em desenvolvimento (.py)
    diretorio_templates = 'modelos'
    diretorio_estatico = 'estatico'

# Inicializar Flask com as pastas personalizadas e traduzidas
app = Flask(
    __name__,
    template_folder=diretorio_templates,
    static_folder=diretorio_estatico,
    static_url_path='/estatico'
)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.config["API_AUTH_TOKEN"] = secrets.token_urlsafe(32)

_HOSTS_LOCAIS_PERMITIDOS = frozenset({"127.0.0.1", "localhost", "::1"})


def _extrair_hostname(valor_host):
    if not valor_host:
        return ""
    host = valor_host.strip().lower()
    if host.startswith("["):
        fim = host.find("]")
        return host[1:fim] if fim != -1 else ""
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


@app.before_request
def validar_seguranca_requisicao():
    """Bloqueia DNS rebinding, CSRF cross-origin e acessos sem token de sessão local."""
    host_req = _extrair_hostname(request.host)
    if host_req not in _HOSTS_LOCAIS_PERMITIDOS:
        return jsonify({"success": False, "message": "Host não permitido."}), 403

    sec_fetch_site = request.headers.get("Sec-Fetch-Site", "").strip().lower()
    if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
        return jsonify({"success": False, "message": "Origem da requisição bloqueada."}), 403

    origin = request.headers.get("Origin", "").strip()
    if origin:
        if origin.lower() == "null":
            return jsonify({"success": False, "message": "Origin inválido."}), 403
        parsed_origin = urlparse(origin)
        if parsed_origin.scheme.lower() not in {"http", "https"} or _extrair_hostname(parsed_origin.netloc) not in _HOSTS_LOCAIS_PERMITIDOS:
            return jsonify({"success": False, "message": "Origin não permitido."}), 403

    referer = request.headers.get("Referer", "").strip()
    if referer and request.method not in {"GET", "HEAD", "OPTIONS"}:
        parsed_ref = urlparse(referer)
        if _extrair_hostname(parsed_ref.netloc) not in _HOSTS_LOCAIS_PERMITIDOS:
            return jsonify({"success": False, "message": "Referer não permitido."}), 403

    eh_rota_publica_local = (
        request.method == "GET"
        and (
            request.path == "/"
            or request.path == "/baixar-termo"
            or request.path.startswith("/estatico/")
        )
    )
    if eh_rota_publica_local:
        return None

    token_recebido = (
        request.headers.get("X-Hisoka-Token")
        or request.headers.get("X-CSRF-Token")
        or ""
    ).strip()
    token_esperado = app.config.get("API_AUTH_TOKEN", "")
    if not token_esperado or not hmac.compare_digest(token_recebido, token_esperado):
        return jsonify({"success": False, "message": "Token de autenticação ausente ou inválido."}), 401
    return None


@app.after_request
def adicionar_cabecalhos_seguranca(response):
    """Aplica cabeçalhos defensivos contra XSS, clickjacking e MIME sniffing."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob:; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'"
    )
    return response


# Registrar Blueprints das rotas modularizadas
app.register_blueprint(bp_geral)
app.register_blueprint(bp_publicacao)
app.register_blueprint(bp_configuracao)
app.register_blueprint(bp_categorias)

if __name__ == "__main__":
    logging.info(f"Iniciando o servidor local do Hisoka Push V2 em {configuracao.FLASK_HOST}:{configuracao.FLASK_PORTA}...")
    app.run(host=configuracao.FLASK_HOST, port=configuracao.FLASK_PORTA, debug=configuracao.FLASK_DEPURACAO)
