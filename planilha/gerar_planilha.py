"""Gera planilha/CasaOrganizada.xlsx: o Casa Organizada em planilha (Excel e Google Sheets).

Mesmo modelo do app (database/mysql.sql) e mesmas regras (assets/js/dominio.js):
receitas, despesas, cartões, parcelamentos, objetivos + aportes, metas de gastos + histórico
de limites, agenda (notas e tarefas), família e um painel com a visão geral do mês.

Compatibilidade: só funções que existem no Excel 2016+ e no Google Sheets (SUMIFS, COUNTIFS,
SUMPRODUCT, INDEX, EOMONTH, WEEKDAY...). Nada de XLOOKUP/FILTER/LET/MAXIFS, tabelas dinâmicas,
macros ou formatação condicional que aponte para outra aba (o Google Sheets não aceita).

Uso:
    python planilha/gerar_planilha.py              # com a família de exemplo (fictícia)
    python planilha/gerar_planilha.py --em-branco  # só a estrutura, sem lançamentos
"""
import argparse
import datetime as dt
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.indexed_list import IndexedList
from openpyxl.worksheet.datavalidation import DataValidation

# ------------------------------------------------------------------ visual (tokens do app)
FONTE = 'Arial'
VERDE, VERDE_ESC, MENTA = '167D59', '0D5F43', 'DCF3E6'
TINTA, CINZA, LAVADO, LINHA, NAV = '0F172A', '64748B', 'F1F5F9', 'E2E8F0', '14213D'
VERM_BG, VERM_TX, OURO_BG, OURO_TX, AMARELO = 'FEE2E2', 'B91C1C', 'FBF0DA', '8A6D1F', 'FFF2B3'

MOEDA = '"R$" #,##0.00;[Red]-"R$" #,##0.00;"-"'
DATA = 'dd/mm/yyyy'
PCT = '0%'
PCT1 = '0.0%'
MES_ANO = 'mmmm/yyyy'


def fonte(negrito=False, cor=TINTA, tam=10, italico=False):
    return Font(name=FONTE, bold=negrito, color=cor, size=tam, italic=italico)


def fundo(cor):
    return PatternFill('solid', start_color=cor, end_color=cor)


FINO = Side(style='thin', color=LINHA)
BORDA = Border(left=FINO, right=FINO, top=FINO, bottom=FINO)

# ------------------------------------------------------------------ nomes e intervalos
ABAS = ['Início', 'Painel', 'Calendário', 'Receitas', 'Despesas', 'Cartões', 'Parcelamentos',
        'Objetivos', 'Aportes', 'Metas', 'Limites', 'Agenda', 'Família', 'Listas']


def ref(aba, intervalo):
    return f"'{aba}'!{intervalo}"


REF = ref('Painel', '$C$4')        # data de referência
MES_INI = '$C$5'                     # 1º dia do mês (no Painel)
MES_FIM = '$C$6'                     # último dia do mês (no Painel)

# Linhas reservadas (com fórmulas, formatos e listas) em cada aba
N_LANC = 2000      # Receitas, Despesas, Aportes
N_AGENDA = 1000
N_LIMITES = 500
N_PARC = 200
N_OBJ = 50
N_METAS = 50
N_CARTOES = 30
N_PESSOAS = 12     # Família: o Painel mostra até 12 pessoas
N_CATEG = 12       # Listas: até 12 categorias de despesa/receita

R = {  # colunas inteiras usadas nas somas (rápidas no Excel e no Sheets)
    'rec_data': ref('Receitas', '$A:$A'), 'rec_cat': ref('Receitas', '$C:$C'),
    'rec_valor': ref('Receitas', '$D:$D'), 'rec_status': ref('Receitas', '$F:$F'),
    'desp_data': ref('Despesas', '$A:$A'), 'desp_cat': ref('Despesas', '$C:$C'),
    'desp_valor': ref('Despesas', '$D:$D'), 'desp_pag': ref('Despesas', '$E:$E'),
    'desp_quem': ref('Despesas', '$F:$F'), 'desp_status': ref('Despesas', '$H:$H'),
}

LISTAS = {  # coluna da aba Listas: (título, itens, editável, linhas reservadas)
    'A': ('Categorias de despesa', ['Moradia', 'Alimentação', 'Transporte', 'Lazer', 'Outros'], True, N_CATEG),
    'B': ('Categorias de receita', ['Salário', 'Outros'], True, N_CATEG),
    'C': ('Formas de pagamento', ['PIX', 'Dinheiro', 'Cartão de Débito', 'Cartão de Crédito', 'Boleto'], True, 10),
    'D': ('Tipo', ['Variável', 'Fixa'], False, 2),
    'E': ('Status da receita', ['Recebido', 'Previsto'], False, 2),
    'F': ('Status da despesa', ['Pago', 'Previsto'], False, 2),
    'G': ('Categorias de objetivo', ['Casa', 'Carro', 'Viagem', 'Passeio', 'Reserva', 'Investimento', 'Outro'], True, 10),
    'H': ('Período da meta', ['Semanal', 'Mensal', 'Anual'], False, 3),
    'I': ('Categoria da meta', ['Todas'], False, N_CATEG + 1),   # "Todas" + espelho da coluna A
    'J': ('Tipo na agenda', ['Tarefa', 'Nota'], False, 2),
    'K': ('Sim/Não', ['Sim', 'Não'], False, 2),
    'L': ('Tipo de aporte', ['Dinheiro', 'Investimento'], False, 2),
}


def lista(col):
    return ref('Listas', f'${col}$2:${col}${1 + LISTAS[col][3]}')


LISTA_FAMILIA = ref('Família', f'$A$2:$A${1 + N_PESSOAS}')
LISTA_CARTOES = ref('Cartões', f'$A$2:$A${1 + N_CARTOES}')
LISTA_OBJETIVOS = ref('Objetivos', f'$A$2:$A${1 + N_OBJ}')
LISTA_METAS = ref('Metas', f'$A$2:$A${1 + N_METAS}')

