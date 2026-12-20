import unittest
import os
import tempfile
import shutil
from unittest.mock import patch, MagicMock
from app import app
import configuracao
from servicos.wordpress import cadastrar_post

class TestPerfisConfiguracao(unittest.TestCase):
    def setUp(self):
        # Cria diretório temporário para isolar perfis.json nos testes de configuração
        self.test_dir = tempfile.mkdtemp()
        self.mock_caminho_perfis = os.path.join(self.test_dir, "perfis.json")
        self.mock_caminho_data = self.test_dir

        self.patcher_perfis = patch('configuracao.CAMINHO_PERFIS', self.mock_caminho_perfis)
        self.patcher_data = patch('configuracao.CAMINHO_DATA_DIR', self.mock_caminho_data)
        self.patcher_perfis.start()
        self.patcher_data.start()

    def tearDown(self):
        self.patcher_perfis.stop()
        self.patcher_data.stop()
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir)

    def test_carregar_perfis_padrao_quando_arquivo_nao_existe(self):
        perfis_dados = configuracao.carregar_perfis_json()
        self.assertIn("perfis", perfis_dados)
        self.assertIn("perfil_ativo", perfis_dados)
        ids = [p["id"] for p in perfis_dados["perfis"]]
        self.assertIn("catraca-livre", ids)
        self.assertIn("brasil-247", ids)

    def test_selecionar_perfil_ativo(self):
        configuracao.carregar_perfis_json()
        sucesso, msg = configuracao.selecionar_perfil_ativo("brasil-247")
        self.assertTrue(sucesso)
        perfil = configuracao.obter_perfil_ativo()
        self.assertEqual(perfil.get("id"), "brasil-247")

        sucesso_invalido, msg_invalido = configuracao.selecionar_perfil_ativo("perfil-inexistente")
        self.assertFalse(sucesso_invalido)

    def test_salvar_novo_perfil_e_atualizar(self):
        configuracao.carregar_perfis_json()
        novo_perfil = {
            "id": "novo-portal",
            "nome": "Novo Portal Notícias",
            "wp_url": "https://novoportal.com.br",
            "wp_usuario": "editor",
            "wp_senha_aplicativo": "abcd 1234",
            "tem_linha_fina": True,
            "meta_key_linha_fina": "sub_titulo",
            "usar_resumo": True,
            "usar_seo_yoast": False
        }
        sucesso, msg = configuracao.salvar_perfil(novo_perfil)
        self.assertTrue(sucesso)

        perfis = configuracao.obter_todos_perfis().get("perfis", [])
        ids = [p["id"] for p in perfis]
        self.assertIn("novo-portal", ids)

        # Atualizar
        novo_perfil["nome"] = "Novo Portal Editado"
        sucesso, msg = configuracao.salvar_perfil(novo_perfil)
        self.assertTrue(sucesso)
        perfil_atualizado = next(p for p in configuracao.obter_todos_perfis().get("perfis", []) if p["id"] == "novo-portal")
        self.assertEqual(perfil_atualizado["nome"], "Novo Portal Editado")

    def test_excluir_perfil(self):
        configuracao.carregar_perfis_json()
        # Não deve permitir excluir perfil ativo
        configuracao.selecionar_perfil_ativo("catraca-livre")
        sucesso_ativo, msg = configuracao.excluir_perfil("catraca-livre")
        self.assertFalse(sucesso_ativo)

        # Excluir brasil-247 quando catraca-livre está ativo
        sucesso, msg = configuracao.excluir_perfil("brasil-247")
        self.assertTrue(sucesso)
        ids = [p["id"] for p in configuracao.obter_todos_perfis().get("perfis", [])]
        self.assertNotIn("brasil-247", ids)

