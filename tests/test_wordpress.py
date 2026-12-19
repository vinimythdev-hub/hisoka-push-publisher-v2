import unittest
from unittest.mock import patch, MagicMock
import os
import json
import tempfile
from datetime import datetime
from servicos.wordpress import (
    converter_para_gutenberg,
    obter_ou_criar_tags,
    obter_ou_criar_categorias
)

class TestWordpressConverter(unittest.TestCase):
    def test_empty_html(self):
        self.assertEqual(converter_para_gutenberg(""), "")
        self.assertEqual(converter_para_gutenberg(None), "")

    def test_simple_paragraph(self):
        html = "<p>Olá mundo</p>"
        expected = "<!-- wp:paragraph -->\n<p>Olá mundo</p>\n<!-- /wp:paragraph -->"
        self.assertEqual(converter_para_gutenberg(html), expected)

    def test_preserves_wp_html_blocks(self):
        html = (
            "<p>Parágrafo 1</p>\n"
            "<!-- wp:html -->\n"
            '<div class="custom-card">\n'
            '  <span>Texto intacto</span>\n'
            '</div>\n'
            "<!-- /wp:html -->\n"
            "<p>Parágrafo 2</p>"
        )
        expected = (
            "<!-- wp:paragraph -->\n"
            "<p>Parágrafo 1</p>\n"
            "<!-- /wp:paragraph -->\n\n"
            "<!-- wp:html -->\n"
            '<div class="custom-card">\n'
            '  <span>Texto intacto</span>\n'
            '</div>\n'
            "<!-- /wp:html -->\n\n"
            "<!-- wp:paragraph -->\n"
            "<p>Parágrafo 2</p>\n"
            "<!-- /wp:paragraph -->"
        )
        self.assertEqual(converter_para_gutenberg(html), expected)

    def test_preserves_other_wp_blocks(self):
        html = (
            "<h2>Título</h2>\n"
            "<!-- wp:separator /-->\n"
            "<p>Parágrafo</p>"
        )
        expected = (
            "<!-- wp:heading -->\n"
            "<h2>Título</h2>\n"
            "<!-- /wp:heading -->\n\n"
            "<!-- wp:separator /-->\n\n"
            "<!-- wp:paragraph -->\n"
            "<p>Parágrafo</p>\n"
            "<!-- /wp:paragraph -->"
        )
        self.assertEqual(converter_para_gutenberg(html), expected)

    def test_youtube_embed_conversion(self):
        url = "https://www.youtube.com/watch?v=9Ka5lY0wn2I"
        html = f"<p>Texto antes</p>\n{url}\n<h2>Título depois</h2>"
        result = converter_para_gutenberg(html)
        self.assertIn('<!-- wp:embed {"url":"https://www.youtube.com/watch?v=9Ka5lY0wn2I"', result)
        self.assertIn('wp-block-embed-youtube', result)

    def test_preserves_style_and_nested_b247_cards_in_wp_html(self):
        html = (
            '<style>.b247-key-points-card{color:#0f3e66;}</style>'
            '<div class="google-auto-ads-ignore b247-key-points-card">'
            '<div class="b247-header"><span class="b247-title">Pontos-Chave</span></div>'
            '<ul class="b247-list"><li class="b247-item"><span><b>Item:</b> detalhe.</span></li></ul>'
            '</div>\n\n'
            '<p>Parágrafo normal.</p>\n\n'
            '<h2>Subtítulo</h2>\n\n'
            '<ul><li><b>Lista normal</b></li></ul>\n\n'
            '<style>\n.b247-warning-card{padding:24px}\n</style>\n\n'
            '<div class="b247-warning-card">'
            '<div class="b247-header">Guia</div>'
            '<div class="b247-grid">'
            '<div class="b247-box b247-avoid"><div class="b247-box-title">Evitar</div><ul class="b247-box-list"><li>X</li></ul></div>'
            '<div class="b247-box b247-correct"><div class="b247-box-title">Agir</div><ul class="b247-box-list"><li>Y</li></ul></div>'
            '</div></div>\n\n'
            '<style>.b247-read-also-card{padding:20px}</style>\n'
            '<div class="b247-read-also-card">'
            '<div class="b247-header">Leia Também</div>'
            '<a href="https://example.com" target="_blank" class="b247-content-link">'
            '<p class="b247-item-title">Artigo relacionado</p><span class="b247-arrow">➔</span>'
            '</a></div>'
        )
        result = converter_para_gutenberg(html)

        self.assertNotIn('<!-- wp:group -->', result)
        self.assertIn(
            '<!-- wp:html -->\n'
            '<style>.b247-key-points-card{color:#0f3e66;}</style>'
            '<div class="google-auto-ads-ignore b247-key-points-card">'
            '<div class="b247-header"><span class="b247-title">Pontos-Chave</span></div>'
            '<ul class="b247-list"><li class="b247-item"><span><b>Item:</b> detalhe.</span></li></ul>'
            '</div>\n'
            '<!-- /wp:html -->',
            result
        )
        self.assertIn('<!-- wp:paragraph -->\n<p>Parágrafo normal.</p>\n<!-- /wp:paragraph -->', result)
        self.assertIn('<!-- wp:heading -->\n<h2>Subtítulo</h2>\n<!-- /wp:heading -->', result)
        self.assertIn('<!-- wp:list -->\n<ul><li><b>Lista normal</b></li></ul>\n<!-- /wp:list -->', result)
        self.assertIn(
            '<!-- wp:html -->\n'
            '<style>\n.b247-warning-card{padding:24px}\n</style>\n\n'
            '<div class="b247-warning-card">'
            '<div class="b247-header">Guia</div>'
            '<div class="b247-grid">'
            '<div class="b247-box b247-avoid"><div class="b247-box-title">Evitar</div><ul class="b247-box-list"><li>X</li></ul></div>'
            '<div class="b247-box b247-correct"><div class="b247-box-title">Agir</div><ul class="b247-box-list"><li>Y</li></ul></div>'
            '</div></div>\n'
            '<!-- /wp:html -->',
            result
        )
        self.assertIn(
            '<!-- wp:html -->\n'
            '<style>.b247-read-also-card{padding:20px}</style>\n'
            '<div class="b247-read-also-card">'
            '<div class="b247-header">Leia Também</div>'
            '<a href="https://example.com" target="_blank" class="b247-content-link">'
            '<p class="b247-item-title">Artigo relacionado</p><span class="b247-arrow">➔</span>'
            '</a></div>\n'
            '<!-- /wp:html -->',
            result
        )
        # Nenhum </div> órfão ou <p> interno extraído para fora do card
        self.assertEqual(result.count('<!-- wp:paragraph -->'), 1)
        self.assertEqual(result.count('<!-- wp:list -->'), 1)

    def test_unescaped_less_than_inside_paragraph(self):
        html = "<p>Valor 3 < 5 no texto</p><p>Segundo</p>"
        expected = (
            "<!-- wp:paragraph -->\n<p>Valor 3 < 5 no texto</p>\n<!-- /wp:paragraph -->\n\n"
            "<!-- wp:paragraph -->\n<p>Segundo</p>\n<!-- /wp:paragraph -->"
        )
        self.assertEqual(converter_para_gutenberg(html), expected)