# ------------------------------------------------------------------ dados de exemplo (fictícios)
D = dt.date
EXEMPLO = {
    'Família': [('Ana', 'Mãe'), ('Carlos', 'Pai'), ('Júlia', 'Filha')],
    'Receitas': [
        (D(2026, 11, 5), 'Salário Ana', 'Salário', 4200, 'Fixa', 'Recebido', None),
        (D(2026, 11, 5), 'Salário Carlos', 'Salário', 3800, 'Fixa', 'Recebido', None),
        (D(2026, 12, 5), 'Salário Ana', 'Salário', 4200, 'Fixa', 'Recebido', None),
        (D(2026, 12, 5), 'Salário Carlos', 'Salário', 3800, 'Fixa', 'Recebido', None),
        (D(2026, 12, 22), 'Freelance de design', 'Outros', 900, 'Variável', 'Previsto', None),
    ],
    'Despesas': [
        (D(2026, 11, 8), 'Aluguel', 'Moradia', 1800, 'Boleto', 'Ana', 'Fixa', 'Pago', None),
        (D(2026, 11, 9), 'Mercado do mês', 'Alimentação', 1080.30, 'Cartão de Crédito', 'Ana', 'Variável', 'Pago', None),
        (D(2026, 11, 15), 'Conta de luz', 'Moradia', 198.40, 'PIX', 'Carlos', 'Fixa', 'Pago', None),
        (D(2026, 11, 18), 'Internet', 'Moradia', 119.90, 'Boleto', 'Carlos', 'Fixa', 'Pago', None),
        (D(2026, 11, 20), 'Combustível', 'Transporte', 290, 'Cartão de Débito', 'Carlos', 'Variável', 'Pago', None),
        (D(2026, 11, 28), 'Restaurante', 'Lazer', 210, 'Cartão de Crédito', 'Júlia', 'Variável', 'Pago', None),
        (D(2026, 12, 6), 'Combustível', 'Transporte', 320, 'Cartão de Débito', 'Carlos', 'Variável', 'Pago', None),
        (D(2026, 12, 8), 'Aluguel', 'Moradia', 1800, 'Boleto', 'Ana', 'Fixa', 'Pago', None),
        (D(2026, 12, 9), 'Mercado do mês', 'Alimentação', 1150.40, 'Cartão de Crédito', 'Ana', 'Variável', 'Pago', None),
        (D(2026, 12, 10), 'Farmácia', 'Outros', 85.60, 'PIX', None, 'Variável', 'Pago', 'Sem "gasto por": conta como não informado'),
        (D(2026, 12, 11), 'Cinema em família', 'Lazer', 140, 'Cartão de Crédito', 'Júlia', 'Variável', 'Pago', None),
        (D(2026, 12, 15), 'Conta de luz', 'Moradia', 210.75, 'PIX', 'Carlos', 'Fixa', 'Previsto', None),
        (D(2026, 12, 18), 'Internet', 'Moradia', 119.90, 'Boleto', 'Carlos', 'Fixa', 'Previsto', None),
    ],
    'Cartões': [('Cartão da casa', 'Banco Exemplo', 5000, 10, 'Ana'),
                ('Cartão reserva', 'Banco Modelo', 2500, 20, 'Carlos')],
    'Parcelamentos': [(D(2026, 8, 1), 'Geladeira', 3600, 12, 4, 'Cartão da casa'),
                      (D(2026, 3, 1), 'Notebook escolar', 2800, 10, 7, 'Cartão reserva')],
    'Objetivos': [('Comprar casa', 'Casa', 80000, 12500, D(2030, 12, 31), None),
                  ('Comprar carro', 'Carro', 35000, 9800, D(2028, 6, 30), None),
                  ('Viagens', 'Viagem', 8000, 3150, D(2027, 1, 15), None),
                  ('Passeios', 'Passeio', 1500, 980, None, None),
                  ('Reserva de emergência', 'Reserva', 20000, 6400, None, None),
                  ('Reserva de patrimônio (CDBs)', 'Investimento', None, 4200, None, None)],
    'Aportes': [(D(2026, 11, 10), 'Comprar casa', 'Dinheiro', 500, 'Sobra do mês', None, None, None, 'Ana'),
                (D(2026, 12, 5), 'Reserva de emergência', 'Dinheiro', 300, None, None, None, None, 'Carlos'),
                (D(2026, 12, 7), 'Reserva de patrimônio (CDBs)', 'Investimento', 1000, 'CDB 110% do CDI', None, None, None, 'Carlos')],
    'Metas': [('Gastos do mês', 'Mensal', 'Todas', 'Sim', 'Todas as despesas da casa.'),
              ('Mercado', 'Mensal', 'Alimentação', 'Sim', 'Inclui feira e padaria.'),
              ('Lazer da semana', 'Semanal', 'Lazer', 'Sim', 'Passeios, cinema e restaurantes.'),
              ('Transporte no ano', 'Anual', 'Transporte', 'Sim', None)],
    'Limites': [('Gastos do mês', 3500, D(2025, 1, 1), 'Meta criada', 'Ana'),
                ('Gastos do mês', 4000, D(2026, 12, 1), 'Aluguel aumentou', 'Carlos'),
                ('Mercado', 1200, D(2025, 1, 1), 'Meta criada', 'Ana'),
                ('Lazer da semana', 300, D(2025, 1, 1), 'Meta criada', 'Ana'),
                ('Transporte no ano', 5000, D(2026, 1, 1), 'Meta criada', 'Carlos')],
    'Agenda': [(D(2026, 12, 5), 'Pagar IPTU', None, 'Tarefa', 'Não'),
               (D(2026, 12, 10), 'Renovar seguro do carro', None, 'Tarefa', 'Sim'),
               (D(2026, 12, 14), 'Reunião da escola', 'Levar boletim da Júlia', 'Tarefa', 'Não'),
               (D(2026, 12, 28), 'Revisar orçamento', None, 'Nota', 'Não')],
}


# ------------------------------------------------------------------ fórmulas reutilizadas
def soma_despesas(ini, fim, status='"<>Previsto"', cat=None):
    """SUMIFS das despesas entre ini e fim; cat = célula com a categoria ("Todas"/vazio = todas)."""
    base = (f'{R["desp_valor"]},{R["desp_data"]},">="&{ini},{R["desp_data"]},"<="&{fim},'
            f'{R["desp_status"]},{status}')
    if cat is None:
        return f'SUMIFS({base})'
    return f'IF(OR({cat}="",{cat}="Todas"),SUMIFS({base}),SUMIFS({base},{R["desp_cat"]},{cat}))'


LIM_A = ref('Limites', f'$A$2:$A${1 + N_LIMITES}')
LIM_C = ref('Limites', f'$C$2:$C${1 + N_LIMITES}')


def limite_vigente(meta, fim):
    """Limite que valia no fim do período: a versão mais recente (vigente desde <= fim) da meta.
    Chave = data*10000 + linha, para achar a linha da versão sem fórmula matricial."""
    chave = f'SUMPRODUCT(MAX(({LIM_A}={meta})*({LIM_C}<={fim})*({LIM_C}*10000+ROW({LIM_C}))))'
    return f'IF({chave}=0,"",INDEX({ref("Limites", "$B:$B")},MOD({chave},10000)))'


def inicio_periodo(r, k):
    """Início do período k vezes para trás (k=0: período atual) da meta da linha r."""
    if k == 0:
        return (f'IF($B{r}="Semanal",{REF}-WEEKDAY({REF})+1,IF($B{r}="Anual",DATE(YEAR({REF}),1,1),'
                f'DATE(YEAR({REF}),MONTH({REF}),1)))')
    return (f'IF($B{r}="Semanal",$F{r}-{7 * k},IF($B{r}="Anual",DATE(YEAR({REF})-{k},1,1),'
            f'DATE(YEAR({REF}),MONTH({REF})-{k},1)))')


