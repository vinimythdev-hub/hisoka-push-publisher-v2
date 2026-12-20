import os
import json
import logging
import re
import sys
import socket
import ipaddress
from urllib.parse import urlparse
from dotenv import load_dotenv

# Diretórios e caminhos do arquivo .env e data/
if getattr(sys, 'frozen', False):
    # Se estiver rodando como executável compilado (.exe) pelo PyInstaller
    DIRETORIO_BASE = os.path.dirname(sys.executable)
else:
    # Se estiver rodando em desenvolvimento (.py)
    DIRETORIO_BASE = os.path.dirname(os.path.abspath(__file__))

CAMINHO_ENV = os.path.join(DIRETORIO_BASE, ".env")
CAMINHO_DATA_DIR = os.path.join(DIRETORIO_BASE, "data")
CAMINHO_PERFIS = os.path.join(CAMINHO_DATA_DIR, "perfis.json")

# Definição das variáveis globais no escopo do módulo para suporte a IDEs e LSPs
WP_URL = ""
WP_USUARIO = ""
WP_SENHA_APLICATIVO = ""
PERFIL_ATIVO_ID = "catraca-livre"
PERFIL_ATIVO_DADOS = {}
FLASK_HOST = "127.0.0.1"
FLASK_PORTA = 5050
FLASK_DEPURACAO = False


def sanitizar_log(valor):
    """Remove quebras de linha e caracteres de controle ANSI para evitar log injection."""
    return re.sub(r'[\x00-\x1f\x7f]', ' ', str(valor or ''))


def _contem_controle_linha(valor):
    return any(ch in str(valor or '') for ch in ('\r', '\n', '\x00'))


def _sanitizar_valor_env(valor):
    return re.sub(r'[\r\n\x00]', '', str(valor or ''))


def _ip_proibido(ip_obj):
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validar_url_wordpress(url, resolver_dns=False):
    """
    Valida se a URL do WordPress usa HTTP/HTTPS público válido, sem credenciais embutidas
    e sem apontar para endereços loopback, privados ou de metadata.
    """
    if not url or not isinstance(url, str):
        return False, "URL do WordPress é obrigatória."

    url_limpa = url.strip()
    if _contem_controle_linha(url_limpa):
        return False, "URL do WordPress contém caracteres inválidos."

    try:
        parsed = urlparse(url_limpa)
    except Exception:
        return False, "URL do WordPress inválida."

    if parsed.scheme.lower() not in ("http", "https"):
        return False, "URL do WordPress deve usar protocolo http:// ou https://."

    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        return False, "URL do WordPress não pode conter credenciais embutidas."

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False, "URL do WordPress sem hostname válido."

    if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
        return False, "URLs locais/internas não são permitidas para destinos WordPress."

    try:
        ip_literal = ipaddress.ip_address(hostname)
        if _ip_proibido(ip_literal):
            return False, "Endereços IP privados, loopback ou reservados não são permitidos."
    except ValueError:
        pass

    if resolver_dns:
        try:
            infos = socket.getaddrinfo(hostname, None)
            for info in infos:
                ip_str = info[4][0].split("%")[0]
                ip_obj = ipaddress.ip_address(ip_str)
                if _ip_proibido(ip_obj):
                    return False, "Hostname resolve para endereço IP privado, loopback ou reservado."
        except socket.gaierror:
            pass
        except Exception:
            return False, "Falha ao validar resolução de destino da URL."

    return True, ""

PERFIS_PADRAO = {
    "perfil_ativo": "catraca-livre",
    "perfis": [
        {
            "id": "catraca-livre",
            "nome": "Catraca Livre",
            "wp_url": "https://catracalivre.com.br",
            "wp_usuario": "",
            "wp_senha_aplicativo": "",
            "tem_linha_fina": True,
            "meta_key_linha_fina": "subtitulo",
            "usar_resumo": False,
            "usar_seo_yoast": False
        },
        {
            "id": "brasil-247",
            "nome": "Brasil 247",
            "wp_url": "https://www.brasil247.com",
            "wp_usuario": "",
            "wp_senha_aplicativo": "",
            "tem_linha_fina": False,
            "meta_key_linha_fina": "linha_fina",
            "usar_resumo": False,
            "usar_seo_yoast": True
        }
    ]
}

