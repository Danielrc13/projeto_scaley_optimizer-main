import json
from ortools.sat.python import cp_model
from datetime import datetime, timedelta

def carregar_dados_entrada(caminho_arquivo_json):
    try:
        with open(caminho_arquivo_json, 'r', encoding='utf-8') as f:
            dados = json.load(f)
        print("Dados de entrada JSON carregados com sucesso!")
        return dados
    except FileNotFoundError:
        print(f"ERRO: Arquivo de entrada '{caminho_arquivo_json}' não encontrado.")
        return None
    except json.JSONDecodeError:
        print(f"ERRO: Falha ao decodificar o JSON do arquivo '{caminho_arquivo_json}'. Verifique a formatação.")
        return None
    except Exception as e:
        print(f"ERRO inesperado ao carregar dados: {e}")
        return None

def calcular_intervalo_turno_absoluto(data_str, hora_inicio_str, hora_fim_str, duracao_horas_prevista, data_base_periodo_str):
    base_dt = datetime.strptime(data_base_periodo_str, '%Y-%m-%d')
    escala_dt_obj = datetime.strptime(data_str, '%Y-%m-%d')
    offset_dias = (escala_dt_obj - base_dt).days

    h_inicio, m_inicio = map(int, hora_inicio_str.split(':'))
    
    minutos_inicio_dia = h_inicio * 60 + m_inicio
    inicio_absoluto_minutos = (offset_dias * 24 * 60) + minutos_inicio_dia
    
    duracao_minutos = int(float(duracao_horas_prevista) * 60) 
    fim_absoluto_minutos = inicio_absoluto_minutos + duracao_minutos
     
    return inicio_absoluto_minutos, fim_absoluto_minutos, duracao_minutos