def fim_periodo(r, k):
    if k == 0:
        return f'IF($B{r}="Semanal",$F{r}+6,IF($B{r}="Anual",DATE(YEAR({REF}),12,31),EOMONTH({REF},0)))'
    return (f'IF($B{r}="Semanal",$F{r}-{7 * k - 6},IF($B{r}="Anual",DATE(YEAR({REF})-{k},12,31),'
            f'EOMONTH({REF},-{k})))')


# ------------------------------------------------------------------ montagem
def cabecalho(ws, colunas):
    """colunas: lista de dicts {t, w, calc?, nota?}. Verde = preencher; cinza = calculado."""
    for i, c in enumerate(colunas, start=1):
        cel = ws.cell(row=1, column=i, value=c['t'])
        cel.font = fonte(True, 'FFFFFF')
        cel.fill = fundo(CINZA if c.get('calc') else VERDE)
        cel.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cel.border = BORDA
        if c.get('nota'):
            cel.comment = Comment(c['nota'], 'Casa Organizada', width=260, height=110)
        ws.column_dimensions[get_column_letter(i)].width = c['w']
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = 'A2'


def aba_de_dados(ws, colunas, n, exemplos):
    """Escreve cabeçalho, exemplos, fórmulas e formatos das linhas 2..n+1 e as listas suspensas."""
    cabecalho(ws, colunas)
    ultima = n + 1
    for r, linha in enumerate(exemplos, start=2):
        for i, valor in enumerate(linha, start=1):
            if valor is not None:
                ws.cell(row=r, column=i, value=valor)
    for i, c in enumerate(colunas, start=1):
        letra = get_column_letter(i)
        for r in range(2, ultima + 1):
            cel = ws.cell(row=r, column=i)
            if c.get('calc'):
                cel.value = '=' + c['calc'](r)
                cel.fill = fundo(LAVADO)
                cel.font = fonte(cor='334155')
            else:
                cel.font = fonte()
            if c.get('fmt'):
                cel.number_format = c['fmt']
            if c.get('alinhar'):
                cel.alignment = Alignment(horizontal=c['alinhar'])
        if c.get('lista'):
            fonte_lista, estrita = c['lista']
            dv = DataValidation(type='list', formula1=fonte_lista, allow_blank=True,
                                showErrorMessage=estrita, errorStyle='stop' if estrita else 'information',
                                errorTitle='Valor fora da lista',
                                error='Escolha um item da lista. Para criar um novo, cadastre na aba de origem (Listas, Família, Cartões, Objetivos ou Metas).')
            dv.add(f'{letra}2:{letra}{ultima}')
            ws.add_data_validation(dv)
    ws.auto_filter.ref = f'A1:{get_column_letter(len(colunas))}{ultima}'


def regra(ws, intervalo, formula, cor_fundo=None, cor_texto=None, negrito=False):
    ws.conditional_formatting.add(intervalo, FormulaRule(
        formula=[formula], stopIfTrue=False,
        fill=fundo(cor_fundo) if cor_fundo else None,
        font=Font(color=cor_texto, bold=negrito) if cor_texto or negrito else None))


def regras_situacao(ws, intervalo, celula):
    """Cores do app: verde (ok), dourado (atenção), vermelho (estourou/atrasada)."""
    regra(ws, intervalo, f'OR({celula}="Estourou",{celula}="Atrasada")', VERM_BG, VERM_TX, True)
    regra(ws, intervalo, f'OR({celula}="Atenção",{celula}="Hoje")', OURO_BG, OURO_TX, True)
    regra(ws, intervalo, f'OR({celula}="OK",{celula}="Quitado",{celula}="Concluída")', MENTA, VERDE_ESC)


def regras_percentual(ws, intervalo, celula):
    regra(ws, intervalo, f'AND(ISNUMBER({celula}),{celula}>1)', VERM_BG, VERM_TX, True)
    regra(ws, intervalo, f'AND(ISNUMBER({celula}),{celula}>=0.8,{celula}<=1)', OURO_BG, OURO_TX)
    regra(ws, intervalo, f'AND(ISNUMBER({celula}),{celula}<0.8)', MENTA, VERDE_ESC)


def titulo(ws, celula, texto, tam=16, cor=NAV):
    ws[celula] = texto
    ws[celula].font = fonte(True, cor, tam)


def secao(ws, celula, texto):
    ws[celula] = texto
    ws[celula].font = fonte(True, VERDE_ESC, 12)


def tabela_cab(ws, linha, col_ini, titulos):
    for j, t in enumerate(titulos):
        cel = ws.cell(row=linha, column=col_ini + j, value=t)
        cel.font = fonte(True, 'FFFFFF')
        cel.fill = fundo(NAV)
        cel.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cel.border = BORDA


def celula(ws, endereco, valor, fmt=None, negrito=False, cor=TINTA, preencher=None):
    ws[endereco] = valor
    ws[endereco].font = fonte(negrito, cor)
    ws[endereco].border = BORDA
    ws[endereco].alignment = Alignment(vertical='center')
    if fmt:
        ws[endereco].number_format = fmt
    if preencher:
        ws[endereco].fill = fundo(preencher)


def grafico_sem_sobreposicao(ch):
    ch.roundedCorners = False
    if ch.legend is not None:
        ch.legend.overlay = False
    if ch.title is not None:
        ch.title.overlay = False
    ch.x_axis.delete = False
    ch.y_axis.delete = False


