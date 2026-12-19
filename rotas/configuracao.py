from flask import Blueprint, request, jsonify
import configuracao
from servicos.wordpress import testar_conexao_wordpress

bp_configuracao = Blueprint('configuracao_rotas', __name__)

@bp_configuracao.route("/api/profiles", methods=["GET"])
def listar_perfis():
    """
    Retorna a lista de perfis disponíveis e o ID do perfil ativo.
    """
    configuracao.carregar_configuracoes()
    todos = configuracao.obter_todos_perfis()
    return jsonify({
        "success": True,
        "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
        "perfis": todos.get("perfis", [])
    })

@bp_configuracao.route("/api/profiles/select", methods=["POST"])
def selecionar_perfil():
    """
    Alterna o perfil de configuração ativo no sistema.
    """
    dados = request.get_json()
    if not dados or "profile_id" not in dados:
        return jsonify({"success": False, "message": "ID do perfil não informado."}), 400
        
    perfil_id = dados.get("profile_id", "").strip()
    sucesso, mensagem = configuracao.selecionar_perfil_ativo(perfil_id)
    
    if sucesso:
        perfil_ativo = configuracao.obter_perfil_ativo()
        return jsonify({
            "success": True,
            "message": mensagem,
            "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
            "perfil": perfil_ativo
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
            "perfil": resultado,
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
    GET: Retorna as configurações do perfil ativo.
    POST: Salva credenciais no perfil ativo e sincroniza.
    """
    configuracao.carregar_configuracoes()
    perfil_ativo = configuracao.obter_perfil_ativo()
    
    if request.method == "POST":
        dados = request.get_json()
        if not dados:
            return jsonify({"success": False, "message": "Nenhum dado recebido."}), 400
            
        wp_url = dados.get("wp_url", "").strip().rstrip("/")
        wp_usuario = dados.get("wp_user", "").strip()
        wp_senha = dados.get("wp_app_password", "").strip()
        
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
                "perfil": res
            })
        else:
            return jsonify({"success": False, "message": str(res)}), 500
            
    # GET: Retorna dados configurados do perfil ativo
    return jsonify({
        "wp_url": configuracao.WP_URL,
        "wp_user": configuracao.WP_USUARIO,
        "wp_app_password": configuracao.WP_SENHA_APLICATIVO,
        "perfil_ativo": configuracao.PERFIL_ATIVO_ID,
        "perfil": perfil_ativo
    })

@bp_configuracao.route("/test-connection", methods=["POST"])
def testar_conexao():
    """
    Testa a conexão física com o host do WordPress usando as credenciais enviadas (ou do perfil ativo se omitidas).
    """
    dados = request.get_json() or {}
    
    wp_url = dados.get("wp_url", "").strip().rstrip("/") or configuracao.WP_URL
    wp_usuario = dados.get("wp_user", "").strip() or configuracao.WP_USUARIO
    wp_senha = dados.get("wp_app_password", "").strip() or configuracao.WP_SENHA_APLICATIVO
    
    if not wp_url or not wp_usuario or not wp_senha:
        return jsonify({"success": False, "message": "Preencha todos os campos para testar ou selecione um perfil configurado."}), 400
        
    sucesso, mensagem = testar_conexao_wordpress(wp_url, wp_usuario, wp_senha)
    
    status_code = 200 if sucesso else 401
    return jsonify({
        "success": sucesso,
        "message": mensagem
    }), status_code
