import io
import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

import configuracao
from app import app
from servicos import wordpress


class TestSeguranca(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.auth_headers = {"X-Hisoka-Token": app.config["API_AUTH_TOKEN"]}

    def test_cabecalhos_seguranca_e_csrf_meta_em_home(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('<meta name="csrf-token"', html)
        self.assertIn('/estatico/js/tema-init.js', html)
        self.assertIn('sandbox=""', html)
        self.assertNotIn("localStorage.getItem('wp-pub-theme')", html)

        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)

    def test_bloqueio_sem_token_host_origin_e_sec_fetch_site(self):
        self.assertEqual(self.client.get("/api/profiles").status_code, 401)
        self.assertEqual(self.client.post("/publish", json={}).status_code, 401)
        self.assertEqual(self.client.get("/wp-categories").status_code, 401)

        resp_host = self.client.post(
            "/api/profiles/select",
            json={"profile_id": "brasil247"},
            headers={**self.auth_headers, "Host": "evil.example:5001"},
        )
        self.assertEqual(resp_host.status_code, 403)

        resp_origin = self.client.post(
            "/api/profiles/select",
            json={"profile_id": "brasil247"},
            headers={**self.auth_headers, "Origin": "https://evil.example"},
        )
        self.assertEqual(resp_origin.status_code, 403)

        resp_origin_null = self.client.post(
            "/api/profiles/select",
            json={"profile_id": "brasil247"},
            headers={**self.auth_headers, "Origin": "null"},
        )
        self.assertEqual(resp_origin_null.status_code, 403)

        resp_sec_fetch = self.client.post(
            "/api/profiles/select",
            json={"profile_id": "brasil247"},
            headers={**self.auth_headers, "Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(resp_sec_fetch.status_code, 403)

    @patch("configuracao.obter_todos_perfis")
    @patch("configuracao.obter_perfil_ativo")
    def test_redacao_de_senhas_em_rotas_configuracao(self, mock_ativo, mock_todos):
        perfil_sensivel = {
            "id": "p1",
            "nome": "Portal Teste",
            "wp_url": "https://portal.example",
            "wp_usuario": "editor",
            "wp_senha_aplicativo": "SEGREDO-SUPER-SECRETO",
        }
        mock_todos.return_value = {"perfil_ativo": "p1", "perfis": [perfil_sensivel]}
        mock_ativo.return_value = perfil_sensivel

        resp_profiles = self.client.get("/api/profiles", headers=self.auth_headers)
        self.assertEqual(resp_profiles.status_code, 200)
        dados_profiles = resp_profiles.get_json()
        self.assertNotIn("SEGREDO-SUPER-SECRETO", resp_profiles.get_data(as_text=True))
        self.assertTrue(dados_profiles["perfis"][0]["possui_senha"])
        self.assertEqual(dados_profiles["perfis"][0]["wp_senha_aplicativo"], "")

        with patch("configuracao.WP_URL", "https://portal.example"), patch(
            "configuracao.WP_USUARIO", "editor"
        ), patch("configuracao.WP_SENHA_APLICATIVO", "SEGREDO-SUPER-SECRETO"):
            resp_settings = self.client.get("/settings", headers=self.auth_headers)
            self.assertEqual(resp_settings.status_code, 200)
            dados_settings = resp_settings.get_json()
            self.assertEqual(dados_settings["wp_app_password"], "")
            self.assertTrue(dados_settings["has_app_password"])
            self.assertNotIn("SEGREDO-SUPER-SECRETO", resp_settings.get_data(as_text=True))

    @patch("rotas.configuracao.testar_conexao_wordpress")
    def test_test_connection_nao_vaza_senha_salva_para_url_diferente(self, mock_testar):
        with patch("configuracao.WP_URL", "https://meu-wp-real.example"), patch(
            "configuracao.WP_USUARIO", "admin"
        ), patch("configuracao.WP_SENHA_APLICATIVO", "senha-guardada"):
            resp = self.client.post(
                "/test-connection",
                json={
                    "wp_url": "https://atacante.example",
                    "wp_user": "admin",
                    "wp_app_password": "",
                },
                headers=self.auth_headers,
            )
            self.assertEqual(resp.status_code, 400)
            mock_testar.assert_not_called()

    def test_validacao_ssrf_urls_internas_e_esquemas_invalidos(self):
        urls_proibidas = [
            "http://169.254.169.254/latest/meta-data/",
            "http://127.0.0.1/wp-json",
            "http://localhost:8080",
            "http://10.0.0.5",
            "http://[::1]/",
            "file:///etc/passwd",
            "ftp://exemplo.com",
            "https://user:pass@exemplo.com",
        ]
        for url in urls_proibidas:
            valida, _ = configuracao.validar_url_wordpress(url, resolver_dns=False)
            self.assertFalse(valida, f"URL deveria ser bloqueada: {url}")

        valida_ext, _ = configuracao.validar_url_wordpress("https://www.brasil247.com", resolver_dns=False)
        self.assertTrue(valida_ext)

    def test_testar_conexao_bloqueia_redirect_3xx(self):
        with patch("configuracao.validar_url_wordpress", return_value=(True, "")), patch(
            "servicos.wordpress._scraper.get"
        ) as mock_get:
            mock_resp = MagicMock()
            mock_resp.status_code = 302
            mock_get.return_value = mock_resp

            ok, msg = wordpress.testar_conexao_wordpress("https://portal.example", "u", "p")
            self.assertFalse(ok)
            self.assertIn("Redirecionamento", msg)
            _, kwargs = mock_get.call_args
            self.assertFalse(kwargs.get("allow_redirects", True))

    def test_injeccao_env_e_preservacao_de_senha_ao_salvar_perfil(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            arquivo_perfis = os.path.join(tmpdir, "perfis.json")
            arquivo_env = os.path.join(tmpdir, ".env")
            with patch("configuracao.CAMINHO_PERFIS", arquivo_perfis), patch(
                "configuracao.CAMINHO_ENV", arquivo_env
            ), patch("configuracao.validar_url_wordpress", return_value=(True, "")):
                ok_inj, msg_inj = configuracao.salvar_perfil(
                    {
                        "id": "p-inj",
                        "nome": "Inj",
                        "wp_url": "https://portal.example",
                        "wp_usuario": "admin\nFLASK_DEBUG=True",
                        "wp_senha_aplicativo": "abc",
                    }
                )
                self.assertFalse(ok_inj)
                self.assertIn("inválidos", msg_inj)

                ok_save, perfil_1 = configuracao.salvar_perfil(
                    {
                        "id": "p-ok",
                        "nome": "Portal Seguro",
                        "wp_url": "https://portal.example",
                        "wp_usuario": "admin",
                        "wp_senha_aplicativo": "minha-senha-secreta",
                    }
                )
                self.assertTrue(ok_save)
                self.assertEqual(perfil_1["wp_senha_aplicativo"], "minha-senha-secreta")

                ok_edit, perfil_2 = configuracao.salvar_perfil(
                    {
                        "id": "p-ok",
                        "nome": "Portal Seguro Editado",
                        "wp_url": "https://portal.example",
                        "wp_usuario": "admin",
                        "wp_senha_aplicativo": "",
                    }
                )
                self.assertTrue(ok_edit)
                self.assertEqual(perfil_2["wp_senha_aplicativo"], "minha-senha-secreta")

    def test_conversor_imagem_fail_closed_e_limite_de_pixels(self):
        with self.assertRaises(ValueError):
            wordpress.converter_imagem_para_jpg(b"<html><script>alert(1)</script></html>", "xss.html", "text/html")

        with self.assertRaises(ValueError):
            wordpress.converter_imagem_para_webp(b"not-an-image", "../../evil.php", "application/octet-stream")

        with patch("servicos.wordpress.executar_requisicao_wp") as mock_req:
            ok, msg, media_id, media_url = wordpress.fazer_upload_midia(
                "../../payload.svg",
                b"<svg onload=alert(1)></svg>",
                "image/svg+xml",
                {},
            )
            self.assertFalse(ok)
            self.assertIsNone(media_id)
            self.assertIsNone(media_url)
            self.assertIn("inválido", msg.lower())
            mock_req.assert_not_called()

        # Testa limite de pixels em imagem grande falsa via mock de Image.open
        buf = io.BytesIO()
        Image.new("RGB", (20, 20), color="red").save(buf, format="PNG")
        png_bytes = buf.getvalue()
        with patch("servicos.wordpress._MAX_IMAGE_PIXELS", 100):
            with self.assertRaises(ValueError):
                wordpress.converter_imagem_para_jpg(png_bytes, "../teste?.png", "image/png")

        self.assertEqual(wordpress._sanitizar_nome_imagem("../../etc/passwd?.png", "jpg"), "passwd.jpg")

    def test_parser_html_sem_redos_e_limite_tamanho(self):
        malicioso = "<div " + ("a" * 60000)
        inicio = time.monotonic()
        resultado = wordpress.converter_para_gutenberg(malicioso)
        duracao = time.monotonic() - inicio
        self.assertLess(duracao, 1.0)
        self.assertIn("<div", resultado)

        with self.assertRaises(ValueError):
            wordpress.converter_para_gutenberg("<p>a</p>" * 300000)

    def test_limites_dos_em_rotas_publicacao_e_max_content_length(self):
        self.assertEqual(app.config.get("MAX_CONTENT_LENGTH"), 16 * 1024 * 1024)

        resp_bulk = self.client.post(
            "/publish-bulk",
            json={"articles": [{"title": f"Art {i}"} for i in range(101)]},
            headers=self.auth_headers,
        )
        self.assertEqual(resp_bulk.status_code, 400)

        resp_urls = self.client.post(
            "/extract-urls",
            json={"urls": [str(i) for i in range(101)]},
            headers=self.auth_headers,
        )
        self.assertEqual(resp_urls.status_code, 400)

        resp_longo = self.client.post(
            "/publish",
            json={"title": "Grande", "content": "x" * 2_000_001},
            headers=self.auth_headers,
        )
        self.assertEqual(resp_longo.status_code, 400)

        with patch("rotas.publicacao.MAX_UPLOAD_BYTES", 64):
            resp_upload = self.client.post(
                "/upload-media",
                data={"file": (io.BytesIO(b"A" * 128), "grande.png")},
                content_type="multipart/form-data",
                headers=self.auth_headers,
            )
            self.assertEqual(resp_upload.status_code, 413)

    def test_xmlrpc_usa_transporte_com_timeout(self):
        with patch("configuracao.carregar_configuracoes"), patch(
            "configuracao.WP_URL", "https://portal.example"
        ), patch("configuracao.WP_USUARIO", "admin"), patch(
            "configuracao.WP_SENHA_APLICATIVO", "pass"
        ), patch("configuracao.obter_perfil_ativo", return_value={"id": "p", "wp_url": "https://portal.example"}), patch(
            "configuracao.validar_url_wordpress", return_value=(True, "")
        ), patch("xmlrpc.client.ServerProxy") as mock_proxy, patch(
            "servicos.wordpress.obter_ou_criar_categorias", return_value=[]
        ), patch("servicos.wordpress.obter_ou_criar_tags", return_value=[]), patch(
            "servicos.wordpress.prever_link_final", return_value="https://portal.example/post/"
        ):
            inst = mock_proxy.return_value
            inst.wp.newPost.return_value = "321"

            sucesso, _, post_id, _, _ = wordpress.cadastrar_post(
                {"title": "Post Timeout", "content": "<p>Oi</p>", "post_status": "draft"},
                rate_limit=False,
            )
            self.assertTrue(sucesso)
            self.assertEqual(post_id, 321)
            _, kwargs = mock_proxy.call_args
            self.assertIsInstance(kwargs.get("transport"), wordpress._TimeoutSafeTransport)

    def test_sanitizacao_log_e_padroes_seguros_launcher_e_env_example(self):
        limpo = configuracao.sanitizar_log("ok\r\nforjado\x00")
        self.assertNotIn("\r", limpo)
        self.assertNotIn("\n", limpo)
        self.assertNotIn("\x00", limpo)
        self.assertEqual(limpo.strip(), "ok  forjado")

        with tempfile.TemporaryDirectory() as tmpdir:
            env_vazio = os.path.join(tmpdir, ".env")
            perfis_tmp = os.path.join(tmpdir, "perfis.json")
            with patch.dict(os.environ, {}, clear=True), patch(
                "configuracao.CAMINHO_ENV", env_vazio
            ), patch("configuracao.CAMINHO_PERFIS", perfis_tmp):
                configuracao.carregar_configuracoes()
                self.assertEqual(configuracao.FLASK_HOST, "127.0.0.1")
                self.assertFalse(configuracao.FLASK_DEPURACAO)
        configuracao.carregar_configuracoes()

        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(raiz, ".env.example"), "r", encoding="utf-8") as f:
            env_ex = f.read()
        self.assertIn("FLASK_HOST=127.0.0.1", env_ex)
        self.assertIn("FLASK_DEBUG=False", env_ex)

        with open(os.path.join(raiz, "launcher.cs"), "r", encoding="utf-8") as f:
            cs = f.read()
        self.assertIn("--user-data-dir=", cs)


if __name__ == "__main__":
    unittest.main()