def carregar_perfis_json():
    """
    Carrega o arquivo perfis.json. Se não existir, inicializa com base no .env e nos perfis padrão.
    """
    os.makedirs(CAMINHO_DATA_DIR, exist_ok=True)
    if not os.path.exists(CAMINHO_PERFIS):
        perfis_iniciais = json.loads(json.dumps(PERFIS_PADRAO))
        # Verifica se há credenciais no .env atual para migrar
        load_dotenv(dotenv_path=CAMINHO_ENV, override=True)
        env_url = os.getenv("WP_URL", "").strip().rstrip("/")
        env_user = os.getenv("WP_USER", "").strip()
        env_pass = os.getenv("WP_APP_PASSWORD", "").strip()
        
        if env_url:
            if "catraca" in env_url.lower():
                perfis_iniciais["perfil_ativo"] = "catraca-livre"
                for p in perfis_iniciais["perfis"]:
                    if p["id"] == "catraca-livre":
                        p["wp_url"] = env_url
                        p["wp_usuario"] = env_user
                        p["wp_senha_aplicativo"] = env_pass
            else:
                perfis_iniciais["perfil_ativo"] = "brasil-247"
                for p in perfis_iniciais["perfis"]:
                    if p["id"] == "brasil-247":
                        p["wp_url"] = env_url
                        p["wp_usuario"] = env_user
                        p["wp_senha_aplicativo"] = env_pass
        
        salvar_perfis_json(perfis_iniciais)
        return perfis_iniciais
        
    try:
        with open(CAMINHO_PERFIS, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logging.error(f"Erro ao ler {CAMINHO_PERFIS}: {str(e)}")
        return json.loads(json.dumps(PERFIS_PADRAO))

def salvar_perfis_json(dados):
    """
    Grava os dados no arquivo perfis.json de forma segura e identada.
    """
    os.makedirs(CAMINHO_DATA_DIR, exist_ok=True)
    with open(CAMINHO_PERFIS, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

def carregar_configuracoes():
    """
    Carrega as variáveis do perfil ativo e sincroniza com as globais.
    """
    global WP_URL, WP_USUARIO, WP_SENHA_APLICATIVO, PERFIL_ATIVO_ID, PERFIL_ATIVO_DADOS, FLASK_HOST, FLASK_PORTA, FLASK_DEPURACAO
    
    # Carregar porta, host e debug do .env se existirem
    load_dotenv(dotenv_path=CAMINHO_ENV, override=False)
    FLASK_HOST = os.getenv("FLASK_HOST", "127.0.0.1")
    try:
        FLASK_PORTA = int(os.getenv("FLASK_PORT", 5050))
    except (ValueError, TypeError):
        FLASK_PORTA = 5050
    FLASK_DEPURACAO = os.getenv("FLASK_DEBUG", "False").lower() == "true"
    
    dados_perfis = carregar_perfis_json()
    PERFIL_ATIVO_ID = dados_perfis.get("perfil_ativo", "catraca-livre")
    
    perfil_ativo = None
    for p in dados_perfis.get("perfis", []):
        if p.get("id") == PERFIL_ATIVO_ID:
            perfil_ativo = p
            break
            
    if not perfil_ativo and dados_perfis.get("perfis"):
        perfil_ativo = dados_perfis["perfis"][0]
        PERFIL_ATIVO_ID = perfil_ativo.get("id", "padrao")
        
    if perfil_ativo:
        PERFIL_ATIVO_DADOS = perfil_ativo
        WP_URL = perfil_ativo.get("wp_url", "").rstrip("/")
        WP_USUARIO = perfil_ativo.get("wp_usuario", "")
        WP_SENHA_APLICATIVO = perfil_ativo.get("wp_senha_aplicativo", "")
    else:
        PERFIL_ATIVO_DADOS = {}
        WP_URL = ""
        WP_USUARIO = ""
        WP_SENHA_APLICATIVO = ""
        
    logging.info(f"Configurações carregadas: Perfil ativo '{sanitizar_log(PERFIL_ATIVO_ID)}' ({sanitizar_log(WP_URL)})")

def obter_todos_perfis():
    """
    Retorna o dicionário com a lista de perfis e id ativo.
    """
    return carregar_perfis_json()

def obter_perfil_ativo():
    """
    Retorna os dados do perfil ativo atual.
    """
    carregar_configuracoes()
    return PERFIL_ATIVO_DADOS

def selecionar_perfil_ativo(perfil_id):
    """
    Alterna o perfil ativo e recarrega as configurações.
    """
    dados = carregar_perfis_json()
    encontrado = False
    for p in dados.get("perfis", []):
        if p.get("id") == perfil_id:
            encontrado = True
            break
    if not encontrado:
        return False, f"Perfil '{perfil_id}' não encontrado."
        
    dados["perfil_ativo"] = perfil_id
    salvar_perfis_json(dados)
    carregar_configuracoes()
    sincronizar_env_com_perfil_ativo()
    return True, "Perfil selecionado com sucesso."

def salvar_perfil(dados_perfil):
    """
    Cria ou atualiza um perfil nas configurações locais.
    """
    if not dados_perfil or not isinstance(dados_perfil, dict):
        return False, "Dados do perfil inválidos."
        
    perfil_id = dados_perfil.get("id", "").strip().lower()
    nome = dados_perfil.get("nome", "").strip()
    wp_url = dados_perfil.get("wp_url", "").strip().rstrip("/")
    wp_usuario = dados_perfil.get("wp_usuario", "").strip()
    wp_senha = dados_perfil.get("wp_senha_aplicativo", "").strip()
    meta_key_linha_fina = (dados_perfil.get("meta_key_linha_fina", "subtitulo") or "subtitulo").strip()

    if any(_contem_controle_linha(v) for v in (perfil_id, nome, wp_url, wp_usuario, wp_senha, meta_key_linha_fina)):
        return False, "Campos do perfil contêm caracteres de controle inválidos."

    if not nome or not wp_url:
        return False, "Nome e URL do WordPress são obrigatórios."

    url_valida, msg_url = validar_url_wordpress(wp_url, resolver_dns=False)
    if not url_valida:
        return False, msg_url

    if not perfil_id:
        perfil_id = re.sub(r'[^a-z0-9\-]', '-', nome.lower()).strip('-')

    dados = carregar_perfis_json()
    perfis = dados.get("perfis", [])

    perfil_existente = next((p for p in perfis if p.get("id") == perfil_id), None)
    if not wp_senha and perfil_existente and not dados_perfil.get("limpar_senha"):
        wp_senha = perfil_existente.get("wp_senha_aplicativo", "")

    novo_perfil = {
        "id": perfil_id,
        "nome": nome,
        "wp_url": wp_url,
        "wp_usuario": wp_usuario,
        "wp_senha_aplicativo": wp_senha,
        "tem_linha_fina": bool(dados_perfil.get("tem_linha_fina", False)),
        "meta_key_linha_fina": meta_key_linha_fina,
        "usar_resumo": bool(dados_perfil.get("usar_resumo", False)),
        "usar_seo_yoast": bool(dados_perfil.get("usar_seo_yoast", False))
    }
    
    atualizado = False
    for i, p in enumerate(perfis):
        if p.get("id") == perfil_id:
            perfis[i] = novo_perfil
            atualizado = True
            break
            
    if not atualizado:
        perfis.append(novo_perfil)
        
    dados["perfis"] = perfis
    salvar_perfis_json(dados)
    
    # Se estiver alterando o perfil que está ativo, atualiza em memória
    if dados.get("perfil_ativo") == perfil_id:
        carregar_configuracoes()
        sincronizar_env_com_perfil_ativo()
        
    return True, novo_perfil

def excluir_perfil(perfil_id):
    """
    Exclui um perfil, garantindo que não seja o perfil ativo e que reste pelo menos 1 perfil cadastrado.
    """
    dados = carregar_perfis_json()
    perfis = dados.get("perfis", [])
    
    if len(perfis) <= 1:
        return False, "Não é possível excluir o único perfil existente."
        
    if dados.get("perfil_ativo") == perfil_id:
        return False, "Não é possível excluir o perfil que está atualmente ativo. Selecione outro perfil antes de excluí-lo."
        
    perfis_filtrados = [p for p in perfis if p.get("id") != perfil_id]
    if len(perfis_filtrados) == len(perfis):
        return False, f"Perfil '{perfil_id}' não encontrado."
        
    dados["perfis"] = perfis_filtrados
    salvar_perfis_json(dados)
    return True, "Perfil excluído com sucesso."

def sincronizar_env_com_perfil_ativo():
    """
    Sincroniza o arquivo .env com o perfil ativo para retrocompatibilidade.
    """
    try:
        with open(CAMINHO_ENV, "w", encoding="utf-8") as f:
            f.write("# Configurações do WordPress (Sincronizado automaticamente com o perfil ativo)\n")
            f.write(f"WP_URL={_sanitizar_valor_env(WP_URL)}\n")
            f.write(f"WP_USER={_sanitizar_valor_env(WP_USUARIO)}\n")
            f.write(f"WP_APP_PASSWORD={_sanitizar_valor_env(WP_SENHA_APLICATIVO)}\n\n")
            f.write("# Configurações do Servidor Local\n")
            f.write(f"FLASK_HOST={_sanitizar_valor_env(FLASK_HOST)}\n")
            f.write(f"FLASK_PORT={_sanitizar_valor_env(FLASK_PORTA)}\n")
            f.write(f"FLASK_DEBUG={_sanitizar_valor_env(FLASK_DEPURACAO)}\n")
    except Exception as e:
        logging.warning(f"Não foi possível sincronizar .env: {str(e)}")

# Inicializar configurações na carga do módulo
carregar_configuracoes()
