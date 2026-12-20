from flask import Blueprint, request, jsonify
import configuracao
from servicos.wordpress import cadastrar_post, verificar_slug_existente, fazer_upload_midia, consultar_posts_em_lote

bp_publicacao = Blueprint('publicacao', __name__)
MAX_BULK_ITEMS = 100
MAX_CONTENT_CHARS = 2_000_000
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

@bp_publicacao.route("/verificar-slug", methods=["GET"])
def verificar_slug():
    """
    Verifica se um slug já está em uso no WordPress.
    """
    slug = request.args.get("slug", "").strip()
    if not slug:
        return jsonify({"success": False, "message": "Parâmetro slug ausente."}), 400
        
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return jsonify({
            "success": False,
            "message": "Configurações do WordPress ausentes."
        }), 400

    existe, titulo, erro_verificacao = verificar_slug_existente(slug)
    
    return jsonify({
        "success": True,
        "existe": existe,
        "titulo": titulo,
        "erro_verificacao": erro_verificacao
    })

@bp_publicacao.route("/extract-urls", methods=["POST"])
def extrair_urls_em_lote():
    """
    Recebe uma lista de URLs brutas ou IDs e retorna os metadados (Título, Status, Link Final)
    consultando a API REST do WordPress.
    """
    import re
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return jsonify({
            "success": False,
            "message": "Configurações do WordPress ausentes."
        }), 400

    dados = request.get_json()
    if not dados or "urls" not in dados:
        return jsonify({"success": False, "message": "Nenhuma URL fornecida."}), 400

    urls_raw = dados["urls"]
    if not isinstance(urls_raw, list) or len(urls_raw) > MAX_BULK_ITEMS:
        return jsonify({"success": False, "message": f"Limite máximo de {MAX_BULK_ITEMS} URLs por lote."}), 400
    incluir_categoria_url = dados.get("incluir_categoria_url", True)
    
    ids_encontrados = []
    
    # Extrai o ID de cada linha
    for item in urls_raw:
        item = str(item).strip()
        if not item:
            continue
        
        # Tenta achar post=123 ou p=123
        match = re.search(r'(?:post=|p=)(\d+)', item)
        if match:
            ids_encontrados.append(match.group(1))
        else:
            if item.isdigit():
                ids_encontrados.append(item)
            else:
                match_id_final = re.search(r'-(\d+)/?$', item)
                if match_id_final:
                    ids_encontrados.append(match_id_final.group(1))

    ids_validos = [i for i in ids_encontrados if i]
    ids_encontrados = list(dict.fromkeys(ids_validos))
    
    if not ids_encontrados:
        return jsonify({"success": False, "message": "Nenhum ID de post válido encontrado nas URLs."}), 400

    resultados = consultar_posts_em_lote(ids_encontrados, incluir_categoria_url)
    
    return jsonify({
        "success": True,
        "resultados": resultados
    })

@bp_publicacao.route("/publish", methods=["POST"])
def publicar_artigo():
    """
    Recebe os dados do artigo em formato JSON e o cadastra no WordPress.
    """
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return jsonify({
            "success": False,
            "message": "Configurações do WordPress ausentes no arquivo .env local."
        }), 400

    dados = request.get_json()
    if not dados:
        return jsonify({"success": False, "message": "Nenhum dado recebido."}), 400

    if len(str(dados.get("content") or "")) > MAX_CONTENT_CHARS:
        return jsonify({"success": False, "message": "Conteúdo do artigo excede o limite máximo permitido."}), 400

    sucesso, mensagem, post_id, status, link = cadastrar_post(dados)
    
    if sucesso:
        return jsonify({
            "success": True,
            "message": mensagem,
            "post_id": post_id,
            "status": status,
            "link": link
        })
    else:
        return jsonify({
            "success": False,
            "message": mensagem
        }), 400