# ------------------------------------------------------------------ abas
def montar_inicio(ws):
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 3
    ws.column_dimensions['B'].width = 120
    titulo(ws, 'B2', 'Casa Organizada — planilha da família', 20)
    textos = [
        ('sub', 'Versão em planilha do app Casa Organizada: receitas, despesas, cartões, parcelamentos, objetivos, '
                'metas de gastos e agenda. Funciona no Excel (2016 ou mais novo, Windows, Mac e Online) e no '
                'Google Sheets, sem macros e sem complementos.'),
        ('sec', 'Como usar'),
        ('txt', '1. Comece pela aba Família (quem mora na casa) e pela aba Listas (categorias e formas de pagamento).'),
        ('txt', '2. Lance o dia a dia nas abas Receitas e Despesas: uma linha por lançamento.'),
        ('txt', '3. Cadastre cartões, compras parceladas, objetivos (e os aportes de cada um) e metas de gastos '
                '(o valor do limite fica na aba Limites).'),
        ('txt', '4. Acompanhe tudo no Painel e no Calendário. A data de referência (Painel, célula C4) escolhe o mês do '
                'painel e do calendário e o período das metas: deixe =HOJE() ou digite outra data para rever meses anteriores.'),
        ('sec', 'Legenda'),
        ('verde', 'Cabeçalho verde: coluna para você preencher. A setinha na célula abre a lista de opções.'),
        ('cinza', 'Cabeçalho cinza (células cinza-claro): cálculo automático. Não digite nessas colunas.'),
        ('amarelo', 'Célula amarela: campo de controle (data de referência do Painel).'),
        ('sec', 'Abas'),
        ('txt', 'Painel — resumo do mês, despesas por categoria e por pessoa, objetivos, agenda e o ano mês a mês.'),
        ('txt', 'Calendário — o mês da data de referência: receitas, despesas e itens da agenda de cada dia.'),
        ('txt', 'Receitas / Despesas — os lançamentos. Status Previsto não conta como recebido/pago (aparece à parte).'),
        ('txt', 'Cartões — limite, parcelas do mês e saldo devedor dos parcelamentos de cada cartão.'),
        ('txt', 'Parcelamentos — compras parceladas: valor da parcela, parcelas restantes e saldo devedor.'),
        ('txt', 'Objetivos / Aportes — metas da família (casa, carro, viagem, reserva, investimentos) e o dinheiro guardado em cada uma.'),
        ('txt', 'Metas / Limites — metas de gastos semanais, mensais e anuais; a aba Limites guarda o histórico do valor de cada meta.'),
        ('txt', 'Agenda — notas e tarefas com data (lembretes de contas, reuniões...).'),
        ('txt', 'Família / Listas — pessoas da casa e as opções das listas suspensas.'),
        ('sec', 'Regras (as mesmas do app)'),
        ('txt', '• Metas: semanal = domingo a sábado; mensal = mês inteiro; anual = ano inteiro. Situação: OK abaixo de 80% '
                'do limite, Atenção de 80% a 100%, Estourou acima de 100%. Só despesas pagas contam como gasto.'),
        ('txt', '• Mudar o limite de uma meta = nova linha na aba Limites com a data de início. Cada período é comparado '
                'com o limite que valia nele.'),
        ('txt', '• Objetivo: acumulado = saldo inicial + aportes + ativos vinculados. "Guardar por mês" divide o que '
                'falta pelos meses até o prazo (mínimo 1).'),
        ('txt', '• Parcelamento: parcela = valor total ÷ nº de parcelas. O saldo devedor entra no limite usado do cartão.'),
        ('sec', 'Dados de exemplo e limites'),
        ('txt', 'As abas vêm com uma família fictícia (Ana, Carlos e Júlia) só para mostrar o funcionamento. Para começar '
                'do zero, selecione as células de exemplo das colunas verdes e aperte Delete. Não exclua as colunas cinza.'),
        ('txt', f'Linhas prontas: Receitas, Despesas e Aportes {N_LANC}; Agenda {N_AGENDA}; Limites {N_LIMITES}; '
                f'Parcelamentos {N_PARC}; Objetivos {N_OBJ}; Metas {N_METAS}; Cartões {N_CARTOES}. O Painel mostra até '
                f'{N_CATEG} categorias e {N_PESSOAS} pessoas. Precisa de mais? Copie a última linha das colunas cinza para baixo.'),
        ('txt', 'No Google Drive: abra o arquivo .xlsx e use Arquivo > Salvar como Planilhas Google (ou use a versão já convertida).'),
    ]
    r = 4
    for tipo, texto in textos:
        if tipo == 'sec':
            r += 1                     # linha em branco antes de cada seção
        cel = ws.cell(row=r, column=2, value=texto)
        cel.alignment = Alignment(wrap_text=True, vertical='top')
        if tipo == 'sec':
            cel.font = fonte(True, VERDE_ESC, 12)
        elif tipo == 'sub':
            cel.font = fonte(cor=CINZA, tam=11)
        elif tipo == 'verde':
            cel.font = fonte(True, 'FFFFFF')
            cel.fill = fundo(VERDE)
        elif tipo == 'cinza':
            cel.font = fonte(True, 'FFFFFF')
            cel.fill = fundo(CINZA)
        elif tipo == 'amarelo':
            cel.font = fonte(True)
            cel.fill = fundo(AMARELO)
        else:
            cel.font = fonte()
        if len(texto) > 120:
            ws.row_dimensions[r].height = 27
        r += 1


def montar_listas(ws):
    for col, (tit, itens, editavel, n) in LISTAS.items():
        cel = ws[f'{col}1']
        cel.value = tit
        cel.font = fonte(True, 'FFFFFF')
        cel.fill = fundo(VERDE if editavel else CINZA)
        cel.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.column_dimensions[col].width = 22
        for i in range(n):
            c = ws[f'{col}{2 + i}']
            if col == 'I' and i > 0:
                c.value = f'=IF(A{1 + i}="","",A{1 + i})'
                c.fill = fundo(LAVADO)
            elif i < len(itens):
                c.value = itens[i]
            c.font = fonte()
            c.border = BORDA
    ws['A1'].comment = Comment('Pode renomear e acrescentar categorias (até 12). O Painel soma por elas.', 'Casa Organizada')
    ws['D1'].comment = Comment('Colunas cinza: não altere, as fórmulas usam estes nomes.', 'Casa Organizada')
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = 'A2'


def montar_familia(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Nome', 'w': 24},
        {'t': 'Parentesco', 'w': 18},
    ], N_PESSOAS, exemplos)


def montar_receitas(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Data', 'w': 12, 'fmt': DATA},
        {'t': 'Descrição', 'w': 30},
        {'t': 'Categoria', 'w': 16, 'lista': (lista('B'), True)},
        {'t': 'Valor (R$)', 'w': 14, 'fmt': MOEDA},
        {'t': 'Tipo', 'w': 11, 'lista': (lista('D'), True)},
        {'t': 'Status', 'w': 12, 'lista': (lista('E'), True),
         'nota': 'Recebido = já entrou. Previsto = ainda vai entrar (não conta no saldo do mês, aparece à parte).'},
        {'t': 'Observação', 'w': 36},
    ], N_LANC, exemplos)
    regra(ws, f'F2:F{N_LANC + 1}', '$F2="Previsto"', OURO_BG, OURO_TX)


def montar_despesas(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Data', 'w': 12, 'fmt': DATA},
        {'t': 'Descrição', 'w': 28},
        {'t': 'Categoria', 'w': 15, 'lista': (lista('A'), True)},
        {'t': 'Valor (R$)', 'w': 14, 'fmt': MOEDA},
        {'t': 'Forma de pagamento', 'w': 18, 'lista': (lista('C'), True)},
        {'t': 'Gasto por', 'w': 14, 'lista': (LISTA_FAMILIA, False),
         'nota': 'Quem gastou. Vazio aparece como "Não informado" no Painel.'},
        {'t': 'Tipo', 'w': 11, 'lista': (lista('D'), True)},
        {'t': 'Status', 'w': 11, 'lista': (lista('F'), True),
         'nota': 'Pago = gasto real (conta nas metas). Previsto = conta a pagar.'},
        {'t': 'Observação', 'w': 36},
    ], N_LANC, exemplos)
    regra(ws, f'H2:H{N_LANC + 1}', '$H2="Previsto"', OURO_BG, OURO_TX)