class TestWordpressCache(unittest.TestCase):
    @patch('servicos.wordpress.CAMINHO_CACHE_TERMOS')
    def test_cache_hit_tags_e_categorias(self, mock_cache_path):
        with tempfile.NamedTemporaryFile(mode='w+', delete=False, encoding='utf-8') as tmp:
            test_cache = {
                "last_sync": datetime.now().isoformat(),
                "categories": {
                    "tecnologia": {"id": 10, "name": "Tecnologia"}
                },
                "tags": {
                    "python": {"id": 20, "name": "Python"}
                }
            }
            json.dump(test_cache, tmp)
            tmp_path = tmp.name

        with patch('servicos.wordpress.CAMINHO_CACHE_TERMOS', tmp_path):
            with patch('servicos.wordpress._scraper') as mock_scraper:
                # Com Cache HIT, 0 chamadas no _scraper devem ser feitas!
                cat_ids = obter_ou_criar_categorias(["Tecnologia"])
                self.assertEqual(cat_ids, [10])

                tag_ids = obter_ou_criar_tags(["Python"])
                self.assertEqual(tag_ids, [20])

                mock_scraper.get.assert_not_called()
                mock_scraper.post.assert_not_called()

        if os.path.exists(tmp_path):
            os.remove(tmp_path)

