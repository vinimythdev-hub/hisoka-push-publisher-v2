import logging
import sys
import os
from flask import Flask
import configuracao
from rotas.geral import bp_geral
from rotas.publicacao import bp_publicacao
from rotas.configuracao import bp_configuracao
from rotas.categorias import bp_categorias

# Configuração de logging profissional
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Determinar os caminhos de templates e estáticos (compatível com PyInstaller)
if getattr(sys, 'frozen', False):
    # Se estiver rodando como executável compilado (.exe) pelo PyInstaller
    diretorio_templates = os.path.join(sys._MEIPASS, 'modelos')
    diretorio_estatico = os.path.join(sys._MEIPASS, 'estatico')
else:
    # Se estiver rodando em desenvolvimento (.py)
    diretorio_templates = 'modelos'
    diretorio_estatico = 'estatico'

# Inicializar Flask com as pastas personalizadas e traduzidas
app = Flask(
    __name__,
    template_folder=diretorio_templates,
    static_folder=diretorio_estatico,
    static_url_path='/estatico'
)

# Registrar Blueprints das rotas modularizadas
app.register_blueprint(bp_geral)
app.register_blueprint(bp_publicacao)
app.register_blueprint(bp_configuracao)
app.register_blueprint(bp_categorias)

if __name__ == "__main__":
    logging.info(f"Iniciando o servidor local do Hisoka Push V2 em {configuracao.FLASK_HOST}:{configuracao.FLASK_PORTA}...")
    app.run(host=configuracao.FLASK_HOST, port=configuracao.FLASK_PORTA, debug=configuracao.FLASK_DEPURACAO)