def montar_cartoes(ws, exemplos):
    P = lambda c: ref('Parcelamentos', f'${c}:${c}')
    aba_de_dados(ws, [
        {'t': 'Cartão', 'w': 22},
        {'t': 'Banco', 'w': 18},
        {'t': 'Limite (R$)', 'w': 14, 'fmt': MOEDA},
        {'t': 'Vencimento (dia)', 'w': 12, 'alinhar': 'center'},
        {'t': 'Responsável', 'w': 14, 'lista': (LISTA_FAMILIA, False)},
        {'t': 'Parcelas do mês', 'w': 15, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",SUMIFS({P("G")},{P("F")},$A{r},{P("H")},">0"))',
         'nota': 'Soma das parcelas em aberto dos parcelamentos deste cartão.'},
        {'t': 'Saldo devedor', 'w': 15, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",SUMIFS({P("I")},{P("F")},$A{r}))'},
        {'t': 'Limite disponível', 'w': 16, 'fmt': MOEDA, 'calc': lambda r: f'IF($A{r}="","",N(C{r})-G{r})'},
        {'t': '% do limite usado', 'w': 12, 'fmt': PCT, 'calc': lambda r:
            f'IF(OR($A{r}="",N(C{r})=0),"",G{r}/C{r})'},
    ], N_CARTOES, exemplos)
    regras_percentual(ws, f'I2:I{N_CARTOES + 1}', '$I2')


def montar_parcelamentos(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Data da compra', 'w': 13, 'fmt': DATA},
        {'t': 'Descrição', 'w': 26},
        {'t': 'Valor total (R$)', 'w': 15, 'fmt': MOEDA},
        {'t': 'Nº de parcelas', 'w': 10, 'alinhar': 'center'},
        {'t': 'Parcelas pagas', 'w': 10, 'alinhar': 'center'},
        {'t': 'Cartão', 'w': 20, 'lista': (LISTA_CARTOES, False)},
        {'t': 'Valor da parcela', 'w': 15, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($B{r}="","",IFERROR(C{r}/D{r},0))'},
        {'t': 'Restantes', 'w': 10, 'alinhar': 'center', 'calc': lambda r:
            f'IF($B{r}="","",MAX(0,N(D{r})-N(E{r})))'},
        {'t': 'Saldo devedor', 'w': 15, 'fmt': MOEDA, 'calc': lambda r: f'IF($B{r}="","",G{r}*H{r})'},
        {'t': 'Progresso', 'w': 11, 'fmt': PCT, 'calc': lambda r:
            f'IF($B{r}="","",IFERROR(MIN(1,N(E{r})/D{r}),0))'},
        {'t': 'Situação', 'w': 12, 'alinhar': 'center', 'calc': lambda r: f'IF($B{r}="","",IF(H{r}=0,"Quitado","Em aberto"))'},
    ], N_PARC, exemplos)
    regras_situacao(ws, f'K2:K{N_PARC + 1}', '$K2')


def montar_objetivos(ws, exemplos):
    AP = lambda c: ref('Aportes', f'${c}:${c}')
    aba_de_dados(ws, [
        {'t': 'Objetivo', 'w': 28},
        {'t': 'Categoria', 'w': 14, 'lista': (lista('G'), True),
         'nota': 'Reserva = reserva de emergência. Investimento = caixinhas, CDBs, ações (card Investimentos do Painel).'},
        {'t': 'Valor da meta (R$)', 'w': 15, 'fmt': MOEDA, 'nota': 'Pode ficar vazio (ex.: reserva de patrimônio sem meta).'},
        {'t': 'Saldo inicial (R$)', 'w': 15, 'fmt': MOEDA, 'nota': 'Quanto já estava guardado ao cadastrar. Depois, lance na aba Aportes.'},
        {'t': 'Prazo', 'w': 12, 'fmt': DATA},
        {'t': 'Ativos vinculados (R$)', 'w': 15, 'fmt': MOEDA,
         'nota': 'Opcional: valor de mercado atual dos investimentos ligados a este objetivo (no app vem do Projeto invest).'},
        {'t': 'Aportes', 'w': 14, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",SUMIFS({AP("D")},{AP("B")},$A{r}))'},
        {'t': 'Acumulado', 'w': 15, 'fmt': MOEDA, 'calc': lambda r: f'IF($A{r}="","",N(D{r})+N(F{r})+G{r})'},
        {'t': 'Progresso', 'w': 11, 'fmt': PCT, 'calc': lambda r:
            f'IF(OR($A{r}="",N(C{r})=0),"",MIN(1,H{r}/C{r}))'},
        {'t': 'Falta', 'w': 14, 'fmt': MOEDA, 'calc': lambda r:
            f'IF(OR($A{r}="",N(C{r})=0),"",MAX(0,C{r}-H{r}))'},
        {'t': 'Meses até o prazo', 'w': 11, 'alinhar': 'center', 'calc': lambda r:
            f'IF(OR($A{r}="",N(C{r})=0,E{r}="",H{r}>=N(C{r})),"",'
            f'MAX(1,(YEAR(E{r})-YEAR(TODAY()))*12+MONTH(E{r})-MONTH(TODAY())))'},
        {'t': 'Guardar por mês', 'w': 15, 'fmt': MOEDA, 'calc': lambda r: f'IF(K{r}="","",J{r}/K{r})'},
    ], N_OBJ, exemplos)
    regra(ws, f'I2:I{N_OBJ + 1}', 'AND(ISNUMBER($I2),$I2>=1)', MENTA, VERDE_ESC, True)


def montar_aportes(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Data', 'w': 12, 'fmt': DATA},
        {'t': 'Objetivo', 'w': 28, 'lista': (LISTA_OBJETIVOS, True)},
        {'t': 'Tipo', 'w': 13, 'lista': (lista('L'), True)},
        {'t': 'Valor (R$)', 'w': 14, 'fmt': MOEDA},
        {'t': 'Descrição', 'w': 28},
        {'t': 'Ticker', 'w': 10, 'nota': 'Opcional, para investimentos (ex.: PETR4, IVVB11).'},
        {'t': 'Quantidade', 'w': 11, 'fmt': '#,##0.####'},
        {'t': 'Preço (R$)', 'w': 12, 'fmt': MOEDA},
        {'t': 'Quem', 'w': 14, 'lista': (LISTA_FAMILIA, False)},
    ], N_LANC, exemplos)


def montar_metas(ws, exemplos):
    colunas = [
        {'t': 'Meta', 'w': 22},
        {'t': 'Período', 'w': 11, 'lista': (lista('H'), True),
         'nota': 'Semanal = domingo a sábado. Mensal = mês inteiro. Anual = ano inteiro.'},
        {'t': 'Categoria', 'w': 14, 'lista': (lista('I'), True), 'nota': 'Todas = todas as despesas.'},
        {'t': 'Ativa', 'w': 8, 'lista': (lista('K'), True), 'alinhar': 'center'},
        {'t': 'Nota', 'w': 26},
        {'t': 'Início do período', 'w': 12, 'fmt': DATA, 'calc': lambda r:
            f'IF($A{r}="","",{inicio_periodo(r, 0)})'},
        {'t': 'Fim do período', 'w': 12, 'fmt': DATA, 'calc': lambda r: f'IF($A{r}="","",{fim_periodo(r, 0)})'},
        {'t': 'Limite vigente', 'w': 14, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",{limite_vigente(f"$A{r}", f"$G{r}")})',
         'nota': 'Vem da aba Limites: a versão mais recente com "vigente desde" até o fim do período.'},
        {'t': 'Gasto (pago)', 'w': 14, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",{soma_despesas(f"$F{r}", f"$G{r}", cat=f"$C{r}")})'},
        {'t': 'Previsto', 'w': 13, 'fmt': MOEDA, 'calc': lambda r:
            f'IF($A{r}="","",{soma_despesas(f"$F{r}", f"$G{r}", status=chr(34) + "Previsto" + chr(34), cat=f"$C{r}")})'},
        {'t': '% usado', 'w': 9, 'fmt': PCT, 'calc': lambda r: f'IF(OR($A{r}="",N(H{r})=0),"",I{r}/H{r})'},
        {'t': 'Restante', 'w': 13, 'fmt': MOEDA, 'calc': lambda r: f'IF(OR($A{r}="",H{r}=""),"",H{r}-I{r})'},
        {'t': 'Situação', 'w': 11, 'alinhar': 'center', 'calc': lambda r:
            f'IF(K{r}="","",IF(K{r}>1,"Estourou",IF(K{r}>=0.8,"Atenção","OK")))'},
        {'t': 'Projeção até o fim', 'w': 14, 'fmt': MOEDA, 'calc': lambda r:
            f'IF(OR($A{r}="",H{r}=""),"",I{r}/MAX(1,MIN({REF},G{r})-F{r}+1)*(G{r}-F{r}+1))',
         'nota': 'Se continuar gastando no mesmo ritmo até o fim do período.'},
        {'t': 'Pode gastar por dia', 'w': 13, 'fmt': MOEDA, 'calc': lambda r:
            f'IF(OR($A{r}="",H{r}=""),"",MAX(0,H{r}-I{r})/MAX(1,G{r}-{REF}+1))',
         'nota': 'O que ainda cabe no limite dividido pelos dias que faltam (incluindo hoje).'},
        {'t': None, 'w': 2},
    ]
    for k in range(1, 6):
        def hist(r, k=k):
            ini, fim = inicio_periodo(r, k), fim_periodo(r, k)
            return (f'IF(OR($A{r}="",$F{r}=""),"",IFERROR('
                    f'{soma_despesas(ini, fim, cat=f"$C{r}")}/{limite_vigente(f"$A{r}", fim)},""))')
        colunas.append({'t': f'% há {k} período{"s" if k > 1 else ""}', 'w': 11, 'fmt': PCT, 'calc': hist, 'alinhar': 'center'})
    aba_de_dados(ws, colunas, N_METAS, exemplos)
    ws['P1'].fill = PatternFill(fill_type=None)
    ws['Q1'].comment = Comment('Histórico: % do limite usado nas semanas, meses ou anos anteriores '
                               '(cada um com o limite que valia na época).', 'Casa Organizada', width=260, height=90)
    ultima = N_METAS + 1
    regra(ws, f'A2:O{ultima}', '$D2="Não"', None, '94A3B8')
    regras_situacao(ws, f'M2:M{ultima}', '$M2')
    regras_percentual(ws, f'K2:K{ultima}', 'K2')
    regras_percentual(ws, f'Q2:U{ultima}', 'Q2')


def montar_limites(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Meta', 'w': 24, 'lista': (LISTA_METAS, True)},
        {'t': 'Valor limite (R$)', 'w': 15, 'fmt': MOEDA},
        {'t': 'Vigente desde', 'w': 13, 'fmt': DATA,
         'nota': 'A partir de quando este limite vale. Para mudar o limite, acrescente uma linha nova (o histórico fica).'},
        {'t': 'Nota', 'w': 30},
        {'t': 'Alterado por', 'w': 14, 'lista': (LISTA_FAMILIA, False)},
    ], N_LIMITES, exemplos)


def montar_agenda(ws, exemplos):
    aba_de_dados(ws, [
        {'t': 'Data', 'w': 12, 'fmt': DATA},
        {'t': 'Título', 'w': 30},
        {'t': 'Descrição', 'w': 36},
        {'t': 'Tipo', 'w': 10, 'lista': (lista('J'), True)},
        {'t': 'Concluída', 'w': 10, 'lista': (lista('K'), True), 'alinhar': 'center'},
        {'t': 'Situação', 'w': 12, 'alinhar': 'center', 'calc': lambda r:
            f'IF($B{r}="","",IF(E{r}="Sim","Concluída",IF(A{r}="","Pendente",'
            f'IF(A{r}<TODAY(),"Atrasada",IF(A{r}=TODAY(),"Hoje","Pendente")))))'},
    ], N_AGENDA, exemplos)
    regras_situacao(ws, f'F2:F{N_AGENDA + 1}', '$F2')


def montar_painel(ws):
    ws.sheet_view.showGridLines = False
    for col, w in {'A': 2, 'B': 32, 'C': 17, 'D': 15, 'E': 15, 'F': 15, 'G': 15, 'H': 3,
                   'I': 22, 'J': 15, 'K': 15, 'L': 11}.items():
        ws.column_dimensions[col].width = w
    titulo(ws, 'B1', 'Casa Organizada — visão geral', 18)
    ws['B2'] = 'Finanças da família no mês da data de referência'
    ws['B2'].font = fonte(cor=CINZA, tam=10, italico=True)

    celula(ws, 'B4', 'Data de referência', negrito=True)
    celula(ws, 'C4', '=TODAY()', DATA, True, preencher=AMARELO)
    ws['C4'].comment = Comment('Deixe =HOJE() para acompanhar o dia atual ou digite uma data (dd/mm/aaaa) '
                               'para ver outro mês. Muda o Painel, o Calendário e o período das metas.',
                               'Casa Organizada', width=260, height=100)
    ws['D4'] = '← =HOJE() ou digite uma data'
    ws['D4'].font = fonte(cor=CINZA, italico=True)
    celula(ws, 'B5', 'Mês')
    celula(ws, 'C5', '=DATE(YEAR(C4),MONTH(C4),1)', MES_ANO, True)
    celula(ws, 'B6', 'Último dia do mês')
    celula(ws, 'C6', '=EOMONTH(C4,0)', DATA)

    no_mes = lambda data: f'{data},">="&{MES_INI},{data},"<="&{MES_FIM}'
    rec = lambda status: f'SUMIFS({R["rec_valor"]},{no_mes(R["rec_data"])},{R["rec_status"]},{status})'
    resumo = [
        ('Receitas recebidas', '=' + rec('"<>Previsto"'), MOEDA),
        ('Receitas previstas', '=' + rec('"Previsto"'), MOEDA),
        ('Despesas pagas', '=' + soma_despesas(MES_INI, MES_FIM), MOEDA),
        ('Despesas previstas', '=' + soma_despesas(MES_INI, MES_FIM, '"Previsto"'), MOEDA),
        ('Saldo do mês (recebido − pago)', '=C9-C11', MOEDA),
        ('Saldo projetado (com previstos)', '=C9+C10-C11-C12', MOEDA),
        ('Gasto no cartão de crédito', f'=SUMIFS({R["desp_valor"]},{no_mes(R["desp_data"])},{R["desp_pag"]},"Cartão de Crédito")', MOEDA),
        ('Parcelas em aberto (por mês)', f'=SUMIFS({ref("Parcelamentos", "$G:$G")},{ref("Parcelamentos", "$H:$H")},">0")', MOEDA),
        ('Saldo devedor de parcelamentos', f'=SUM({ref("Parcelamentos", f"$I$2:$I${N_PARC + 1}")})', MOEDA),
    ]
    secao(ws, 'B8', 'Resumo do mês')
    for i, (rot, f, fmt) in enumerate(resumo):
        celula(ws, f'B{9 + i}', rot)
        celula(ws, f'C{9 + i}', f, fmt, negrito=i in (4, 5))
    for c in ('B13', 'C13'):
        ws[c].fill = fundo(MENTA)

    OBJ = lambda c: ref('Objetivos', f'${c}$2:${c}${N_OBJ + 1}')
    secao(ws, 'B19', 'Objetivos e investimentos')
    objetivos = [
        ('Guardado nos objetivos', f'=SUM({OBJ("H")})', MOEDA),
        ('Soma das metas', f'=SUM({OBJ("C")})', MOEDA),
        ('Progresso médio', f'=IFERROR(AVERAGE({OBJ("I")}),0)', PCT),
        ('Reserva de emergência', f'=SUMIFS({OBJ("H")},{OBJ("B")},"Reserva")', MOEDA),
        ('Investimentos', f'=SUMIFS({OBJ("H")},{OBJ("B")},"Investimento")', MOEDA),
    ]
    for i, (rot, f, fmt) in enumerate(objetivos):
        celula(ws, f'B{20 + i}', rot)
        celula(ws, f'C{20 + i}', f, fmt)

    AG = ref('Agenda', '$F:$F')
    MT = lambda c: ref('Metas', f'${c}:${c}')
    secao(ws, 'B26', 'Agenda e metas')
    agenda = [
        ('Tarefas pendentes', f'=COUNTIFS({AG},"Pendente")+COUNTIFS({AG},"Hoje")'),
        ('Tarefas atrasadas', f'=COUNTIFS({AG},"Atrasada")'),
        ('Metas de gastos estouradas', f'=COUNTIFS({MT("M")},"Estourou",{MT("D")},"Sim")'),
        ('Metas de gastos em atenção', f'=COUNTIFS({MT("M")},"Atenção",{MT("D")},"Sim")'),
    ]
    for i, (rot, f) in enumerate(agenda):
        celula(ws, f'B{27 + i}', rot)
        celula(ws, f'C{27 + i}', f, '0')
    regra(ws, 'C28:C29', 'C28>0', VERM_BG, VERM_TX, True)
    regra(ws, 'C30', 'C30>0', OURO_BG, OURO_TX, True)

    # Despesas por categoria (E..H)
    secao(ws, 'E8', 'Despesas por categoria')
    tabela_cab(ws, 9, 5, ['Categoria', 'Pago', 'Previsto', '% do pago'])
    for i in range(N_CATEG):
        r = 10 + i
        celula(ws, f'E{r}', f'=IF({ref("Listas", f"A{2 + i}")}="","",{ref("Listas", f"A{2 + i}")})')
        celula(ws, f'F{r}', f'=IF(E{r}="","",{soma_despesas(MES_INI, MES_FIM, cat=f"E{r}")})', MOEDA)
        celula(ws, f'G{r}', f'=IF(E{r}="","",{soma_despesas(MES_INI, MES_FIM, chr(34) + "Previsto" + chr(34), cat=f"E{r}")})', MOEDA)
        celula(ws, f'H{r}', f'=IF(OR(E{r}="",$C$11=0),"",F{r}/$C$11)', PCT)
    ws.column_dimensions['H'].width = 10

    # Gastos por pessoa (E..G), abaixo das categorias
    p0 = 10 + N_CATEG + 2            # 24
    secao(ws, f'E{p0}', 'Despesas pagas por pessoa')
    tabela_cab(ws, p0 + 1, 5, ['Pessoa', 'Pago', '% do pago'])
    quem = lambda criterio: (f'SUMIFS({R["desp_valor"]},{R["desp_quem"]},{criterio},{no_mes(R["desp_data"])},'
                             f'{R["desp_status"]},"<>Previsto")')
    for i in range(N_PESSOAS):
        r = p0 + 2 + i
        celula(ws, f'E{r}', f'=IF({ref("Família", f"A{2 + i}")}="","",{ref("Família", f"A{2 + i}")})')
        celula(ws, f'F{r}', f'=IF(E{r}="","",{quem(f"E{r}")})', MOEDA)
        celula(ws, f'G{r}', f'=IF(OR(E{r}="",$C$11=0),"",F{r}/$C$11)', PCT)
    r = p0 + 2 + N_PESSOAS           # "Não informado"
    celula(ws, f'E{r}', 'Não informado', cor=CINZA)
    celula(ws, f'F{r}', f'={quem(chr(34) + chr(34))}', MOEDA)
    celula(ws, f'G{r}', f'=IF($C$11=0,"",F{r}/$C$11)', PCT)
    fim_pessoas = r

    # O ano mês a mês
    a0 = max(fim_pessoas, 30) + 3
    secao(ws, f'B{a0}', 'O ano mês a mês')
    tabela_cab(ws, a0 + 1, 2, ['Mês', 'Receitas recebidas', 'Despesas pagas', 'Saldo', 'A receber (previsto)', 'A pagar (previsto)'])
    for m in range(12):
        r = a0 + 2 + m
        fim = f'EOMONTH($B{r},0)'
        no_m = lambda data: f'{data},">="&$B{r},{data},"<="&{fim}'
        celula(ws, f'B{r}', f'=DATE(YEAR($C$4),{m + 1},1)', MES_ANO)
        celula(ws, f'C{r}', f'=SUMIFS({R["rec_valor"]},{no_m(R["rec_data"])},{R["rec_status"]},"<>Previsto")', MOEDA)
        celula(ws, f'D{r}', '=' + soma_despesas(f'$B{r}', fim), MOEDA)
        celula(ws, f'E{r}', f'=C{r}-D{r}', MOEDA, True)
        celula(ws, f'F{r}', f'=SUMIFS({R["rec_valor"]},{no_m(R["rec_data"])},{R["rec_status"]},"Previsto")', MOEDA)
        celula(ws, f'G{r}', '=' + soma_despesas(f'$B{r}', fim, '"Previsto"'), MOEDA)
        regra(ws, f'B{r}:G{r}', f'$B{r}=$C$5', MENTA, None, True)
    rt = a0 + 14
    celula(ws, f'B{rt}', 'Total do ano', negrito=True, preencher=LAVADO)
    for col in 'CDEFG':
        celula(ws, f'{col}{rt}', f'=SUM({col}{a0 + 2}:{col}{a0 + 13})', MOEDA, True, preencher=LAVADO)

    # Gráficos
    ch = BarChart()
    ch.type = 'bar'
    ch.title = 'Despesas pagas por categoria'
    ch.add_data(Reference(ws, min_col=6, min_row=9, max_row=9 + N_CATEG), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=5, min_row=10, max_row=9 + N_CATEG))
    ch.legend = None
    ch.x_axis.scaling.orientation = 'maxMin'
    ch.y_axis.number_format = '#,##0'
    ch.y_axis.majorGridlines = None
    ch.series[0].graphicalProperties.solidFill = VERDE
    ch.series[0].graphicalProperties.line.solidFill = VERDE
    ch.height, ch.width = 8.5, 15
    grafico_sem_sobreposicao(ch)
    ws.add_chart(ch, 'I8')

    ch2 = BarChart()
    ch2.type = 'col'
    ch2.grouping = 'clustered'
    ch2.title = 'Receitas × despesas no ano'
    ch2.add_data(Reference(ws, min_col=3, max_col=4, min_row=a0 + 1, max_row=a0 + 13), titles_from_data=True)
    ch2.set_categories(Reference(ws, min_col=2, min_row=a0 + 2, max_row=a0 + 13))
    ch2.x_axis.number_format = 'mmm'
    ch2.y_axis.number_format = '#,##0'
    ch2.legend.position = 'b'
    for s, cor in zip(ch2.series, (VERDE, 'DC2626')):
        s.graphicalProperties.solidFill = cor
        s.graphicalProperties.line.solidFill = cor
    ch2.height, ch2.width = 8.5, 15
    grafico_sem_sobreposicao(ch2)
    ws.add_chart(ch2, f'I{a0}')


