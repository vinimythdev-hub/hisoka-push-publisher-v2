from flask import Blueprint, request, jsonify
import configuracao
from servicos.wordpress import testar_conexao_wordpress

bp_configuracao = Blueprint('configuracao_rotas', __name__)


def _sanitizar_perfil_resposta(perfil):
    """Remove a senha de aplicativo em texto puro da resposta JSON, mantendo flag indicadora."""
    if not isinstance(perfil, dict):
        return {}
    copia = dict(perfil)
    copia["possui_senha"] = bool(copia.get("wp_senha_aplicativo"))
    copia["wp_senha_aplicativo"] = ""
    return copia


@bp_configuracao.route("/api/profiles", methods=["GET"])
def listar_perfis():
    """
    Retorna a lista de perfis disponíveis e o ID do perfil ativo (sem segredos em texto puro).
    """
    configuracao.carregar_configuracoes()
    todos = configuracao.obter_todos_perfis()
    perfis_sanitizados = [_sanitizar_perfil_resposta(p) for p in todos.get("perfis", [])]
    return jsonify({
        "success": True,
        "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
        "perfis": perfis_sanitizados
    })

@bp_configuracao.route("/api/profiles/select", methods=["POST"])
def selecionar_perfil():
    """
    Alterna o perfil de configuração ativo no sistema.
    """
    dados = request.get_json()
    if not dados or "profile_id" not in dados:
        return jsonify({"success": False, "message": "ID do perfil não informado."}), 400
        
    perfil_id = str(dados.get("profile_id") or "").strip()
    sucesso, mensagem = configuracao.selecionar_perfil_ativo(perfil_id)
    
    if sucesso:
        perfil_ativo = configuracao.obter_perfil_ativo()
        return jsonify({
            "success": True,
            "message": mensagem,
            "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
            "perfil": _sanitizar_perfil_resposta(perfil_ativo)
        })
    else:
        return jsonify({"success": False, "message": mensagem}), 400

@bp_configuracao.route("/api/profiles/save", methods=["POST"])
def salvar_perfil_api():
    """
    Cria ou atualiza um perfil de configuração.
    """
    dados = request.get_json()
    if not dados:
        return jsonify({"success": False, "message": "Nenhum dado recebido."}), 400
        
    sucesso, resultado = configuracao.salvar_perfil(dados)
    if sucesso:
        return jsonify({
            "success": True,
            "message": "Perfil salvo com sucesso!",
            "perfil": _sanitizar_perfil_resposta(resultado),
            "perfil_ativo": configuracao.PERFIL_ATIVO_ID
        })
    else:
        return jsonify({"success": False, "message": resultado}), 400

@bp_configuracao.route("/api/profiles/<profile_id>", methods=["DELETE"])
def excluir_perfil_api(profile_id):
    """
    Exclui um perfil de configuração específico.
    """
    sucesso, mensagem = configuracao.excluir_perfil(profile_id)
    if sucesso:
        return jsonify({
            "success": True,
            "message": mensagem,
            "perfil_ativo": configuracao.PERFIL_ATIVO_ID
        })
    else:
        return jsonify({"success": False, "message": mensagem}), 400

@bp_configuracao.route("/settings", methods=["GET", "POST"])
def gerenciar_configuracoes():
    """
    Compatibilidade legada:
    GET: Retorna as configurações do perfil ativo sem expor a senha em texto puro.
    POST: Salva credenciais no perfil ativo e sincroniza.
    """
    configuracao.carregar_configuracoes()
    perfil_ativo = configuracao.obter_perfil_ativo()
    
    if request.method == "POST":
        dados = request.get_json()
        if not dados:
            return jsonify({"success": False, "message": "Nenhum dado recebido."}), 400
            
        wp_url = str(dados.get("wp_url") or "").strip().rstrip("/")
        wp_usuario = str(dados.get("wp_user") or "").strip()
        wp_senha = str(dados.get("wp_app_password") or "").strip()
        
        if not wp_url or not wp_usuario or not wp_senha:
            return jsonify({"success": False, "message": "Todos os campos de credenciais são obrigatórios."}), 400
            
        perfil_atualizado = dict(perfil_ativo)
        perfil_atualizado["wp_url"] = wp_url
        perfil_atualizado["wp_usuario"] = wp_usuario
        perfil_atualizado["wp_senha_aplicativo"] = wp_senha
        
        sucesso, res = configuracao.salvar_perfil(perfil_atualizado)
        if sucesso:
            return jsonify({
                "success": True,
                "message": "Configurações salvas no perfil ativo com sucesso!",
                "perfil": _sanitizar_perfil_resposta(res)
            })
        else:
            return jsonify({"success": False, "message": str(res)}), 400
            
    # GET: Retorna dados configurados do perfil ativo (senha redigida)
    return jsonify({
        "wp_url": configuracao.WP_URL,
        "wp_user": configuracao.WP_USUARIO,
        "wp_app_password": "",
        "has_app_password": bool(configuracao.WP_SENHA_APLICATIVO),
        "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
        "perfil": _sanitizar_perfil_resposta(perfil_ativo)
    })

@bp_configuracao.route("/test-connection", methods=["POST"])
def testar_conexao():
    """
    Testa a conexão física com o host do WordPress sem vazar credenciais armazenadas para outra URL.
    """
    configuracao.carregar_configuracoes()
    dados = request.get_json() or {}

    wp_url_informada = str(dados.get("wp_url") or "").strip().rstrip("/")
    url_ativa = (configuracao.WP_URL or "").strip().rstrip("/")
    wp_url = wp_url_informada or url_ativa

    url_valida, msg_url = configuracao.validar_url_wordpress(wp_url, resolver_dns=False)
    if not url_valida:
        return jsonify({"success": False, "message": msg_url}), 400

    mesmo_destino_ativo = bool(url_ativa and wp_url == url_ativa)
    wp_usuario = str(dados.get("wp_user") or "").strip()
    wp_senha = str(dados.get("wp_app_password") or "").strip()

    if mesmo_destino_ativo:
        wp_usuario = wp_usuario or configuracao.WP_USUARIO
        wp_senha = wp_senha or configuracao.WP_SENHA_APLICATIVO

    if not wp_url or not wp_usuario or not wp_senha:
        return jsonify({"success": False, "message": "Preencha URL, usuário e senha de aplicativo para testar essa conexão."}), 400
        
    sucesso, mensagem = testar_conexao_wordpress(wp_url, wp_usuario, wp_senha)
    
    status_code = 200 if sucesso else 401
    return jsonify({
        "success": sucesso,
        "message": mensagem
    }), status_code
