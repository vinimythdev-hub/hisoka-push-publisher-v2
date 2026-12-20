import os
import json
import logging
import re
import time
from io import BytesIO
from datetime import datetime, timedelta
from requests.auth import HTTPBasicAuth
from PIL import Image, ImageOps
import configuracao
import cloudscraper
import requests
import xmlrpc.client

Image.MAX_IMAGE_PIXELS = 25_000_000
_MAX_IMAGE_PIXELS = 25_000_000
_FORMATOS_IMAGEM_PERMITIDOS = frozenset({"JPEG", "PNG", "GIF", "BMP", "WEBP", "TIFF"})
_MAX_HTML_CHARS = 2_000_000
_MAX_TAG_SCAN_LEN = 16_384
_MAX_TERMOS_POR_POST = 50


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout=20, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self.timeout
        return conn


class _TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout=20, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self.timeout
        return conn


def criar_novo_scraper():
    scraper = cloudscraper.create_scraper(browser={
        'browser': 'chrome',
        'platform': 'windows',
        'desktop': True
    })
    scraper.trust_env = False
    return scraper

# Instancia global stealth do cloudscraper para reutilização de cookies e bypass de Cloudflare
_scraper = criar_novo_scraper()

def executar_requisicao_wp(metodo, url, retentativas=3, **kwargs):
    """
    Executa requisições HTTP para o WordPress com resiliência.
    Valida o destino contra SSRF e trata erros de SSL/Keep-Alive.
    """
    global _scraper

    url_valida, msg_url = configuracao.validar_url_wordpress(url, resolver_dns=True)
    if not url_valida:
        raise ValueError(msg_url)

    files_orig = kwargs.get('files')

    for tentativa in range(1, retentativas + 1):
        try:
            if tentativa > 1 and files_orig:
                for k, v in files_orig.items():
                    if isinstance(v, tuple) and len(v) >= 2:
                        file_obj = v[1]
                        if hasattr(file_obj, 'seek'):
                            file_obj.seek(0)

            if metodo.upper() == 'GET':
                resposta = _scraper.get(url, **kwargs)
            elif metodo.upper() == 'POST':
                resposta = _scraper.post(url, **kwargs)
            else:
                resposta = _scraper.request(metodo, url, **kwargs)

            return resposta
        except (requests.exceptions.SSLError, requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            logging.warning(
                f"[WP REST API] Queda de conexão/SSL na tentativa {tentativa}/{retentativas} "
                f"({configuracao.sanitizar_log(url)}): {configuracao.sanitizar_log(e)}"
            )
            if tentativa < retentativas:
                try:
                    _scraper = criar_novo_scraper()
                except Exception:
                    pass
                time.sleep(1.5 * tentativa)
            else:
                raise e

# Caminho do arquivo de cache local de categorias e tags
CAMINHO_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
CAMINHO_CACHE_TERMOS_LEGADO = os.path.join(CAMINHO_DATA_DIR, "wp_terms_cache.json")
CAMINHO_CACHE_TERMOS = CAMINHO_CACHE_TERMOS_LEGADO

def obter_caminho_cache_termos():
    """
    Retorna o caminho do arquivo de cache de termos específico para o perfil ativo.
    """
    global CAMINHO_CACHE_TERMOS
    if CAMINHO_CACHE_TERMOS != CAMINHO_CACHE_TERMOS_LEGADO:
        return CAMINHO_CACHE_TERMOS

    configuracao.carregar_configuracoes()
    perfil_id = configuracao.PERFIL_ATIVO_ID or "padrao"
    perfil_seguro = re.sub(r'[^a-zA-Z0-9_\-]', '_', perfil_id)
    return os.path.join(CAMINHO_DATA_DIR, f"wp_terms_cache_{perfil_seguro}.json")

def obter_cabecalhos_stealth(cabecalhos_adicionais=None):
    """
    Retorna cabeçalhos padrão simulando um navegador real para evitar bloqueios de WAF (ex: Cloudflare).
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "keep-alive"
    }
    if cabecalhos_adicionais:
        headers.update(cabecalhos_adicionais)
    return headers

def aplicar_rate_limit_humano(min_sec=1.0, max_sec=2.0):
    """
    Desativado: Sem cooldowns/pausas para requisições mais rápidas.
    """
    pass

def carregar_cache_local():
    """
    Lê o cache JSON local de termos (categorias e tags) isolado pelo perfil ativo.
    """
    caminho = obter_caminho_cache_termos()
    if not os.path.exists(caminho):
        return {"last_sync": None, "categories": {}, "tags": {}}
    
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logging.warning(f"Erro ao ler cache local de termos ({caminho}): {str(e)}")
        return {"last_sync": None, "categories": {}, "tags": {}}

def salvar_cache_local(cache):
    """
    Grava o dicionário de cache no arquivo JSON local isolado pelo perfil ativo.
    """
    try:
        os.makedirs(CAMINHO_DATA_DIR, exist_ok=True)
        caminho = obter_caminho_cache_termos()
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Erro ao salvar cache local de termos: {str(e)}")

def sincronizar_cache_termos(forcar=False):
    """
    Faz 1 sincronização em lote (bulk) apenas das categorias do WordPress.
    Grava no cache local para que o dropdown de categorias e verificações façam ZERO requisições de busca.
    As tags são obtidas/criadas sob demanda no momento do push do artigo.
    """
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return carregar_cache_local()

    cache = carregar_cache_local()
    
    # Se já sincronizou nas últimas 12 horas, tem categorias e não for forçado, usa o cache existente
    if not forcar and cache.get("last_sync") and cache.get("categories"):
        try:
            dt_last = datetime.fromisoformat(cache["last_sync"])
            if datetime.now() - dt_last < timedelta(hours=12):
                return cache
        except Exception:
            pass

    logging.info(f"[WP Cache] Sincronizando categorias do WordPress para perfil '{configuracao.sanitizar_log(configuracao.PERFIL_ATIVO_ID)}' ({configuracao.sanitizar_log(configuracao.WP_URL)})...")
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    
    # Sincronizar apenas Categorias
    url_cats = f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/categories"
    try:
        resp = executar_requisicao_wp("GET", url_cats, auth=auth, headers=obter_cabecalhos_stealth(), params={"per_page": 100, "orderby": "name"}, timeout=15)
        if resp.status_code == 200:
            novas_categorias = {}
            for cat in resp.json():
                cat_name = cat.get("name", "").strip()
                if cat_name:
                    novas_categorias[cat_name.lower()] = {"id": cat.get("id"), "name": cat_name}
            cache["categories"] = novas_categorias
            cache["last_sync"] = datetime.now().isoformat()
            salvar_cache_local(cache)
            logging.info(f"[WP Cache] Sincronização concluída! ({len(cache['categories'])} categorias em cache)")
        else:
            logging.warning(f"[WP Cache] Resposta inesperada ao buscar categorias (HTTP {resp.status_code})")
    except Exception as e:
        logging.warning(f"[WP Cache] Erro ao sincronizar categorias: {str(e)}")

    return cache

def obter_ou_criar_tags(nomes_tags):
    """
    Obtém IDs das tags utilizando prioritariamente o cache local.
    Se a tag não existir no cache, realiza a criação unitária.
    """
    if not nomes_tags:
        return []
    
    configuracao.carregar_configuracoes()
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    cache = sincronizar_cache_termos(forcar=False)
    ids_tags = []
    
    for nome_tag in nomes_tags:
        nome_tag = nome_tag.strip()
        if not nome_tag:
            continue
            
        key = nome_tag.lower()
        if key in cache["tags"]:
            tag_id = cache["tags"][key]["id"]
            logging.info(f"[Cache HIT] Tag '{configuracao.sanitizar_log(nome_tag)}' encontrada localmente (ID: {tag_id})")
            ids_tags.append(tag_id)
        else:
            try:
                aplicar_rate_limit_humano(0.5, 1.0)
                logging.info(f"[Cache MISS] Tag '{configuracao.sanitizar_log(nome_tag)}' não encontrada no cache. Criando no WordPress...")
                resposta_criacao = executar_requisicao_wp(
                    "POST",
                    f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/tags",
                    auth=auth,
                    headers=obter_cabecalhos_stealth(),
                    json={"name": nome_tag},
                    timeout=15
                )
                if resposta_criacao.status_code in [200, 201]:
                    nova_tag = resposta_criacao.json()
                    tag_id = nova_tag["id"]
                    cache["tags"][key] = {"id": tag_id, "name": nome_tag}
                    salvar_cache_local(cache)
                    logging.info(f"Tag '{configuracao.sanitizar_log(nome_tag)}' criada com sucesso! (ID: {tag_id})")
                    ids_tags.append(tag_id)
                elif resposta_criacao.status_code == 400 and "term_exists" in resposta_criacao.text:
                    res_json = resposta_criacao.json()
                    existing_id = res_json.get("data", {}).get("term_id")
                    if existing_id:
                        cache["tags"][key] = {"id": existing_id, "name": nome_tag}
                        salvar_cache_local(cache)
                        ids_tags.append(existing_id)
                else:
                    logging.error(f"Falha ao criar tag '{configuracao.sanitizar_log(nome_tag)}': {configuracao.sanitizar_log(resposta_criacao.text[:200])}")
            except Exception as e:
                logging.error(f"Erro ao processar tag '{configuracao.sanitizar_log(nome_tag)}': {configuracao.sanitizar_log(e)}")
            
    return ids_tags

def obter_ou_criar_categorias(nomes_categorias):
    """
    Obtém IDs das categorias utilizando prioritariamente o cache local.
    """
    if not nomes_categorias:
        return []
    
    configuracao.carregar_configuracoes()
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    cache = sincronizar_cache_termos(forcar=False)
    ids_categorias = []
    
    for nome_categoria in nomes_categorias:
        nome_categoria = nome_categoria.strip()
        if not nome_categoria:
            continue
            
        key = nome_categoria.lower()
        if key in cache["categories"]:
            cat_id = cache["categories"][key]["id"]
            logging.info(f"[Cache HIT] Categoria '{configuracao.sanitizar_log(nome_categoria)}' encontrada localmente (ID: {cat_id})")
            ids_categorias.append(cat_id)
        else:
            try:
                aplicar_rate_limit_humano(0.5, 1.0)
                logging.info(f"[Cache MISS] Categoria '{configuracao.sanitizar_log(nome_categoria)}' não encontrada no cache. Criando no WordPress...")
                resposta_criacao = executar_requisicao_wp(
                    "POST",
                    f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/categories",
                    auth=auth,
                    headers=obter_cabecalhos_stealth(),
                    json={"name": nome_categoria},
                    timeout=15
                )
                if resposta_criacao.status_code in [200, 201]:
                    nova_cat = resposta_criacao.json()
                    cat_id = nova_cat["id"]
                    cache["categories"][key] = {"id": cat_id, "name": nome_categoria}
                    salvar_cache_local(cache)
                    logging.info(f"Categoria '{configuracao.sanitizar_log(nome_categoria)}' criada com sucesso! (ID: {cat_id})")
                    ids_categorias.append(cat_id)
                elif resposta_criacao.status_code == 400 and "term_exists" in resposta_criacao.text:
                    res_json = resposta_criacao.json()
                    existing_id = res_json.get("data", {}).get("term_id")
                    if existing_id:
                        cache["categories"][key] = {"id": existing_id, "name": nome_categoria}
                        salvar_cache_local(cache)
                        ids_categorias.append(existing_id)
                else:
                    logging.error(f"Falha ao criar categoria '{configuracao.sanitizar_log(nome_categoria)}': {configuracao.sanitizar_log(resposta_criacao.text[:200])}")
            except Exception as e:
                logging.error(f"Erro ao processar categoria '{configuracao.sanitizar_log(nome_categoria)}': {configuracao.sanitizar_log(e)}")
            
    return ids_categorias

def buscar_todas_categorias(forcar=False):
    """
    Retorna todas as categorias a partir do cache local rápido (evitando chamadas HTTP quando possível).
    """
    cache = sincronizar_cache_termos(forcar=forcar)
    categorias = cache.get("categories", {})
    lista = [{"id": cat["id"], "name": cat["name"]} for cat in categorias.values()]
    return sorted(lista, key=lambda x: x["name"].lower())

def testar_conexao_wordpress(url, usuario, senha):
    """
    Realiza teste de conexão sem salvar na memória, validando o destino e bloqueando redirects.
    """
    url_valida, msg_url = configuracao.validar_url_wordpress(url, resolver_dns=True)
    if not url_valida:
        return False, msg_url

    auth = HTTPBasicAuth(usuario, senha)
    url_teste = f"{url.rstrip('/')}/wp-json/wp/v2/users/me"

    try:
        resposta = executar_requisicao_wp(
            "GET",
            url_teste,
            auth=auth,
            headers=obter_cabecalhos_stealth(),
            timeout=15,
            allow_redirects=False,
        )
        if resposta.status_code == 200:
            dados_usuario = resposta.json()
            nome_usuario = dados_usuario.get("name", usuario)
            return True, f"Conexão bem-sucedida! Autenticado como '{nome_usuario}'."
        elif resposta.status_code == 401:
            return False, "Não autorizado. Verifique o Usuário e a Senha de Aplicativo."
        elif 300 <= resposta.status_code < 400:
            return False, f"Redirecionamento bloqueado pelo teste de conexão (Status {resposta.status_code})."
        else:
            return False, f"Resposta do WordPress (Status {resposta.status_code}): {configuracao.sanitizar_log(resposta.text[:200])}"
    except Exception as e:
        return False, f"Falha de conexão física com o host: {configuracao.sanitizar_log(e)}"

_YOUTUBE_EMBED_RE = re.compile(
    r'^(?:<p\s*[^>]*>)?\s*(https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)[^\s<">]+)\s*(?:</p>)?$',
    re.IGNORECASE,
)

_GUTENBERG_BLOCK_MAP = {
    'p':          ('<!-- wp:paragraph -->', '<!-- /wp:paragraph -->'),
    'h1':         ('<!-- wp:heading {"level":1} -->', '<!-- /wp:heading -->'),
    'h2':         ('<!-- wp:heading -->', '<!-- /wp:heading -->'),
    'h3':         ('<!-- wp:heading {"level":3} -->', '<!-- /wp:heading -->'),
    'h4':         ('<!-- wp:heading {"level":4} -->', '<!-- /wp:heading -->'),
    'h5':         ('<!-- wp:heading {"level":5} -->', '<!-- /wp:heading -->'),
    'h6':         ('<!-- wp:heading {"level":6} -->', '<!-- /wp:heading -->'),
    'ul':         ('<!-- wp:list -->', '<!-- /wp:list -->'),
    'ol':         ('<!-- wp:list {"ordered":true} -->', '<!-- /wp:list -->'),
    'blockquote': ('<!-- wp:quote -->', '<!-- /wp:quote -->'),
    'table':      ('<!-- wp:table -->', '<!-- /wp:table -->'),
    'figure':     ('<!-- wp:image -->', '<!-- /wp:image -->'),
    'pre':        ('<!-- wp:code -->', '<!-- /wp:code -->'),
}

_TOP_LEVEL_BLOCK_TAGS = frozenset(_GUTENBERG_BLOCK_MAP.keys()) | {'div', 'iframe', 'hr', 'img', 'style', 'script'}


def _fim_da_tag(html, pos):
    """Retorna o índice logo após '>' da tag iniciada em pos, respeitando aspas e limite O(1) por tag."""
    limite = min(len(html), pos + _MAX_TAG_SCAN_LEN)
    i = pos + 1
    quote = None
    while i < limite:
        ch = html[i]
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == '>':
            return i + 1
        i += 1
    return -1


def _encontrar_fim_tag_balanceada(html, start, tag_name):
    """Encontra o fim do elemento HTML após start, balanceando tags aninhadas do mesmo nome."""
    n = len(html)
    depth = 1
    i = start
    tag_re = re.compile(rf'^<(/?){re.escape(tag_name)}(?=[\s/>])', re.IGNORECASE)

    while i < n:
        lt = html.find('<', i)
        if lt == -1:
            return n
        if lt + 1 >= n or not (html[lt + 1].isalpha() or (html[lt + 1] == '/' and lt + 2 < n and html[lt + 2].isalpha())):
            i = lt + 1
            continue
        tag_end = _fim_da_tag(html, lt)
        if tag_end == -1:
            return n
        tag_str = html[lt:tag_end]
        m = tag_re.match(tag_str)
        if m:
            if m.group(1):
                depth -= 1
                if depth == 0:
                    return tag_end
            elif not tag_str.rstrip().endswith('/>'):
                depth += 1
        i = tag_end
    return n


def _formatar_bloco_youtube(texto):
    """Converte URL isolada do YouTube em bloco wp:embed, ou retorna None."""
    yt_match = _YOUTUBE_EMBED_RE.match(texto)
    if not yt_match:
        return None
    url_yt = yt_match.group(1).strip()
    return (
        f'<!-- wp:embed {{"url":"{url_yt}","type":"video","providerNameSlug":"youtube","responsive":true,"className":"wp-embed-aspect-16-9 wp-has-aspect-ratio"}} -->\n'
        f'<figure class="wp-block-embed is-type-video is-provider-youtube wp-block-embed-youtube wp-embed-aspect-16-9 wp-has-aspect-ratio"><div class="wp-block-embed__wrapper">\n'
        f'{url_yt}\n'
        f'</div></figure>\n'
        f'<!-- /wp:embed -->'
    )


def _eh_tag_bloco_abertura(html, pos):
    """Verifica se em pos inicia uma tag de bloco de nível superior e retorna (tag_name, tag_end, tag_str) ou None."""
    if pos >= len(html) or html[pos] != '<':
        return None
    tag_end = _fim_da_tag(html, pos)
    if tag_end == -1:
        return None
    tag_str = html[pos:tag_end]
    m = re.match(r'^<([a-zA-Z][a-zA-Z0-9-]*)(?=[\s/>])', tag_str)
    if not m:
        return None
    tag_name = m.group(1).lower()
    if tag_name not in _TOP_LEVEL_BLOCK_TAGS:
        return None
    return tag_name, tag_end, tag_str


def _converter_segmento_html(conteudo):
    """Converte um trecho de HTML livre (sem comentários wp:) em lista de blocos Gutenberg."""
    blocos = []
    n = len(conteudo)
    pos = 0

    while pos < n:
        while pos < n and conteudo[pos].isspace():
            pos += 1
        if pos >= n:
            break

        info_tag = _eh_tag_bloco_abertura(conteudo, pos)
        if not info_tag:
            cursor = pos + 1
            if conteudo.find('>', pos) == -1:
                cursor = n
            else:
                while cursor < n:
                    lt = conteudo.find('<', cursor)
                    if lt == -1:
                        cursor = n
                        break
                    if _eh_tag_bloco_abertura(conteudo, lt):
                        cursor = lt
                        break
                    cursor = lt + 1

            trecho = conteudo[pos:cursor].strip()
            if trecho:
                yt_bloco = _formatar_bloco_youtube(trecho)
                if yt_bloco:
                    blocos.append(yt_bloco)
                elif re.search(r'<[^>]+>', trecho):
                    blocos.append(f'<!-- wp:html -->\n{trecho}\n<!-- /wp:html -->')
                else:
                    blocos.append(f'<!-- wp:paragraph -->\n<p>{trecho}</p>\n<!-- /wp:paragraph -->')
            pos = cursor
            continue

        tag_name, tag_end, tag_str = info_tag

        if tag_name in ('style', 'script'):
            close_match = re.search(rf'</{tag_name}\s*>', conteudo[tag_end:], re.IGNORECASE)
            elem_end = tag_end + close_match.end() if close_match else n

            if tag_name == 'style':
                ws_pos = elem_end
                while ws_pos < n and conteudo[ws_pos].isspace():
                    ws_pos += 1
                prox_info = _eh_tag_bloco_abertura(conteudo, ws_pos)
                if prox_info and prox_info[0] == 'div' and not prox_info[2].rstrip().endswith('/>'):
                    elem_end = _encontrar_fim_tag_balanceada(conteudo, prox_info[1], 'div')

            bloco_html = conteudo[pos:elem_end].strip()
            blocos.append(f'<!-- wp:html -->\n{bloco_html}\n<!-- /wp:html -->')
            pos = elem_end
            continue

        if tag_name == 'hr':
            blocos.append('<!-- wp:separator -->\n<hr class="wp-block-separator has-alpha-channel-opacity"/>\n<!-- /wp:separator -->')
            pos = tag_end
            continue

        if tag_name == 'img':
            blocos.append(f'<!-- wp:image -->\n<figure class="wp-block-image">{tag_str}</figure>\n<!-- /wp:image -->')
            pos = tag_end
            continue

        elem_end = tag_end if tag_str.rstrip().endswith('/>') else _encontrar_fim_tag_balanceada(conteudo, tag_end, tag_name)
        elem_html = conteudo[pos:elem_end].strip()

        if tag_name == 'p':
            yt_bloco = _formatar_bloco_youtube(elem_html)
            if yt_bloco:
                blocos.append(yt_bloco)
                pos = elem_end
                continue

        if tag_name == 'iframe':
            blocos.append(f'<!-- wp:html -->\n{elem_html}\n<!-- /wp:html -->')
        elif tag_name == 'div':
            if 'b247-' in tag_str or 'google-auto-ads-ignore' in tag_str:
                blocos.append(f'<!-- wp:html -->\n{elem_html}\n<!-- /wp:html -->')
            else:
                blocos.append(f'<!-- wp:group -->\n{elem_html}\n<!-- /wp:group -->')
        else:
            opener, closer = _GUTENBERG_BLOCK_MAP[tag_name]
            blocos.append(f'{opener}\n{elem_html}\n{closer}')

        pos = elem_end

    return blocos


def _remover_comentarios_nao_wp(html):
    """Remove comentários HTML comuns em tempo linear O(N), preservando marcações wp:."""
    if '<!--' not in html or '-->' not in html:
        return html
    partes = []
    pos = 0
    n = len(html)
    while pos < n:
        start = html.find('<!--', pos)
        if start == -1:
            partes.append(html[pos:])
            break
        end = html.find('-->', start + 4)
        if end == -1:
            partes.append(html[pos:])
            break
        partes.append(html[pos:start])
        trecho = html[start:end + 3]
        if re.match(r'^<!--\s*/?wp:', trecho):
            partes.append(trecho)
        pos = end + 3
    return ''.join(partes)


def converter_para_gutenberg(html):
    """
    Converte HTML puro em blocos Gutenberg do WordPress, preservando blocos
    <!-- wp:... --> existentes e mantendo pares <style> + <div> aninhado íntegros em <!-- wp:html -->.
    """
    if not html:
        return ""

    if len(html) > _MAX_HTML_CHARS:
        raise ValueError("Conteúdo HTML excede o tamanho máximo permitido.")

    gutenberg_pattern = re.compile(
        r'<!--\s*wp:(?P<name>[\w\-]+(?:/[\w\-]+)?)(?:\s+[^>]*)?-->.*?<!--\s*/wp:(?P=name)\s*-->|'
        r'<!--\s*wp:[\w\-]+(?:/[\w\-]+)?(?:\s+[^>]*)?/-->',
        re.DOTALL
    )

    segmentos = []
    if '<!--' in html and '-->' in html:
        last_idx = 0
        for match in gutenberg_pattern.finditer(html):
            start, end = match.span()
            if start > last_idx:
                segmentos.append((html[last_idx:start], False))
            segmentos.append((html[start:end], True))
            last_idx = end
        if last_idx < len(html):
            segmentos.append((html[last_idx:], False))
    else:
        segmentos.append((html, False))

    blocos_resultado = []
    for conteudo, eh_preservado in segmentos:
        if eh_preservado:
            blocos_resultado.append(conteudo.strip())
        else:
            conteudo_limpo = _remover_comentarios_nao_wp(conteudo)
            blocos_resultado.extend(_converter_segmento_html(conteudo_limpo))

    return '\n\n'.join(blocos_resultado)

def prever_link_final(wp_url, titulo, slug_final, categorias_raw, incluir_categoria_url=True):
    try:
        import unicodedata
        
        def slugify(text):
            text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
            text = text.lower()
            text = re.sub(r'[^a-z0-9\-]', '-', text)
            return re.sub(r'\-+', '-', text).strip('-')

        if not slug_final:
            slug_final = slugify(titulo)
            
        if incluir_categoria_url and categorias_raw:
            primeira_cat = ""
            if isinstance(categorias_raw, list):
                primeira_cat = str(categorias_raw[0])
            else:
                primeira_cat = str(categorias_raw).split(",")[0].strip()
            
            minha_cat_slug = slugify(primeira_cat)
            if minha_cat_slug:
                return f"{wp_url.rstrip('/')}/{minha_cat_slug}/{slug_final}/"
        
        return f"{wp_url.rstrip('/')}/{slug_final}/"
    except Exception as e:
        logging.warning(f"Erro ao prever permalink: {str(e)}")
        pass
        
    import unicodedata
    def fallback_slugify(text):
        text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
        text = text.lower()
        text = re.sub(r'[^a-z0-9\-]', '-', text)
        return re.sub(r'\-+', '-', text).strip('-')
    
    slug_fallback = slug_final if slug_final else fallback_slugify(titulo)
    return f"{wp_url.rstrip('/')}/{slug_fallback}/"

def cadastrar_post(dados, rate_limit=True):
    """
    Publica ou agenda um artigo utilizando prioritariamente XML-RPC (que grava custom_fields de SEO
    sem precisar alterar o PHP do WordPress). Caso XML-RPC falhe ou esteja desativado no site,
    utiliza a REST API nativa como fallback resiliente.
    """
    configuracao.carregar_configuracoes()
    if not configuracao.WP_URL or not configuracao.WP_USUARIO or not configuracao.WP_SENHA_APLICATIVO:
        return False, "Configurações do WordPress ausentes no arquivo .env local.", None, None, None

    titulo = dados.get("title", "").strip()
    slug = dados.get("slug", "").strip()
    conteudo = dados.get("content", "").strip()
    conteudo = converter_para_gutenberg(conteudo)
    tags_raw = list(dados.get("tags", []) or [])[:_MAX_TERMOS_POR_POST]
    categorias_raw = list(dados.get("categories", []) or [])[:_MAX_TERMOS_POR_POST]
    meta_desc = dados.get("meta_description", "").strip()
    palavra_chave = dados.get("focus_keyword", "").strip()
    data_agendamento = dados.get("schedule_datetime", "").strip()
    status_escolhido = dados.get("post_status", "draft")
    incluir_categoria_url = dados.get("incluir_categoria_url", True)
    linha_fina = dados.get("linha_fina", "").strip()
    resumo = dados.get("resumo", "").strip()

    perfil = configuracao.obter_perfil_ativo()
    usar_resumo = perfil.get("usar_resumo", False)
    usar_seo_yoast = perfil.get("usar_seo_yoast", True)
    meta_key_linha_fina = perfil.get("meta_key_linha_fina", "subtitulo") or "subtitulo"

    # Se o perfil utiliza resumo nativo e resumo não foi enviado mas meta_desc foi, aproveita meta_desc
    if usar_resumo and not resumo and meta_desc:
        resumo = meta_desc
    elif not usar_resumo:
        resumo = ""

    if not usar_seo_yoast:
        meta_desc = ""
        palavra_chave = ""

    featured_media_id = None
    featured_media_raw = dados.get("featured_media")
    if featured_media_raw:
        try:
            featured_media_id = int(featured_media_raw)
        except (ValueError, TypeError):
            featured_media_id = None

    if not titulo:
        return False, "Título é um campo obrigatório.", None, None, None

    if rate_limit:
        aplicar_rate_limit_humano(1.0, 2.0)

    # --- Estratégia 1: Publicação via XML-RPC (Garante metadados de SEO de Yoast/RankMath/AIOSEO) ---
    try:
        url_xmlrpc = f"{configuracao.WP_URL.rstrip('/')}/xmlrpc.php"
        url_valida, msg_url = configuracao.validar_url_wordpress(url_xmlrpc, resolver_dns=True)
        if not url_valida:
            return False, msg_url, None, None, None
        transporte = _TimeoutSafeTransport(timeout=20) if url_xmlrpc.lower().startswith("https://") else _TimeoutTransport(timeout=20)
        servidor = xmlrpc.client.ServerProxy(url_xmlrpc, transport=transporte)

        status_xmlrpc = "publish"
        dt_xmlrpc = None
        if status_escolhido == "draft":
            status_xmlrpc = "draft"
            if data_agendamento:
                try:
                    dt_xmlrpc = xmlrpc.client.DateTime(datetime.strptime(data_agendamento, "%Y-%m-%dT%H:%M"))
                except ValueError:
                    return False, "Formato de data/hora de agendamento inválido.", None, None, None
        elif data_agendamento:
            try:
                dt_xmlrpc = xmlrpc.client.DateTime(datetime.strptime(data_agendamento, "%Y-%m-%dT%H:%M"))
                status_xmlrpc = "future"
            except ValueError:
                return False, "Formato de data/hora de agendamento inválido.", None, None, None

        custom_fields = []
        if usar_seo_yoast:
            if palavra_chave:
                custom_fields.append({'key': '_yoast_wpseo_focuskw', 'value': palavra_chave})
                custom_fields.append({'key': 'yoast_wpseo_focuskw', 'value': palavra_chave})
                custom_fields.append({'key': '_rank_math_focus_keyword', 'value': palavra_chave})
                custom_fields.append({'key': 'rank_math_focus_keyword', 'value': palavra_chave})
                custom_fields.append({'key': '_aioseo_keywords', 'value': palavra_chave})
                custom_fields.append({'key': 'aioseo_keywords', 'value': palavra_chave})
                custom_fields.append({'key': '_seopress_analysis_target_kw', 'value': palavra_chave})

            if meta_desc:
                custom_fields.append({'key': '_yoast_wpseo_metadesc', 'value': meta_desc})
                custom_fields.append({'key': 'yoast_wpseo_metadesc', 'value': meta_desc})
                custom_fields.append({'key': '_rank_math_description', 'value': meta_desc})
                custom_fields.append({'key': 'rank_math_description', 'value': meta_desc})
                custom_fields.append({'key': '_aioseo_description', 'value': meta_desc})
                custom_fields.append({'key': 'aioseo_description', 'value': meta_desc})
                custom_fields.append({'key': '_seopress_titles_desc', 'value': meta_desc})

        if linha_fina:
            custom_fields.append({'key': meta_key_linha_fina, 'value': linha_fina})
            for alias in ['subtitulo', 'linha_fina', '_subtitulo', 'lead', 'wps_subtitle']:
                if alias != meta_key_linha_fina:
                    custom_fields.append({'key': alias, 'value': linha_fina})

        dados_post_xmlrpc = {
            'post_title': titulo,
            'post_content': conteudo,
            'post_status': status_xmlrpc,
            'terms_names': {
                'post_tag': tags_raw,
                'category': categorias_raw
            },
            'custom_fields': custom_fields
        }

        if resumo:
            dados_post_xmlrpc['post_excerpt'] = resumo
        if slug:
            dados_post_xmlrpc['post_name'] = slug
        if dt_xmlrpc:
            dados_post_xmlrpc['post_date'] = dt_xmlrpc
        if featured_media_id:
            dados_post_xmlrpc['post_thumbnail'] = featured_media_id
            custom_fields.append({'key': '_thumbnail_id', 'value': str(featured_media_id)})

        logging.info(f"[XML-RPC] Enviando artigo '{configuracao.sanitizar_log(titulo)}' via XML-RPC...")
        post_id_xmlrpc = servidor.wp.newPost(0, configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO, dados_post_xmlrpc)

        if post_id_xmlrpc:
            post_id = int(post_id_xmlrpc)
            status_pt = "Agendado" if status_xmlrpc == "future" else ("Rascunho" if status_xmlrpc == "draft" else "Publicado")
            link_final = None
            try:
                info_post = servidor.wp.getPost(0, configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO, post_id)
                link_final = info_post.get('link')
                slug_gerado = info_post.get('post_name')
            except Exception:
                slug_gerado = slug

            if status_xmlrpc == "draft" or not link_final or "?p=" in str(link_final):
                link_previsto = prever_link_final(configuracao.WP_URL, titulo, slug_gerado or slug, categorias_raw, incluir_categoria_url)
                if link_previsto:
                    link_final = link_previsto

            logging.info(f"Artigo '{configuracao.sanitizar_log(titulo)}' publicado com sucesso via XML-RPC! ID: {post_id}")
            return True, f"Artigo '{titulo}' cadastrado com sucesso via XML-RPC!", post_id, status_pt, link_final

    except Exception as xmlrpc_err:
        logging.warning(f"[XML-RPC] Indisponível ou bloqueado no servidor ({configuracao.sanitizar_log(xmlrpc_err)}). Acionando fallback REST API...")

    # --- Estratégia 2: Fallback REST API ---
    ids_tags = obter_ou_criar_tags(tags_raw)
    ids_categorias = obter_ou_criar_categorias(categorias_raw)

    status = "publish"
    data_formatada = None

    if status_escolhido == "draft":
        status = "draft"
        if data_agendamento:
            try:
                dt = datetime.strptime(data_agendamento, "%Y-%m-%dT%H:%M")
                data_formatada = dt.strftime("%Y-%m-%dT%H:%M:%S")
            except ValueError:
                return False, "Formato de data/hora de agendamento inválido.", None, None, None
    elif data_agendamento:
        try:
            dt = datetime.strptime(data_agendamento, "%Y-%m-%dT%H:%M")
            data_formatada = dt.strftime("%Y-%m-%dT%H:%M:%S")
            status = "future"
        except ValueError:
            return False, "Formato de data/hora de agendamento inválido.", None, None, None

    meta_payload = {}
    if usar_seo_yoast:
        if palavra_chave:
            meta_payload["_yoast_wpseo_focuskw"] = palavra_chave
            meta_payload["yoast_wpseo_focuskw"] = palavra_chave
            meta_payload["_rank_math_focus_keyword"] = palavra_chave
            meta_payload["rank_math_focus_keyword"] = palavra_chave
            meta_payload["_aioseo_keywords"] = palavra_chave
            meta_payload["aioseo_keywords"] = palavra_chave
            meta_payload["_seopress_analysis_target_kw"] = palavra_chave
            meta_payload["seopress_analysis_target_kw"] = palavra_chave

        if meta_desc:
            meta_payload["_yoast_wpseo_metadesc"] = meta_desc
            meta_payload["yoast_wpseo_metadesc"] = meta_desc
            meta_payload["_rank_math_description"] = meta_desc
            meta_payload["rank_math_description"] = meta_desc
            meta_payload["_aioseo_description"] = meta_desc
            meta_payload["aioseo_description"] = meta_desc
            meta_payload["_seopress_titles_desc"] = meta_desc
            meta_payload["seopress_titles_desc"] = meta_desc

    if linha_fina:
        meta_payload[meta_key_linha_fina] = linha_fina
        for alias in ['subtitulo', 'linha_fina', '_subtitulo', 'lead', 'wps_subtitle']:
            if alias != meta_key_linha_fina:
                meta_payload[alias] = linha_fina

    payload = {
        "title": titulo,
        "content": conteudo,
        "status": status,
        "tags": ids_tags,
        "categories": ids_categorias,
        "meta": meta_payload
    }

    if resumo:
        payload["excerpt"] = resumo

    if slug:
        payload["slug"] = slug
    if data_formatada:
        payload["date"] = data_formatada
    if featured_media_id:
        payload["featured_media"] = featured_media_id

    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    url_posts = f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/posts"

    try:
        logging.info(f"[WordPress REST API] Enviando artigo '{configuracao.sanitizar_log(titulo)}' em requisição única...")
        resposta = executar_requisicao_wp("POST", url_posts, auth=auth, headers=obter_cabecalhos_stealth(), json=payload, timeout=20)

        if resposta.status_code in [200, 201]:
            dados_retorno = resposta.json()
            status_pt = "Agendado" if status == "future" else ("Rascunho" if status == "draft" else "Publicado")

            link_final = dados_retorno.get("link")
            slug_gerado = dados_retorno.get("slug")

            if status == "draft" or (link_final and "?p=" in link_final):
                link_previsto = prever_link_final(configuracao.WP_URL, titulo, slug_gerado or slug, categorias_raw, incluir_categoria_url)
                if link_previsto:
                    link_final = link_previsto

            logging.info(f"Artigo '{configuracao.sanitizar_log(titulo)}' cadastrado com sucesso! ID: {dados_retorno.get('id')}")
            return True, f"Artigo '{titulo}' cadastrado com sucesso!", dados_retorno.get("id"), status_pt, link_final

        elif resposta.status_code in [429, 500, 502, 503, 504]:
            msg_circuit = f"[Circuit Breaker] WordPress instável ou aplicando limite de taxa (HTTP {resposta.status_code}). Execução pausada para proteção do servidor."
            logging.warning(msg_circuit)
            return False, msg_circuit, None, None, None

        else:
            dados_erro = resposta.json() if 'application/json' in resposta.headers.get('content-type', '').lower() else {}
            msg_erro = dados_erro.get("message", resposta.text)
            return False, f"Erro retornado pelo WordPress: {msg_erro}", None, None, None

    except Exception as e:
        return False, f"Falha de conexão com a REST API: {str(e)}", None, None, None

def verificar_slug_existente(slug):
    """
    Verifica na API REST do WordPress se um determinado slug já existe.
    """
    if not slug:
        return False, "", False
        
    configuracao.carregar_configuracoes()
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    url_posts = f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/posts"
    
    params = {
        "slug": slug,
        "status": "publish,future,draft,pending,trash"
    }
    
    try:
        resposta = executar_requisicao_wp("GET", url_posts, auth=auth, headers=obter_cabecalhos_stealth(), params=params, timeout=10)
        if resposta.status_code == 200:
            posts = resposta.json()
            if isinstance(posts, list):
                if len(posts) == 0:
                    return False, "", False
                
                for post in posts:
                    retornou_slug = post.get("slug", "").strip().lower()
                    if retornou_slug == slug.strip().lower():
                        titulo_post = post.get("title", {}).get("rendered", "Sem Título")
                        return True, titulo_post, False
                
                return False, "", True
            return False, "", True
        else:
            logging.warning(f"Erro ao verificar slug na REST API ({resposta.status_code}): {configuracao.sanitizar_log(resposta.text[:200])}")
            return False, "", True
    except Exception as e:
        logging.error(f"Erro de conexão ao verificar slug: {str(e)}")
        return False, "", True

def _sanitizar_nome_imagem(nome_arquivo, extensao):
    """Sanitize uploaded image filename and force safe extension."""
    base_bruta = os.path.basename(nome_arquivo or "imagem")
    base_sem_ext = os.path.splitext(base_bruta)[0]
    base_limpa = re.sub(r"[^a-zA-Z0-9._-]+", "-", base_sem_ext).strip(".-") or "imagem"
    return f"{base_limpa[:80]}.{extensao}"


def _abrir_imagem_segura(bytes_arquivo):
    """Open and validate image bytes with format allowlist and pixel limit."""
    if not bytes_arquivo:
        raise ValueError("Arquivo de imagem vazio.")

    try:
        img = Image.open(BytesIO(bytes_arquivo))
        if img.format not in _FORMATOS_IMAGEM_PERMITIDOS:
            raise ValueError(f"Formato de imagem não permitido: {img.format}")
        largura, altura = img.size
        if largura <= 0 or altura <= 0 or (largura * altura) > _MAX_IMAGE_PIXELS:
            raise ValueError("Dimensões de imagem inválidas ou acima do limite permitido.")
        img.load()
        return img
    except Image.DecompressionBombError as e:
        raise ValueError("Imagem excede o limite seguro de pixels.") from e


def _reencodar_imagem(bytes_arquivo, nome_arquivo, formato_destino, extensao, mime_destino, qualidade=85, dimensoes=(1200, 720)):
    """Decode, validate, resize, and re-encode image bytes failing closed on invalid input."""
    img = _abrir_imagem_segura(bytes_arquivo)
    try:
        tem_alfa = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
        if formato_destino == "JPEG":
            if tem_alfa:
                img_rgba = img.convert("RGBA")
                fundo_branco = Image.new("RGBA", img_rgba.size, (255, 255, 255, 255))
                img = Image.alpha_composite(fundo_branco, img_rgba).convert("RGB")
            else:
                img = img.convert("RGB")
        else:
            img = img.convert("RGBA" if tem_alfa else "RGB")

        if dimensoes:
            img = ImageOps.fit(img, dimensoes, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))

        output = BytesIO()
        img.save(output, format=formato_destino, quality=qualidade, optimize=True)
        bytes_convertidos = output.getvalue()
        novo_nome = _sanitizar_nome_imagem(nome_arquivo, extensao)

        tamanho_orig = len(bytes_arquivo)
        tamanho_novo = len(bytes_convertidos)
        reducao = ((tamanho_orig - tamanho_novo) / tamanho_orig * 100) if tamanho_orig > 0 else 0
        logging.info(
            f"[{formato_destino} Converter] Imagem '{configuracao.sanitizar_log(nome_arquivo)}' "
            f"({tamanho_orig} bytes) -> '{novo_nome}' ({tamanho_novo} bytes) "
            f"({img.size[0]}x{img.size[1]}, variação: {reducao:.1f}%)"
        )
        return bytes_convertidos, novo_nome, mime_destino
    finally:
        img.close()


def converter_imagem_para_jpg(bytes_arquivo, nome_arquivo, mime_type, qualidade=85, dimensoes=(1200, 720)):
    """
    Converte os bytes de qualquer imagem permitida para JPG (1200x720 por padrão),
    falhando fechado se o conteúdo não for uma imagem válida.
    """
    try:
        return _reencodar_imagem(bytes_arquivo, nome_arquivo, "JPEG", "jpg", "image/jpeg", qualidade=qualidade, dimensoes=dimensoes)
    except Exception as e:
        logging.warning(f"[JPG Converter] Imagem inválida '{configuracao.sanitizar_log(nome_arquivo)}': {configuracao.sanitizar_log(e)}")
        raise ValueError(f"Arquivo de imagem inválido ou corrompido: {str(e)}") from e


def converter_imagem_para_webp(bytes_arquivo, nome_arquivo, mime_type, qualidade=85, dimensoes=(1200, 720)):
    """
    Converte os bytes de qualquer imagem permitida para WebP (1200x720 por padrão),
    falhando fechado se o conteúdo não for uma imagem válida.
    """
    try:
        return _reencodar_imagem(bytes_arquivo, nome_arquivo, "WEBP", "webp", "image/webp", qualidade=qualidade, dimensoes=dimensoes)
    except Exception as e:
        logging.warning(f"[WebP Converter] Imagem inválida '{configuracao.sanitizar_log(nome_arquivo)}': {configuracao.sanitizar_log(e)}")
        raise ValueError(f"Arquivo de imagem inválido ou corrompido: {str(e)}") from e


def fazer_upload_midia(nome_arquivo, bytes_arquivo, mime_type, metadados):
    """
    Faz a conversão automática da imagem para JPG (1200x720) e realiza o upload
    para o WordPress com metadados nativos em 1 ÚNICA REQUISIÇÃO POST (multipart/form-data).
    """
    configuracao.carregar_configuracoes()
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    url_media = f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/media"

    try:
        bytes_arquivo, nome_arquivo, mime_type = converter_imagem_para_jpg(bytes_arquivo, nome_arquivo, mime_type)
    except ValueError as e:
        return False, str(e), None, None

    try:
        aplicar_rate_limit_humano(1.0, 2.0)
        logging.info(f"Iniciando upload silencioso da mídia '{configuracao.sanitizar_log(nome_arquivo)}' em JPG em requisição única...")

        files = {
            'file': (nome_arquivo, bytes_arquivo, mime_type)
        }
        data = {
            'title': metadados.get("title", "").strip(),
            'alt_text': metadados.get("alt_text", "").strip(),
            'caption': metadados.get("caption", "").strip(),
            'description': metadados.get("description", "").strip()
        }

        resposta = executar_requisicao_wp("POST", url_media, auth=auth, headers=obter_cabecalhos_stealth(), files=files, data=data, timeout=30)

        if resposta.status_code in [200, 201]:
            dados_midia = resposta.json()
            media_id = dados_midia.get("id")
            media_url = dados_midia.get("source_url")
            logging.info(f"Mídia JPG '{configuracao.sanitizar_log(nome_arquivo)}' cadastrada com sucesso! ID: {media_id}")
            return True, "Imagem enviada e metadados configurados com sucesso!", media_id, media_url
        else:
            logging.error(f"Erro no upload da mídia ({resposta.status_code}): {configuracao.sanitizar_log(resposta.text[:200])}")
            return False, f"Erro no upload da imagem: {resposta.text[:200]}", None, None

    except Exception as e:
        logging.error(f"Erro de conexão no upload da imagem: {configuracao.sanitizar_log(e)}")
        return False, f"Falha de conexão com a REST API do WordPress: {str(e)}", None, None

def consultar_posts_em_lote(ids: list, incluir_categoria_url=True):
    """
    Recebe uma lista de IDs de posts e retorna um resumo com Status, Titulo e URL Limpa.
    """
    if not ids:
        return []
        
    configuracao.carregar_configuracoes()
    auth = HTTPBasicAuth(configuracao.WP_USUARIO, configuracao.WP_SENHA_APLICATIVO)
    url_posts = f"{configuracao.WP_URL.rstrip('/')}/wp-json/wp/v2/posts"
    
    resultados = []
    ids_str = ",".join(ids)
    
    params = {
        "include": ids_str,
        "status": "any",
        "per_page": 100,
        "_embed": 1
    }
    
    try:
        resposta = executar_requisicao_wp("GET", url_posts, auth=auth, headers=obter_cabecalhos_stealth(), params=params, timeout=30)
        resultados_dict = {}
        
        if resposta.status_code == 200:
            posts = resposta.json()
            for post in posts:
                post_id = str(post.get("id"))
                titulo = post.get("title", {}).get("rendered", "")
                status_raw = post.get("status", "draft")
                link_bruto = post.get("link", "")
                slug = post.get("slug", "")
                
                status_pt = "Publicado" if status_raw == "publish" else ("Rascunho" if status_raw == "draft" else ("Agendado" if status_raw == "future" else status_raw.capitalize()))
                link_final = link_bruto
                
                if status_raw == "draft" or "?p=" in link_final:
                    cat_slug_ex = ""
                    if "_embedded" in post and "wp:term" in post["_embedded"]:
                        termos = post["_embedded"]["wp:term"]
                        if termos and len(termos) > 0 and len(termos[0]) > 0:
                            cat_slug_ex = termos[0][0].get("slug", "")
                            
                    link_previsto = prever_link_final(configuracao.WP_URL, titulo, slug, cat_slug_ex, incluir_categoria_url)
                    if link_previsto:
                        link_final = link_previsto
                
                resultados_dict[post_id] = {
                    "id": post_id,
                    "titulo": titulo,
                    "status": status_pt,
                    "link_final": link_final
                }
                
        for idx in ids:
            idx_str = str(idx)
            if idx_str in resultados_dict:
                resultados.append(resultados_dict[idx_str])
            else:
                resultados.append({
                    "id": idx,
                    "titulo": "Artigo não encontrado ou sem permissão",
                    "status": "Erro",
                    "link_final": ""
                })
                
    except Exception as e:
        logging.error(f"Erro ao consultar lote de posts: {str(e)}")
        
    return resultados
