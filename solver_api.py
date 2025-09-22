from flask import Flask, request, jsonify
from solver_poc import resolver_escala_poc
import json

app = Flask(__name__)

@app.route('/api/otimizar_escala', methods=['POST'])
def otimizar_escala():
    # 1. Recebe os dados JSON
    dados_entrada = request.get_json(silent=True)
    if not dados_entrada:
        return jsonify({"status": "ERRO", "mensagem": "Dados JSON inválidos ou ausentes."}), 400

    # 2. Chama a função do seu solver
    resultado = resolver_escala_poc(dados_entrada)

    # 3. Retorna o resultado como JSON
    return jsonify(resultado)

if __name__ == '__main__':
    # Roda o servidor web
    app.run(host='0.0.0.0', port=5000)