class TestJpgConverter(unittest.TestCase):
    def test_conversao_imagem_para_jpg(self):
        from PIL import Image
        from io import BytesIO
        from servicos.wordpress import converter_imagem_para_jpg

        # Criar uma imagem PNG simples em memória
        img = Image.new('RGB', (100, 100), color='red')
        buf = BytesIO()
        img.save(buf, format='PNG')
        bytes_png = buf.getvalue()

        # Executar conversão
        bytes_jpg, novo_nome, mime_type = converter_imagem_para_jpg(bytes_png, "minha_foto.png", "image/png")

        self.assertTrue(novo_nome.endswith('.jpg'))
        self.assertEqual(mime_type, "image/jpeg")
        self.assertGreater(len(bytes_jpg), 0)

        # Verificar se a imagem resultante é um JPEG válido com dimensão 1200x720
        img_result = Image.open(BytesIO(bytes_jpg))
        self.assertEqual(img_result.format, 'JPEG')
        self.assertEqual(img_result.size, (1200, 720))

    def test_conversao_transparencia_para_jpg(self):
        from PIL import Image
        from io import BytesIO
        from servicos.wordpress import converter_imagem_para_jpg

        # Criar imagem RGBA transparente com ponto vermelho
        img = Image.new('RGBA', (50, 50), (0, 0, 0, 0))
        img.putpixel((25, 25), (255, 0, 0, 255))
        buf = BytesIO()
        img.save(buf, format='PNG')
        bytes_rgba = buf.getvalue()

        bytes_jpg, novo_nome, mime_type = converter_imagem_para_jpg(bytes_rgba, "icone_transparente.png", "image/png")

        self.assertTrue(novo_nome.endswith('.jpg'))
        self.assertEqual(mime_type, "image/jpeg")

        # Verificar se a imagem convertida foi preenchida com fundo branco onde era transparente
        img_result = Image.open(BytesIO(bytes_jpg))
        self.assertEqual(img_result.format, 'JPEG')
        self.assertEqual(img_result.mode, 'RGB')
        # Píxel (0, 0) era transparente, agora deve ser branco (255, 255, 255)
        self.assertEqual(img_result.getpixel((0, 0)), (255, 255, 255))

class TestWebPConverter(unittest.TestCase):
    def test_conversao_imagem_para_webp(self):
        from PIL import Image
        from io import BytesIO
        from servicos.wordpress import converter_imagem_para_webp

        # Criar uma imagem PNG simples em memória
        img = Image.new('RGB', (100, 100), color='red')
        buf = BytesIO()
        img.save(buf, format='PNG')
        bytes_png = buf.getvalue()

        # Executar conversão
        bytes_webp, novo_nome, mime_type = converter_imagem_para_webp(bytes_png, "minha_foto.png", "image/png")

        self.assertTrue(novo_nome.endswith('.webp'))
        self.assertEqual(mime_type, "image/webp")
        self.assertGreater(len(bytes_webp), 0)

        # Verificar se a imagem resultante é um WebP válido lido pelo Pillow com a dimensão 1200x720
        img_result = Image.open(BytesIO(bytes_webp))
        self.assertEqual(img_result.format, 'WEBP')
        self.assertEqual(img_result.size, (1200, 720))

class TestExecutarRequisicaoWP(unittest.TestCase):
    @patch('servicos.wordpress._scraper')
    @patch('servicos.wordpress.criar_novo_scraper')
    @patch('servicos.wordpress.time.sleep')
    def test_retry_on_ssl_error(self, mock_sleep, mock_criar_scraper, mock_scraper_init):
        from requests.exceptions import SSLError
        from servicos.wordpress import executar_requisicao_wp

        mock_response = MagicMock()
        mock_response.status_code = 200

        # Primeira tentativa lança SSLError, segunda é bem-sucedida
        mock_scraper_init.post.side_effect = SSLError("SSLEOFError occurred")
        
        mock_scraper_novo = MagicMock()
        mock_scraper_novo.post.return_value = mock_response
        mock_criar_scraper.return_value = mock_scraper_novo

        resp = executar_requisicao_wp("POST", "https://example.com/api", retentativas=2)
        self.assertEqual(resp.status_code, 200)
        mock_scraper_init.post.assert_called_once()
        mock_scraper_novo.post.assert_called_once()
        mock_sleep.assert_called_once()

