# Plano de Implementação: Sistema de Perfis de Configuração (Brasil 247 & Catraca Livre)

> **Task Slug:** `perfis-configuracao`  
> **Branch Git:** `feature/perfis-configuracao`  
> **Status:** Planejamento Aprovado pelo Usuário (Opção A)

---

## 1. Visão Geral e Contexto
Atualmente, o **Hisoka Push V2** suporta apenas uma única configuração global de WordPress via arquivo `.env`. 
Com a demanda de publicar tanto no **Brasil 247** quanto no **Catraca Livre**, o sistema necessita de uma arquitetura multi-perfil (multi-site) que:
1. Permita alternar perfis em 1 clique direto no cabeçalho do painel.
2. Isole as credenciais de acesso, endpoints e os caches locais de termos (categorias/tags) de cada site.
3. Adapte a interface e o payload de publicação dinamicamente:
   - **Brasil 247**: Fluxo tradicional com foco em Palavra-chave e Meta Descrição via Yoast SEO / RankMath.
   - **Catraca Livre**: Exibe campo de **Linha Fina** (enviado como *Post Meta* configurável, ex: `subtitulo` / `linha_fina`), campo de **HTML personalizado** do artigo, e campo de **Resumo** (onde é inserida a metadescrição, enviada para o campo nativo `excerpt` do WordPress sem redundância na aba de SEO).

---

## 2. Decisões de Arquitetura (Socratic Gate - Opção A)
- **Armazenamento:** `data/perfis.json` contendo a lista de perfis e o ponteiro `perfil_ativo`.
- **Linha Fina:** Tratada via *Post Meta* no WordPress (chaves configuráveis por perfil com fallbacks automáticos para `subtitulo`, `linha_fina`, `_subtitulo`).
- **Resumo vs SEO:** No Catraca Livre, a metadescrição vai diretamente para o `excerpt` (`post_excerpt`), dispensando e ocultando a aba de campos redundantes de Yoast SEO.
- **Isolamento de Cache:** Cache de categorias e tags separado por ID de perfil (`wp_terms_cache_{id}.json` ou chaves isoladas no JSON de cache).

---

## 3. Estrutura de Dados (`data/perfis.json`)
```json
{
  "perfil_ativo": "catraca-livre",
  "perfis": [
    {
      "id": "brasil-247",
      "nome": "Brasil 247",
      "wp_url": "https://brasil247.com",
      "wp_usuario": "usuario_b247",
      "wp_senha_aplicativo": "xxxx xxxx xxxx xxxx",
      "tem_linha_fina": false,
      "meta_key_linha_fina": "linha_fina",
      "usar_resumo": false,
      "usar_seo_yoast": true
    },
    {
      "id": "catraca-livre",
      "nome": "Catraca Livre",
      "wp_url": "https://catracalivre.com.br",
      "wp_usuario": "usuario_catraca",
      "wp_senha_aplicativo": "xxxx xxxx xxxx xxxx",
      "tem_linha_fina": true,
      "meta_key_linha_fina": "subtitulo",
      "usar_resumo": true,
      "usar_seo_yoast": false
    }
  ]
}
```

---

## 4. Plano de Tarefas por Componente

### Fase 1: Backend & Gerenciamento de Perfis
- [ ] **`configuracao.py`**:
  - Implementar leitura/escrita atômica em `data/perfis.json`.
  - Migração automática: se `perfis.json` não existir, inicializar com os perfis "Brasil 247" e "Catraca Livre" (reaproveitando as credenciais do `.env`).
  - Funções de CRUD: `listar_perfis()`, `obter_perfil_ativo()`, `definir_perfil_ativo(id)`, `salvar_perfil(dados)`, `remover_perfil(id)`.
  - Atualizar variáveis globais do módulo quando o perfil for alternado.
- [ ] **`rotas/configuracao.py`**:
  - `GET /api/profiles`: retorna lista de perfis e id ativo.
  - `POST /api/profiles/select`: alterna o perfil ativo e recarrega configurações.
  - `POST /api/profiles/save`: cria ou atualiza um perfil.
  - `DELETE /api/profiles/<id>`: remove um perfil.
  - Manter compatibilidade com rotas `/settings` e `/test-connection`.
- [ ] **`servicos/wordpress.py`**:
  - Separar o cache de termos por perfil (`data/cache_termos_{perfil_id}.json`).
  - Atualizar `cadastrar_post()`:
    - Suportar parâmetros `linha_fina` e `resumo`.
    - No XML-RPC: enviar `post_excerpt: resumo` e custom fields de linha fina.
    - Na REST API: enviar `payload['excerpt'] = resumo` e `meta[meta_key_linha_fina] = linha_fina`.
    - Condicionar o envio de metadados Yoast SEO à flag `usar_seo_yoast` do perfil ativo.
- [ ] **`rotas/publicacao.py`**:
  - Extrair `linha_fina` e `resumo` do payload JSON recebido do frontend e repassar para `cadastrar_post`.

### Fase 2: Interface Frontend (UI/UX)
- [ ] **`modelos/painel.html`**:
  - Header: Adicionar Seletor de Perfil dinâmico (dropdown estilizado com naipes de baralho e badge ativo).
  - Formulário de Artigo:
    - Adicionar bloco de **Linha Fina** (abaixo do Título do Artigo).
    - Adicionar bloco de **Resumo do Artigo** (com contador de caracteres).
    - Criar containers condicionais para alternar visibilidade entre Linha Fina/Resumo (Catraca Livre) e Otimização Yoast SEO (Brasil 247).
  - Modal de Configurações:
    - Adicionar abas/lista de perfis para criar, editar, alternar e excluir perfis com facilidade.
    - Campos para URL, Usuário, Senha de Aplicativo, ativar Linha Fina, definir chave meta e alternar modo Resumo vs Yoast.
- [ ] **`estatico/css/estilo.css`**:
  - Estilização do seletor de perfil no header (`.profile-dropdown`, `.profile-pill`).
  - Estilos dos novos campos de formulário (Linha Fina e Resumo).
  - Estilos de abas de perfis no modal de configurações.
- [ ] **`estatico/js/principal.js`**:
  - Carregamento inicial de perfis via `/api/profiles` e renderização do seletor no header.
  - Handler de alternância de perfil:
    - Troca o perfil ativo no backend.
    - Atualiza conexão e recarrega categorias correspondentes.
    - Ajusta visibilidade dos campos (mostra/oculta Linha Fina, Resumo e Yoast).
  - Coleta de `linha_fina` e `resumo` no envio de artigo e na exportação/importação de JSON.
  - Gerenciamento completo de perfis no modal (salvar, testar conexão, criar novo, excluir).

### Fase 3: Testes e Validação
- [ ] **`tests/test_perfis.py`**:
  - Testes unitários de CRUD de perfis.
  - Teste de isolamento de cache de termos por perfil.
  - Teste de publicação com Linha Fina e Resumo (Catraca Livre) vs Yoast SEO (Brasil 247).
- [ ] Executar suíte de testes com `pytest` e verificar funcionamento.