def resolver_escala_poc(dados_entrada):
    if not dados_entrada:
        return {"status_solucao": "ERRO_NOS_DADOS_ENTRADA", "mensagem_info": "Dados de entrada não puderam ser carregados."}

    try:
        config_geral = dados_entrada['configuracao_geral']
        periodo_inicio_str = config_geral['periodo_inicio']
        regras_negocio = config_geral['regras_negocio']
        min_descanso_horas = regras_negocio.get('min_descanso_entre_turnos_horas', 8)
        min_descanso_minutos = int(min_descanso_horas * 60)
        print(f"Período de otimização (início): {periodo_inicio_str}")
        print(f"Descanso mínimo entre turnos: {min_descanso_horas} horas ({min_descanso_minutos} minutos)")

        usuarios = dados_entrada.get('usuarios', [])
        turnos_padrao = dados_entrada.get('turnos_padrao', [])
        necessidades = dados_entrada.get('necessidades_de_pessoal', [])

        if not usuarios: print("AVISO: Lista de 'usuarios' está vazia ou ausente.")
        if not turnos_padrao: print("AVISO: Lista de 'turnos_padrao' está vazia ou ausente.")
        if not necessidades:
            print("AVISO: Lista de 'necessidades_de_pessoal' está vazia.")
            return {"status_solucao": "SEM_NECESSIDADES", "mensagem_info": "Nenhuma necessidade de pessoal.", "escalas_geradas": []}

        map_turnos_padrao = {t['id_turno_padrao']: t for t in turnos_padrao}
        
    except KeyError as e:
        return {"status_solucao": "ERRO_JSON_INVALIDO", "mensagem_info": f"Chave faltando: {e}"}
    except TypeError as e:
        return {"status_solucao": "ERRO_JSON_TIPO_INVALIDO", "mensagem_info": f"Problema com tipo de dado: {e}"}

    model = cp_model.CpModel()
    x = {} 
    intervalos_por_usuario = {u_data['id_usuario']: [] for u_data in usuarios}
    map_intervalo_a_detalhes = {} # Para mapear OptionalIntervalVar para sua chave (u,d,t,c)

    data_base_periodo_str = periodo_inicio_str

    print("\n--- Criando Variáveis de Decisão e Intervalos ---")
    variaveis_criadas_count = 0
    for nec in necessidades:
        data_str = nec['data_ocorrencia']
        id_tp = nec['id_turno_padrao']
        id_cf = nec['id_cargo_funcao']
        
        turno_info = map_turnos_padrao.get(id_tp)
        if not turno_info:
            print(f"AVISO: Turno Padrão ID {id_tp} da necessidade em {data_str} não encontrado. Pulando.")
            continue

        hora_inicio_str = turno_info['hora_inicio']
        hora_fim_str = turno_info['hora_fim']
        duracao_horas = turno_info['duracao_horas']

        try:
            inicio_abs_min, fim_abs_min, duracao_min = calcular_intervalo_turno_absoluto(
                data_str, hora_inicio_str, hora_fim_str, duracao_horas, data_base_periodo_str
            )
        except Exception as e:
            print(f"AVISO: Erro ao calcular intervalo para turno {id_tp} em {data_str}: {e}. Pulando.")
            continue
        
        for u_data in usuarios:
            id_u = u_data['id_usuario']
            cargos_habilitados_usuario = u_data.get('cargos_habilitados')
            if cargos_habilitados_usuario is None: cargos_habilitados_usuario = [] 
            
            if id_cf in cargos_habilitados_usuario:
                var_key = (id_u, data_str, id_tp, id_cf) 
                presenca = model.NewBoolVar(f'x_u{id_u}_d{data_str}_t{id_tp}_c{id_cf}')
                x[var_key] = presenca
                variaveis_criadas_count += 1
                
                intervalo = model.NewOptionalIntervalVar(
                    start=inicio_abs_min, size=duracao_min, end=fim_abs_min,
                    is_present=presenca, name=f'interval_u{id_u}_d{data_str}_t{id_tp}_c{id_cf}'
                )
                intervalos_por_usuario[id_u].append(intervalo)
                map_intervalo_a_detalhes[intervalo.Index()] = var_key # Mapeia o índice do intervalo para a chave da variável x
    
    print(f"Número total de variáveis de decisão (booleanas) criadas: {variaveis_criadas_count}")
    if variaveis_criadas_count == 0 and necessidades :
         return {"status_solucao": "ERRO_MODELAGEM", "mensagem_info": "Nenhuma variável de decisão criada."}

    print("\n--- Adicionando Restrições ---")
    # 1. Atender à quantidade necessária
    for nec_idx, nec in enumerate(necessidades):
        data_str = nec['data_ocorrencia']
        id_tp = nec['id_turno_padrao']
        id_cf = nec['id_cargo_funcao']
        qtd_necessaria = nec['quantidade_necessaria']
        vars_para_esta_necessidade = [x[u_data['id_usuario'], data_str, id_tp, id_cf] 
                                      for u_data in usuarios if (u_data['id_usuario'], data_str, id_tp, id_cf) in x]
        if qtd_necessaria > 0:
            if vars_para_esta_necessidade: model.Add(sum(vars_para_esta_necessidade) == qtd_necessaria)
            else: model.Add(model.NewConstant(0) == qtd_necessaria) 

    # 2. Restrição NoOverlap para cada usuário
    for id_u in intervalos_por_usuario:
        if len(intervalos_por_usuario[id_u]) > 1:
            model.AddNoOverlap(intervalos_por_usuario[id_u])

    # 3. NOVA RESTRIÇÃO: Descanso Mínimo Entre Turnos para cada usuário
    for id_u in intervalos_por_usuario:
        lista_de_intervalos_do_usuario = intervalos_por_usuario[id_u]
        if len(lista_de_intervalos_do_usuario) >= 2:
            for i in range(len(lista_de_intervalos_do_usuario)):
                for j in range(i + 1, len(lista_de_intervalos_do_usuario)):
                    intervalo1 = lista_de_intervalos_do_usuario[i]
                    intervalo2 = lista_de_intervalos_do_usuario[j]
                    
                    # CORREÇÃO: Usar a variável booleana 'presenca' diretamente de x,
                    # usando o map_intervalo_a_detalhes para encontrar a chave correta
                    key1 = map_intervalo_a_detalhes[intervalo1.Index()]
                    key2 = map_intervalo_a_detalhes[intervalo2.Index()]
                    presenca1 = x[key1]
                    presenca2 = x[key2]

                    # rest1: Fim(T1) + Descanso <= Inicio(T2)  OU  T1 não ocorre OU T2 não ocorre OU T2 termina antes de T1 começar
                    model.AddBoolOr([presenca1.Not(), presenca2.Not(), 
                                     intervalo1.EndExpr() >= intervalo2.StartExpr(), 
                                     intervalo2.StartExpr() >= intervalo1.EndExpr() + min_descanso_minutos])

                    # rest2: Fim(T2) + Descanso <= Inicio(T1)  OU  T1 não ocorre OU T2 não ocorre OU T1 termina antes de T2 começar
                    model.AddBoolOr([presenca1.Not(), presenca2.Not(), 
                                     intervalo2.EndExpr() >= intervalo1.StartExpr(), 
                                     intervalo1.StartExpr() >= intervalo2.EndExpr() + min_descanso_minutos])
            print(f"  Restrição Descanso Mínimo adicionada para pares de turnos do Usuário {id_u}")


    print("\n--- Resolvendo o Modelo ---")
    solver = cp_model.CpSolver()
    solver.parameters.log_search_progress = True
    status = solver.Solve(model)

    solucao_json = {}
    if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
        solucao_json["status_solucao"] = "SOLUCAO_ENCONTRADA"
        solucao_json["mensagem_info"] = f"Solução viável/ótima encontrada (status: {solver.StatusName(status)})."
        escalas_geradas = []
        for var_key in x: 
            if solver.Value(x[var_key]) == 1:
                escalas_geradas.append({
                    "id_usuario": var_key[0], "data_escala": var_key[1],
                    "id_turno_padrao": var_key[2], "id_cargo_funcao_alocado": var_key[3],
                    "observacoes_solver": "Alocado pelo solver PoC com NoOverlap e Descanso"
                })
        solucao_json["escalas_geradas"] = escalas_geradas
    elif status == cp_model.INFEASIBLE:
        solucao_json["status_solucao"] = "INVIAVEL"
        solucao_json["mensagem_info"] = "Não foi encontrada uma solução viável."
        solucao_json["escalas_geradas"] = []
    else:
        solucao_json["status_solucao"] = "ERRO_SOLVER"
        solucao_json["mensagem_info"] = f"Solver terminou com status: {solver.StatusName(status)}"
        solucao_json["escalas_geradas"] = []
    return solucao_json

if __name__ == '__main__':
    arquivo_entrada = 'entrada_solver_v1.json' 
    dados = carregar_dados_entrada(arquivo_entrada)
    if dados:
        print("\nIniciando o solver...")
        resultado_otimizacao = resolver_escala_poc(dados)
        print("\n--- Resultado da Otimização (JSON de Saída) ---")
        print(json.dumps(resultado_otimizacao, indent=4, ensure_ascii=False))