class TestCadastrarPost(unittest.TestCase):
    @patch('configuracao.obter_perfil_ativo', return_value={'usar_seo_yoast': True, 'usar_resumo': False, 'tem_linha_fina': False})
    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://example.com')
    @patch('configuracao.WP_USUARIO', 'admin')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass')
    def test_cadastrar_post_xmlrpc_sucesso(self, mock_carregar, mock_server_proxy, mock_perfil):
        from servicos.wordpress import cadastrar_post

        mock_servidor = MagicMock()
        mock_servidor.wp.newPost.return_value = 999
        mock_servidor.wp.getPost.return_value = {'link': 'https://example.com/post-xmlrpc/', 'post_name': 'post-xmlrpc'}
        mock_server_proxy.return_value = mock_servidor

        dados = {
            "title": "Post XML-RPC Teste",
            "content": "<p>Conteudo XML-RPC</p>",
            "focus_keyword": "palavra chave xmlrpc",
            "meta_description": "metadescricao xmlrpc",
            "post_status": "publish",
            "featured_media": 55
        }

        sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 999)
        self.assertIn("XML-RPC", msg)
        self.assertEqual(link, "https://example.com/post-xmlrpc/")

        # Verificar se os custom_fields de SEO e post_thumbnail foram passados no XML-RPC
        args, kwargs = mock_servidor.wp.newPost.call_args
        dados_post_sent = args[3]
        self.assertEqual(dados_post_sent.get('post_thumbnail'), 55)
        custom_fields_sent = dados_post_sent.get('custom_fields', [])
        keys_sent = [cf['key'] for cf in custom_fields_sent]
        
        self.assertIn('_thumbnail_id', keys_sent)
        self.assertIn('_yoast_wpseo_focuskw', keys_sent)
        self.assertIn('_yoast_wpseo_metadesc', keys_sent)
        self.assertIn('_rank_math_focus_keyword', keys_sent)
        self.assertIn('_rank_math_description', keys_sent)

    @patch('configuracao.obter_perfil_ativo', return_value={'usar_seo_yoast': True, 'usar_resumo': False, 'tem_linha_fina': False})
    @patch('servicos.wordpress.executar_requisicao_wp')
    @patch('xmlrpc.client.ServerProxy')
    @patch('configuracao.carregar_configuracoes')
    @patch('configuracao.WP_URL', 'https://example.com')
    @patch('configuracao.WP_USUARIO', 'admin')
    @patch('configuracao.WP_SENHA_APLICATIVO', 'pass')
    def test_cadastrar_post_fallback_rest_api(self, mock_carregar, mock_server_proxy, mock_executar, mock_perfil):
        from servicos.wordpress import cadastrar_post

        # Simular falha/bloqueio no XML-RPC
        mock_server_proxy.side_effect = Exception("XML-RPC desativado")

        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {"id": 123, "link": "https://example.com/meu-post/", "slug": "meu-post"}
        mock_executar.return_value = mock_resp

        dados = {
            "title": "Post de Teste Fallback",
            "content": "<p>Conteudo</p>",
            "focus_keyword": "palavra chave",
            "meta_description": "minha metadescricao",
            "post_status": "publish",
            "featured_media": 77
        }

        sucesso, msg, post_id, status, link = cadastrar_post(dados, rate_limit=False)

        self.assertTrue(sucesso)
        self.assertEqual(post_id, 123)

        # Verificar se o payload REST API continha featured_media e as chaves de SEO
        args, kwargs = mock_executar.call_args
        json_sent = kwargs.get('json', {})
        self.assertEqual(json_sent.get('featured_media'), 77)
        meta_sent = json_sent.get('meta', {})

        self.assertEqual(meta_sent.get('_yoast_wpseo_focuskw'), "palavra chave")
        self.assertEqual(meta_sent.get('yoast_wpseo_focuskw'), "palavra chave")
        self.assertEqual(meta_sent.get('rank_math_focus_keyword'), "palavra chave")
        self.assertEqual(meta_sent.get('_yoast_wpseo_metadesc'), "minha metadescricao")
        self.assertEqual(meta_sent.get('yoast_wpseo_metadesc'), "minha metadescricao")
        self.assertEqual(meta_sent.get('rank_math_description'), "minha metadescricao")

if __name__ == '__main__':
    unittest.main()

