from flask import Blueprint, jsonify, request
from servicos.wordpress import buscar_todas_categorias

bp_categorias = Blueprint('categorias', __name__)

@bp_categorias.route("/wp-categories", methods=["GET"])
def carregar_categorias():
    """
    Busca a lista de categorias cadastradas no WordPress via REST API para carregar no dropdown.
    Suporta o parâmetro ?refresh=1 ou ?force=1 para forçar atualização no WordPress.
    """
    forcar = request.args.get("refresh", "").lower() in ["1", "true"] or request.args.get("force", "").lower() in ["1", "true"]
    categorias = buscar_todas_categorias(forcar=forcar)
    return jsonify(categorias)