class TestCadastrarPostPerfilCatracaLivre(unittest.TestCase):
    def setUp(self):
        self.perfil_catraca = {
            "id": "catraca-livre",
            "nome": "Catraca Livre",
            "wp_url": "https://catracalivre.com.br",
            "wp_usuario": "vinicius",
            "wp_senha_aplicativo": "pass-app",
            "tem_linha_fina": True,
            "meta_key_linha_fina": "subtitulo",
            "usar_resumo": True,
            "usar_seo_yoast": False
        }

    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://catracalivre.com.br')
    @patch('configuracao.WP_USUARIO', 'vinicius')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass-app')
    def test_catraca_livre_xmlrpc_linha_fina_e_resumo_sem_yoast(self, mock_carregar, mock_server_proxy):
        mock_servidor = MagicMock()
        mock_servidor.wp.newPost.return_value = 501
        mock_servidor.wp.getPost.return_value = {'link': 'https://catracalivre.com.br/artigo-teste/', 'post_name': 'artigo-teste'}
        mock_server_proxy.return_value = mock_servidor

        dados = {
            "title": "Festival de Cinema ao Ar Livre",
            "content": "<p>Programação completa do festival com entrada gratuita.</p>",
            "linha_fina": "Evento gratuito acontece neste fim de semana em SP",
            "resumo": "Confira os horários e atrações do festival gratuito de cinema.",
            "meta_description": "Não deve sobrescrever resumo se já fornecido",
            "focus_keyword": "cinema gratuito sp",
            "post_status": "publish",
            "featured_media": 300
        }

        with patch('configuracao.obter_perfil_ativo', return_value=self.perfil_catraca):
            sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 501)

        args, kwargs = mock_servidor.wp.newPost.call_args
        dados_post = args[3]

        # 1. Verifica se resumo foi para post_excerpt
        self.assertEqual(dados_post.get('post_excerpt'), "Confira os horários e atrações do festival gratuito de cinema.")

        # 2. Verifica se linha fina foi para os custom fields
        custom_fields = dados_post.get('custom_fields', [])
        keys_sent = [cf['key'] for cf in custom_fields]
        subtitulos_sent = [cf['value'] for cf in custom_fields if cf['key'] == 'subtitulo']
        self.assertIn('subtitulo', keys_sent)
        self.assertEqual(subtitulos_sent[0], "Evento gratuito acontece neste fim de semana em SP")

        # 3. Verifica que campos Yoast SEO / RankMath foram omitidos (usar_seo_yoast = False)
        self.assertNotIn('_yoast_wpseo_focuskw', keys_sent)
        self.assertNotIn('_yoast_wpseo_metadesc', keys_sent)
        self.assertNotIn('_rank_math_focus_keyword', keys_sent)

    @patch('servicos.wordpress.executar_requisicao_wp')
    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://catracalivre.com.br')
    @patch('configuracao.WP_USUARIO', 'vinicius')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass-app')
    def test_catraca_livre_rest_api_fallback_linha_fina_e_resumo_sem_yoast(self, mock_carregar, mock_server_proxy, mock_executar):
        mock_server_proxy.side_effect = Exception("XML-RPC desativado")

        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {"id": 502, "link": "https://catracalivre.com.br/artigo-fallback/", "slug": "artigo-fallback"}
        mock_executar.return_value = mock_resp

        dados = {
            "title": "Exposição Grátis no Centro Cultural",
            "content": "<p>Arte contemporânea em destaque.</p>",
            "linha_fina": "Mostra reúne mais de 50 artistas nacionais",
            "resumo": "Saiba como visitar a nova exposição gratuita no Centro.",
            "meta_description": "Meta desc que deve ser ignorada no Yoast",
            "focus_keyword": "exposicao gratis sp",
            "post_status": "publish",
            "featured_media": 400
        }

        with patch('configuracao.obter_perfil_ativo', return_value=self.perfil_catraca):
            sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 502)

        args, kwargs = mock_executar.call_args
        json_sent = kwargs.get('json', {})

        # 1. Verifica resumo em excerpt
        self.assertEqual(json_sent.get('excerpt'), "Saiba como visitar a nova exposição gratuita no Centro.")

        # 2. Verifica linha fina em meta['subtitulo']
        meta_sent = json_sent.get('meta', {})
        self.assertEqual(meta_sent.get('subtitulo'), "Mostra reúne mais de 50 artistas nacionais")

        # 3. Verifica ausência de campos Yoast/RankMath em meta
        self.assertNotIn('_yoast_wpseo_focuskw', meta_sent)
        self.assertNotIn('yoast_wpseo_focuskw', meta_sent)
        self.assertNotIn('_yoast_wpseo_metadesc', meta_sent)
        self.assertNotIn('rank_math_focus_keyword', meta_sent)

    @patch('servicos.wordpress.executar_requisicao_wp')
    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://catracalivre.com.br')
    @patch('configuracao.WP_USUARIO', 'vinicius')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass-app')
    def test_catraca_livre_com_yoast_seo_palavra_chave_e_sem_linha_fina_resumo(self, mock_carregar, mock_server_proxy, mock_executar):
        mock_server_proxy.side_effect = Exception("XML-RPC desativado")

        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {"id": 601, "link": "https://catracalivre.com.br/artigo-seo/", "slug": "artigo-seo"}
        mock_executar.return_value = mock_resp

        perfil_catraca_atualizado = {
            "id": "catraca-livre",
            "nome": "Catraca Livre",
            "wp_url": "https://catracalivre.com.br",
            "wp_usuario": "vinicius",
            "wp_senha_aplicativo": "pass-app",
            "tem_linha_fina": False,
            "meta_key_linha_fina": "subtitulo",
            "usar_resumo": False,
            "usar_seo_yoast": True
        }

        dados = {
            "title": "Novo Festival no Parque Ibirapuera",
            "content": "<p>Tudo sobre o evento musical gratuito.</p>",
            "focus_keyword": "festival ibirapuera",
            "meta_description": "Confira a programação completa do festival no Parque Ibirapuera.",
            "post_status": "publish"
        }

        with patch('configuracao.obter_perfil_ativo', return_value=perfil_catraca_atualizado):
            sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 601)

        args, kwargs = mock_executar.call_args
        json_sent = kwargs.get('json', {})
        meta_sent = json_sent.get('meta', {})

        # 1. Verifica que palavra-chave foi enviada para os metadados de SEO
        self.assertEqual(meta_sent.get('_yoast_wpseo_focuskw'), "festival ibirapuera")
        self.assertEqual(meta_sent.get('_yoast_wpseo_metadesc'), "Confira a programação completa do festival no Parque Ibirapuera.")
        
        # 2. Verifica que excerpt e linha fina não foram enviados
        self.assertNotIn('excerpt', json_sent)
        self.assertNotIn('subtitulo', meta_sent)

    @patch('servicos.wordpress.executar_requisicao_wp')
    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://catracalivre.com.br')
    @patch('configuracao.WP_USUARIO', 'vinicius')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass-app')
    def test_catraca_livre_sem_yoast_e_sem_resumo_sem_metadescricao(self, mock_carregar, mock_server_proxy, mock_executar):
        mock_server_proxy.side_effect = Exception("XML-RPC desativado")

        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {"id": 701, "link": "https://catracalivre.com.br/artigo-sem-meta/", "slug": "artigo-sem-meta"}
        mock_executar.return_value = mock_resp

        perfil_catraca_sem_meta = {
            "id": "catraca-livre",
            "nome": "Catraca Livre",
            "wp_url": "https://catracalivre.com.br",
            "wp_usuario": "vinicius",
            "wp_senha_aplicativo": "pass-app",
            "tem_linha_fina": True,
            "meta_key_linha_fina": "subtitulo",
            "usar_resumo": False,
            "usar_seo_yoast": False
        }

        dados = {
            "title": "Novo Espaço Cultural Aberto",
            "content": "<p>Visitas gratuitas de terça a domingo.</p>",
            "linha_fina": "Entrada franca mediante retirada online",
            "focus_keyword": "deve ser ignorada",
            "meta_description": "metadescricao que deve ser ignorada",
            "resumo": "resumo que deve ser ignorado",
            "post_status": "publish"
        }

        with patch('configuracao.obter_perfil_ativo', return_value=perfil_catraca_sem_meta):
            sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 701)

        args, kwargs = mock_executar.call_args
        json_sent = kwargs.get('json', {})
        meta_sent = json_sent.get('meta', {})

        # 1. Linha fina deve estar presente
        self.assertEqual(meta_sent.get('subtitulo'), "Entrada franca mediante retirada online")

        # 2. Nenhum campo de metadescrição nem Yoast deve estar presente
        self.assertNotIn('_yoast_wpseo_metadesc', meta_sent)
        self.assertNotIn('yoast_wpseo_metadesc', meta_sent)
        self.assertNotIn('_rank_math_description', meta_sent)
        self.assertNotIn('_yoast_wpseo_focuskw', meta_sent)

        # 3. Excerpt nativo não deve estar presente
        self.assertNotIn('excerpt', json_sent)