@bp_publicacao.route("/publish-bulk", methods=["POST"])
def publicar_em_lote():
    """
    Recebe uma lista de títulos e horários para agendar rascunhos em massa.
    Aplica cadência humana inteligente (lotes de 5 com pausas e resfriamento).
    """
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return jsonify({
            "success": False,
            "message": "Configurações do WordPress ausentes no arquivo .env local."
        }), 400

    dados = request.get_json()
    if not dados or "articles" not in dados:
        return jsonify({"success": False, "message": "Nenhum artigo recebido."}), 400

    artigos = dados.get("articles", [])
    if not isinstance(artigos, list) or len(artigos) == 0:
        return jsonify({"success": False, "message": "Lista de artigos inválida ou vazia."}), 400
    if len(artigos) > MAX_BULK_ITEMS:
        return jsonify({"success": False, "message": f"Limite máximo de {MAX_BULK_ITEMS} artigos por lote."}), 400

    for art in artigos:
        if len(str(art.get("content") or "")) > MAX_CONTENT_CHARS:
            return jsonify({"success": False, "message": "Conteúdo de artigo em lote excede o limite máximo permitido."}), 400

    resultados = []

    for indice, art in enumerate(artigos):
        titulo = art.get("title", "").strip()
        data_agendamento = art.get("schedule_datetime", "").strip()
        

        if not titulo:
            resultados.append({
                "title": f"Artigo #{indice+1}",
                "success": False,
                "message": "Título vazio."
            })
            continue

        conteudo_rascunho = (
            f'<!-- wp:paragraph -->\n'
            f'<p>Este é um rascunho temporário para o artigo: <strong>{titulo}</strong>. '
            f'Substitua este conteúdo no WordPress.</p>\n'
            f'<!-- /wp:paragraph -->'
        )
        
        dados_artigo = {
            "title": titulo,
            "linha_fina": art.get("linha_fina", "").strip(),
            "resumo": art.get("resumo", "").strip(),
            "content": art.get("content", "").strip() or conteudo_rascunho,
            "post_status": art.get("post_status", "draft"),
            "schedule_datetime": data_agendamento,
            "focus_keyword": art.get("focus_keyword", "").strip(),
            "meta_description": art.get("meta_description", "").strip(),
            "featured_media": art.get("featured_media")
        }
        
        sucesso, mensagem, post_id, status_pt, link = cadastrar_post(dados_artigo, rate_limit=False)

        resultados.append({
            "title": titulo,
            "success": sucesso,
            "post_id": post_id,
            "message": mensagem if sucesso else f"Erro: {mensagem}"
        })

    return jsonify({
        "success": True,
        "message": f"{sum(1 for r in resultados if r['success'])} de {len(resultados)} rascunhos criados com sucesso.",
        "results": resultados
    })

@bp_publicacao.route("/upload-media", methods=["POST"])
def upload_media():
    """
    Recebe uma imagem enviada via multipart/form-data e seus metadados,
    fazendo o upload para o WordPress.
    """
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return jsonify({
            "success": False,
            "message": "Configurações do WordPress ausentes no arquivo .env local."
        }), 400
        
    # Verificar se o arquivo foi enviado
    if 'file' not in request.files:
        return jsonify({"success": False, "message": "Nenhum arquivo enviado na requisição."}), 400
        
    file = request.files['file']
    if file.filename == '':
        return jsonify({"success": False, "message": "Nome do arquivo vazio."}), 400
        
    title = request.form.get("title", "").strip()
    alt_text = request.form.get("alt_text", "").strip()
    caption = request.form.get("caption", "").strip()
    description = request.form.get("description", "").strip()
    
    # Ler arquivo com limite estrito de memória
    bytes_arquivo = file.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(bytes_arquivo) > MAX_UPLOAD_BYTES:
        return jsonify({"success": False, "message": "Arquivo excede o tamanho máximo de 10 MB."}), 413
    mime_type = file.content_type or "image/jpeg"
    nome_arquivo = file.filename
    
    metadados = {
        "title": title,
        "alt_text": alt_text,
        "caption": caption,
        "description": description
    }
    
    sucesso, mensagem, media_id, media_url = fazer_upload_midia(nome_arquivo, bytes_arquivo, mime_type, metadados)
    
    if sucesso:
        return jsonify({
            "success": True,
            "message": mensagem,
            "media_id": media_id,
            "media_url": media_url
        })
    else:
        return jsonify({
            "success": False,
            "message": mensagem
        }), 400