def montar_calendario(ws):
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 2
    for col in 'BCDEFGH':
        ws.column_dimensions[col].width = 17
    titulo(ws, 'B1', 'Calendário', 18)
    celula(ws, 'B2', 'Mês', negrito=True)
    celula(ws, 'C2', f'={ref("Painel", "$C$5")}', MES_ANO, True)
    ws['D2'] = 'Muda junto com a data de referência do Painel (C4).'
    ws['D2'].font = fonte(cor=CINZA, italico=True)
    leg = [('B3', '+ receitas do dia', VERDE_ESC), ('C3', '− despesas do dia', VERM_TX), ('D3', 'itens na agenda', CINZA)]
    for end, txt, cor in leg:
        ws[end] = txt
        ws[end].font = fonte(cor=cor, tam=9)
    dias = ['Domingo', 'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado']
    tabela_cab(ws, 5, 2, dias)
    inicio = '($C$2-WEEKDAY($C$2)+1)'
    for w in range(6):
        topo = 6 + 4 * w
        for d in range(7):
            col = get_column_letter(2 + d)
            data = f'{col}{topo}'
            celula_data = ws[data]
            celula_data.value = f'={inicio}+{7 * w + d}'
            celula_data.number_format = 'd'
            celula_data.font = fonte(True, NAV, 11)
            ws[f'{col}{topo + 1}'] = f'=SUMIFS({R["rec_valor"]},{R["rec_data"]},{data})'
            ws[f'{col}{topo + 1}'].number_format = '"+ R$ "#,##0.00;;""'
            ws[f'{col}{topo + 1}'].font = fonte(cor=VERDE_ESC, tam=9)
            ws[f'{col}{topo + 2}'] = f'=SUMIFS({R["desp_valor"]},{R["desp_data"]},{data})'
            ws[f'{col}{topo + 2}'].number_format = '"− R$ "#,##0.00;;""'
            ws[f'{col}{topo + 2}'].font = fonte(cor=VERM_TX, tam=9)
            ws[f'{col}{topo + 3}'] = f'=COUNTIFS({ref("Agenda", "$A:$A")},{data})'
            ws[f'{col}{topo + 3}'].number_format = '0" na agenda";;""'
            ws[f'{col}{topo + 3}'].font = fonte(cor=CINZA, tam=9)
            for k in range(4):
                c = ws[f'{col}{topo + k}']
                c.border = Border(left=FINO, right=FINO, top=FINO if k == 0 else None, bottom=FINO if k == 3 else None)
        bloco = f'B{topo}:H{topo + 3}'
        regra(ws, bloco, f'B${topo}=TODAY()', MENTA, VERDE_ESC, True)
        regra(ws, bloco, f'MONTH(B${topo})<>MONTH($C$2)', 'F8FAFC', 'CBD5E1')