class TestRotasPerfisAPI(unittest.TestCase):
    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        self.auth_headers = {"X-Hisoka-Token": app.config["API_AUTH_TOKEN"]}

    @patch('configuracao.obter_todos_perfis')
    @patch('configuracao.obter_perfil_ativo')
    def test_api_profiles_get(self, mock_ativo, mock_todos):
        mock_todos.return_value = {
            "perfil_ativo": "p1",
            "perfis": [
                {"id": "p1", "nome": "Portal 1"},
                {"id": "p2", "nome": "Portal 2"}
            ]
        }
        mock_ativo.return_value = {"id": "p1", "nome": "Portal 1"}

        response = self.app.get('/api/profiles', headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        data = response.get_json()
        self.assertTrue(data.get("success"))
        self.assertEqual(len(data.get("perfis")), 2)

    @patch('configuracao.selecionar_perfil_ativo')
    @patch('configuracao.obter_perfil_ativo')
    def test_api_profiles_select(self, mock_ativo, mock_selecionar):
        mock_selecionar.return_value = (True, "Perfil ativado com sucesso.")
        mock_ativo.return_value = {"id": "catraca-livre", "nome": "Catraca Livre"}
        response = self.app.post('/api/profiles/select', json={"profile_id": "catraca-livre"}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))

        # Teste com payload sem profile_id
        response_invalido = self.app.post('/api/profiles/select', json={}, headers=self.auth_headers)
        self.assertEqual(response_invalido.status_code, 400)

    @patch('configuracao.salvar_perfil')
    def test_api_profiles_save(self, mock_salvar):
        mock_salvar.return_value = (True, {"id": "teste-save", "nome": "Perfil Teste"})
        novo_perfil = {
            "id": "teste-save",
            "nome": "Perfil Teste",
            "wp_url": "https://teste.com",
            "wp_usuario": "user",
            "wp_senha_aplicativo": "pass"
        }
        response = self.app.post('/api/profiles/save', json=novo_perfil, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))

        # Teste com payload vazio
        response_invalido = self.app.post('/api/profiles/save', json={}, headers=self.auth_headers)
        self.assertEqual(response_invalido.status_code, 400)

    @patch('configuracao.excluir_perfil')
    def test_api_profiles_delete(self, mock_excluir):
        mock_excluir.return_value = (True, "Perfil excluído com sucesso.")
        response = self.app.delete('/api/profiles/p-delete', headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))

if __name__ == '__main__':
    unittest.main()
