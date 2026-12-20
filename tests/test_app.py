import unittest
from app import app

class TestApp(unittest.TestCase):
    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        self.auth_headers = {"X-Hisoka-Token": app.config["API_AUTH_TOKEN"]}

    def test_home_status_code(self):
        # Envia uma requisição GET para a rota inicial
        response = self.app.get('/')
        # Verifica se o código de status é 200
        self.assertEqual(response.status_code, 200)

    def test_wp_categories_endpoint(self):
        # Envia uma requisição GET para a rota de categorias
        response = self.app.get('/wp-categories', headers=self.auth_headers)
        # Deve responder com status 200
        self.assertEqual(response.status_code, 200)
        # A resposta deve ser JSON
        self.assertTrue(response.is_json)
        # O retorno deve ser do tipo lista/array
        self.assertIsInstance(response.get_json(), list)

    def test_publish_endpoint_invalid_data(self):
        # Envia requisição com dados vazios para ver se retorna validação 400
        response = self.app.post('/publish', json={}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 400)

    def test_publish_bulk_endpoint_invalid_data(self):
        # Envia requisição sem dados para rota /publish-bulk (deve retornar 400)
        response = self.app.post('/publish-bulk', json={}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 400)

        # Envia requisição com lista de artigos vazia (deve retornar 400)
        response = self.app.post('/publish-bulk', json={"articles": []}, headers=self.auth_headers)
        self.assertEqual(response.status_code, 400)

    def test_verificar_slug_missing_param(self):
        # Envia requisição sem o parâmetro ?slug= (deve retornar 400)
        response = self.app.get('/verificar-slug', headers=self.auth_headers)
        self.assertEqual(response.status_code, 400)

    from unittest.mock import patch
    @patch('rotas.publicacao.verificar_slug_existente')
    def test_verificar_slug_existente(self, mock_verificar):
        # Configura o mock para retornar True e o título do post, erro_verificacao como False
        mock_verificar.return_value = (True, "Post Existente", False)
        
        response = self.app.get('/verificar-slug?slug=meu-slug', headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        
        dados = response.get_json()
        self.assertTrue(dados.get("success"))
        self.assertTrue(dados.get("existe"))
        self.assertEqual(dados.get("titulo"), "Post Existente")
        self.assertFalse(dados.get("erro_verificacao"))

    @patch('rotas.publicacao.verificar_slug_existente')
    def test_verificar_slug_nao_existente(self, mock_verificar):
        # Configura o mock para retornar False, erro_verificacao como False
        mock_verificar.return_value = (False, "", False)
        
        response = self.app.get('/verificar-slug?slug=meu-slug-livre', headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        
        dados = response.get_json()
        self.assertTrue(dados.get("success"))
        self.assertFalse(dados.get("existe"))
        self.assertEqual(dados.get("titulo"), "")
        self.assertFalse(dados.get("erro_verificacao"))

    @patch('rotas.publicacao.fazer_upload_midia')
    def test_upload_media_success(self, mock_upload):
        # Configura o mock
        mock_upload.return_value = (True, "Sucesso", 42, "http://localhost/wp-content/uploads/img.png")
        
        import io
        dados = {
            "file": (io.BytesIO(b"dados-da-imagem"), "imagem.png"),
            "title": "Teclado Mecânico",
            "alt_text": "Teclado",
            "caption": "Legenda Teste",
            "description": "Descrição Teste"
        }
        
        response = self.app.post(
            '/upload-media',
            data=dados,
            content_type='multipart/form-data',
            headers=self.auth_headers
        )
        
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.is_json)
        
        retorno = response.get_json()
        self.assertTrue(retorno.get("success"))
        self.assertEqual(retorno.get("media_id"), 42)
        self.assertEqual(retorno.get("media_url"), "http://localhost/wp-content/uploads/img.png")

    def test_upload_media_missing_file(self):
        response = self.app.post(
            '/upload-media',
            data={"title": "Sem arquivo"},
            content_type='multipart/form-data',
            headers=self.auth_headers
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json().get("success"))

    @patch('rotas.publicacao.cadastrar_post')
    def test_publish_with_featured_media(self, mock_cadastrar):
        mock_cadastrar.return_value = (True, "Artigo cadastrado!", 101, "Rascunho", "http://wp/artigo")
        dados = {
            "title": "Artigo com Imagem Destacada",
            "content": "<p>Conteúdo</p>",
            "categories": ["Tech"],
            "featured_media": 42
        }
        response = self.app.post('/publish', json=dados, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))
        mock_cadastrar.assert_called_once()
        args, kwargs = mock_cadastrar.call_args
        self.assertEqual(args[0].get("featured_media"), 42)

    @patch('rotas.publicacao.cadastrar_post')
    def test_publish_bulk_with_featured_media(self, mock_cadastrar):
        mock_cadastrar.return_value = (True, "Sucesso", 102, "Rascunho", "http://wp/artigo2")
        dados = {
            "articles": [
                {
                    "title": "Artigo Bulk 1",
                    "featured_media": 88
                }
            ]
        }
        response = self.app.post('/publish-bulk', json=dados, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))
        mock_cadastrar.assert_called_once()
        args, kwargs = mock_cadastrar.call_args
        self.assertEqual(args[0].get("featured_media"), 88)

    @patch('rotas.publicacao.cadastrar_post')
    def test_publish_with_linha_fina_and_resumo(self, mock_cadastrar):
        mock_cadastrar.return_value = (True, "Artigo cadastrado!", 103, "Publicado", "http://wp/artigo3")
        dados = {
            "title": "Artigo com Linha Fina",
            "content": "<p>Conteúdo com HTML personalizado</p>",
            "linha_fina": "Subtítulo do artigo Catraca Livre",
            "resumo": "Resumo nativo do artigo",
            "categories": ["Cultura"]
        }
        response = self.app.post('/publish', json=dados, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))
        mock_cadastrar.assert_called_once()
        args, kwargs = mock_cadastrar.call_args
        self.assertEqual(args[0].get("linha_fina"), "Subtítulo do artigo Catraca Livre")
        self.assertEqual(args[0].get("resumo"), "Resumo nativo do artigo")

    @patch('rotas.publicacao.cadastrar_post')
    def test_publish_bulk_with_linha_fina_and_resumo(self, mock_cadastrar):
        mock_cadastrar.return_value = (True, "Sucesso", 104, "Publicado", "http://wp/artigo4")
        dados = {
            "articles": [
                {
                    "title": "Artigo Bulk com Linha Fina",
                    "content": "<p>Conteúdo</p>",
                    "linha_fina": "Linha Fina Bulk",
                    "resumo": "Resumo Bulk"
                }
            ]
        }
        response = self.app.post('/publish-bulk', json=dados, headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json().get("success"))
        mock_cadastrar.assert_called_once()
        args, kwargs = mock_cadastrar.call_args
        self.assertEqual(args[0].get("linha_fina"), "Linha Fina Bulk")
        self.assertEqual(args[0].get("resumo"), "Resumo Bulk")

if __name__ == '__main__':
    unittest.main()