# ------------------------------------------------------------------ principal
def gerar(destino, com_exemplos=True):
    wb = Workbook()
    wb._fonts = IndexedList([Font(name=FONTE, size=10)])   # fonte padrão da pasta: Arial 10
    wb.remove(wb.active)
    abas = {nome: wb.create_sheet(nome) for nome in ABAS}
    ex = EXEMPLO if com_exemplos else {k: [] for k in EXEMPLO}

    montar_inicio(abas['Início'])
    montar_painel(abas['Painel'])
    montar_calendario(abas['Calendário'])
    montar_receitas(abas['Receitas'], ex['Receitas'])
    montar_despesas(abas['Despesas'], ex['Despesas'])
    montar_cartoes(abas['Cartões'], ex['Cartões'])
    montar_parcelamentos(abas['Parcelamentos'], ex['Parcelamentos'])
    montar_objetivos(abas['Objetivos'], ex['Objetivos'])
    montar_aportes(abas['Aportes'], ex['Aportes'])
    montar_metas(abas['Metas'], ex['Metas'])
    montar_limites(abas['Limites'], ex['Limites'])
    montar_agenda(abas['Agenda'], ex['Agenda'])
    montar_familia(abas['Família'], ex['Família'])
    montar_listas(abas['Listas'])

    cores = {'Início': NAV, 'Painel': NAV, 'Calendário': NAV, 'Listas': CINZA, 'Família': CINZA}
    for nome, ws in abas.items():
        ws.sheet_properties.tabColor = cores.get(nome, VERDE)
    wb.active = 1   # abre no Painel
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--em-branco', action='store_true', help='só a estrutura, sem os dados de exemplo')
    p.add_argument('--saida', type=Path, default=None, help='arquivo .xlsx de saída')
    a = p.parse_args()
    padrao = 'CasaOrganizada-em-branco.xlsx' if a.em_branco else 'CasaOrganizada.xlsx'
    saida = a.saida or Path(__file__).with_name(padrao)
    print(gerar(saida, not a.em_branco))
