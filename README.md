# Hisoka Push V2

Aplicação desktop local em Python (Flask) e C# para gerenciar múltiplos portais WordPress, converter HTML para blocos do editor Gutenberg, padronizar imagens em lote e programar publicações com segurança reforçada.

![Painel principal do Hisoka Push V2 com editor e prévia isolada](./docs/midias-linkedin/01-painel-e-previa-ao-vivo.png)

## Principais Funcionalidades

- **Gestão Multi-Perfil:** Suporte a múltiplos portais WordPress com regras individuais (habilitação de linha fina/subtítulo, resumo nativo `excerpt` e metadados Yoast SEO) e cache local de categorias e tags isolado por perfil.
- **Publicação Individual e em Lote:** Envio de artigos via API REST do WordPress (`/wp-json/wp/v2/posts`) com fallback XML-RPC, verificação prévia de slug duplicado (`/verificar-slug`), extração de status/URLs finais em lote e fila assistida com planejamento de horários.
- **Conversor HTML para Gutenberg:** Conversão automática de HTML bruto para blocos nativos do WordPress preservando blocos `wp:*` existentes e embeds do YouTube, com limpeza linear de comentários HTML.
- **Upload e Padronização de Mídias:** Conversão automática em lote para JPG (`1200x720 px` por padrão) ou WebP usando Pillow, com preenchimento de transparência e preenchimento de metadados nativos (`title`, `alt_text`, `caption`, `description`).
- **Prévia Segura e Launcher Desktop:** Painel web local servido em `127.0.0.1` com pré-visualização isolada em `iframe` (`sandbox=""`) e abertura em janela dedicada via `Hisoka.exe` ou `Hisoka.bat`.

![Planejador e fila assistida em lote](./docs/midias-linkedin/02-planejador-em-lote.png)

## Início Rápido

### 1. Ambiente Python e dependências

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pillow
```

### 2. Configuração inicial

Copie o arquivo de exemplo para criar o `.env` local:

```powershell
Copy-Item .env.example .env
```

Edite o `.env` com a URL do seu WordPress, usuário e senha de aplicativo (ou configure diretamente pelo modal **Configurações** dentro do painel).

### 3. Executar a aplicação

- **Via Python:**
  ```powershell
  python app.py
  ```
  Depois acesse `http://127.0.0.1:5050` no navegador.
- **Via script Windows:** execute `Hisoka.bat`.
- **Via executável nativo:** execute `Hisoka.exe` (para recompilar após alterações em `launcher.cs`, execute `compilar.bat`).

## Configuração (`.env`)

| Variável | Descrição | Padrão em `.env.example` |
|---|---|---|
| `WP_URL` | URL base do site WordPress | `https://seusite.com` |
| `WP_USER` | Usuário editor/administrador do WordPress | `seu_usuario_admin` |
| `WP_APP_PASSWORD` | Senha de aplicativo do WordPress | `xxxx xxxx xxxx xxxx xxxx` |
| `FLASK_HOST` | Endereço de escuta do servidor local | `127.0.0.1` |
| `FLASK_PORT` | Porta HTTP local | `5050` |
| `FLASK_DEBUG` | Modo de depuração do Flask | `False` |

> **Nota:** Os arquivos `.env` e a pasta `data/` (onde perfis e caches locais são gravados em tempo de execução) permanecem fora do controle de versão pelo `.gitignore`.

## Segurança Implementada

- **Isolamento local e anti-CSRF:** Servidor restrito a `127.0.0.1` (`FLASK_DEBUG=False`), verificação de `Host` local, `Origin`, `Sec-Fetch-Site` e token de sessão por execução (`X-Hisoka-Token`) em `@app.before_request`.
- **Proteção contra XSS e CSP:** Scripts inline removidos (`estatico/js/tema-init.js`), `Content-Security-Policy` com `script-src 'self'` e pré-visualização de HTML renderizada em `<iframe sandbox="">` via `srcdoc`.
- **Proteção de credenciais e saída de rede:** Senhas de aplicativo redigidas nas respostas das APIs de perfil/configuração, bloqueio de redirecionamentos (`allow_redirects=False`) no teste de conexão, validação anti-SSRF (`validar_url_wordpress`) contra IPs privados/loopback/link-local e timeout explícito no cliente XML-RPC.
- **Validação de entrada e mídia:** Sanitização de caracteres de controle em logs e gravação de `.env`, validação fail-closed de imagens via Pillow (allowlist de formatos e limite de `25.000.000` pixels) e limites de carga (`16 MB` por requisição, `10 MB` por arquivo de mídia e `100` itens por lote).

## Estrutura do Projeto

```text
hisoka-push-publisher-v2/
├── app.py                  # Aplicação Flask, token de sessão e cabeçalhos de segurança
├── configuracao.py         # Gestão multi-perfil, validação anti-SSRF e sincronização .env
├── launcher.cs             # Código-fonte C# do executável Hisoka.exe
├── compilar.bat / Hisoka.bat
├── rotas/
│   ├── geral.py            # Painel principal (/) e download do termo em PDF (/baixar-termo)
│   ├── publicacao.py       # /publish, /publish-bulk, /upload-media, /extract-urls, /verificar-slug
│   ├── configuracao.py     # /api/profiles*, /settings, /test-connection
│   └── categorias.py       # /wp-categories
├── servicos/
│   └── wordpress.py        # Cliente WordPress, conversor Gutenberg e pipeline Pillow
├── modelos/painel.html     # Interface web principal
├── estatico/               # CSS e JavaScript (principal.js, termos.js, tema-init.js)
├── docs/midias-linkedin/   # Capturas de tela, miniatura e carrossel de apresentação
└── tests/                  # Suíte unittest (test_app, test_perfis, test_wordpress, test_seguranca)
```

## Testes Automatizados

Execute toda a suíte de testes unitários e de segurança:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```
