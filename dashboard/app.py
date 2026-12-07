# -*- coding: utf-8 -*-
"""Brasileirao Analytics AI - interface Streamlit local (Python 3.8)."""
import json
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from google.cloud import bigquery

BASE = Path(__file__).resolve().parent
CONFIG = json.loads((BASE / 'config.json').read_text(encoding='utf-8'))
MODE = os.environ.get('DATA_MODE', CONFIG.get('data_mode', 'csv')).strip().lower()
PROJECT = CONFIG['project']
DATASET = CONFIG['dataset']
LOCATION = CONFIG.get('location', 'US')
TTL = int(CONFIG.get('cache_ttl_seconds', 3600))
MAX_BYTES = int(CONFIG.get('maximum_bytes_billed', 1000000000))

st.set_page_config(page_title='Brasileirão Analytics | 2026', page_icon='⚽', layout='wide')
st.markdown('''<style>
.stApp {background-color:#101827;color:#f8fafc;}
h1,h2,h3 {color:#f8fafc;}
[data-testid="stMetric"] {background:#1e293b;padding:14px;border-radius:10px;}
</style>''', unsafe_allow_html=True)

@st.cache_resource
def get_client():
    return bigquery.Client(project=PROJECT, location=LOCATION)

ALLOWED_TABLES = {'tb_classificacao', 'tb_desempenho_clube', 'tb_estatisticas_rodada', 'tb_forma_recente', 'tb_artilharia', 'tb_gols_por_clube', 'tb_gols_por_periodo'}

@st.cache_data(ttl=TTL, show_spinner='Carregando dados analíticos...')
def load_table(table):
    if table not in ALLOWED_TABLES:
        raise ValueError('Tabela não permitida: ' + table)
    if MODE == 'csv':
        path = BASE / 'data' / (table + '.csv')
        if not path.is_file():
            raise FileNotFoundError('Arquivo ausente: {}. Execute exportar_gold.py no seu computador.'.format(path))
        return pd.read_csv(path, encoding='utf-8')
    if MODE != 'bigquery':
        raise ValueError('data_mode deve ser csv ou bigquery')
    sql = 'SELECT * FROM `{}.{}.{}`'.format(PROJECT, DATASET, table)
    job_config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, use_query_cache=True)
    rows = get_client().query(sql, job_config=job_config, location=LOCATION).result()
    return pd.DataFrame([dict(row.items()) for row in rows])

def filter_season(frame, season):
    return frame[frame['temporada'].astype(str) == str(season)].copy()

def show_table(frame, columns, names=None):
    available = [c for c in columns if c in frame.columns]
    result = frame[available].copy()
    if names:
        result = result.rename(columns=names)
    st.dataframe(result, use_container_width=True, hide_index=True)

st.title('⚽ BRASILEIRÃO ANALYTICS')
st.caption('Plataforma de dados • BigQuery Gold • Streamlit')
if MODE == 'csv':
    st.caption('Dados publicados em snapshot • filtros e gráficos interativos')

try:
    classificacao = load_table('tb_classificacao')
except Exception as exc:
    st.error('Não foi possível carregar os dados: {}'.format(exc))
    st.info('Modo público: execute exportar_gold.py localmente e inclua os arquivos CSV em data/. Modo BigQuery: confira as credenciais.')
    st.stop()

if classificacao.empty:
    st.warning('A tabela Gold de classificação está vazia.')
    st.stop()

@st.cache_data(ttl=TTL)
def load_monitoramento():
    path = BASE / 'data' / 'monitoramento.json'
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


seasons = sorted(classificacao['temporada'].dropna().unique().tolist(), reverse=True)
with st.sidebar:
    st.header('Filtros')
    season = st.selectbox('Temporada', seasons)
    if st.button('Atualizar dados'):
        load_table.clear()
        load_monitoramento.clear()
        st.rerun()
    st.caption('Dados em cache por {} minutos. Fonte: {}.'.format(TTL // 60, 'snapshot CSV' if MODE == 'csv' else 'BigQuery'))

page = st.sidebar.radio('Página', ['Monitoramento', 'Classificação', 'Mandante x Visitante', 'Evolução por rodada', 'Forma recente', 'Gols e Artilharia'], index=0)

def status_label(value):
    return {'sucesso': 'Sucesso', 'falha': 'Falha', 'em_execucao': 'Em execução',
            'indisponivel': 'Indisponível'}.get(value, 'Indisponível')


def format_brasilia(value):
    if not value:
        return 'Indisponível'
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            return 'Indisponível'
        return dt.astimezone(ZoneInfo('America/Sao_Paulo')).strftime('%d/%m/%Y %H:%M:%S')
    except (ValueError, TypeError, KeyError):
        return 'Indisponível'

def show_monitoramento():
    st.subheader('MONITORAMENTO • PIPELINE E QUALIDADE')
    st.caption('Retrato exportado do BigQuery. Não é monitoramento em tempo real.')
    metadata = load_monitoramento()
    if metadata is None:
        st.info('Execute localmente: python exportar_monitoramento.py')
        return
    st.caption('Metadados exportados em: {} (Brasília)'.format(format_brasilia(metadata.get('gerado_em_utc'))))
    execution = metadata.get('execucoes') or {}
    recent = execution.get('ultima_execucao') or {}
    quality = metadata.get('data_quality') or {}
    summary = quality.get('resumo_lote')
    a, b, c = st.columns(3)
    a.metric('Status do pipeline', status_label(recent.get('status')))
    b.metric('DQ aprovadas', summary.get('aprovadas', 0) if summary else '—')
    c.metric('DQ reprovadas', summary.get('reprovadas', 0) if summary else '—')
    st.caption('Última execução registrada: {} (Brasília)'.format(format_brasilia(recent.get('data_execucao'))))
    if summary is None:
        st.info('Não foi possível identificar o último lote de Data Quality.')
    if recent.get('status') == 'falha':
        st.error('A última execução registrada indica falha.')
    elif recent.get('status') != 'sucesso':
        st.warning('Não foi possível confirmar sucesso da última execução.')
    if summary and summary['reprovadas']:
        st.error('Existem verificações reprovadas no último lote de Data Quality identificado.')
    if not execution.get('ordenacao_confiavel', False):
        st.warning('A ordem das execuções não está validada.')
    st.markdown('#### Execuções recentes')
    executions = execution.get('execucoes_recentes') or []
    if executions:
        df = pd.DataFrame(executions)
        df['data_execucao'] = df['data_execucao'].map(format_brasilia)
        df['status'] = df['status'].map(status_label)
        df['possui_erro'] = df['possui_erro'].map({True: 'Sim', False: 'Não'}).fillna('Indisponível')
        st.dataframe(df.rename(columns={'data_execucao': 'Data/hora (Brasília)', 'etapa': 'Etapa', 'status': 'Status', 'possui_erro': 'Possui erro'}), use_container_width=True, hide_index=True)
    else:
        st.info('Nenhuma execução disponível.')
    st.markdown('#### Data Quality • verificações recentes')
    checks = quality.get('verificacoes_recentes') or []
    if checks:
        df = pd.DataFrame(checks)
        df['data_execucao'] = df['data_execucao'].map(format_brasilia)
        df['status'] = df['status'].map(status_label)
        cols = [c for c in ['data_execucao', 'regra', 'status', 'violacoes'] if c in df.columns]
        st.dataframe(df[cols].rename(columns={'data_execucao': 'Data/hora (Brasília)', 'regra': 'Regra', 'status': 'Status', 'violacoes': 'Violações'}), use_container_width=True, hide_index=True)
        st.caption('Registros recentes podem pertencer a diferentes execuções.')
    else:
        st.info('Nenhuma verificação disponível.')
    for warning in metadata.get('avisos') or []:
        st.warning(warning)
    st.caption('Atualizar dados recarrega snapshots publicados; não executa o pipeline nem consulta o BigQuery.')

if page == 'Classificação':
    st.subheader('CLASSIFICAÇÃO GERAL')
    data = filter_season(classificacao, season).sort_values('posicao')
    a, b, c = st.columns(3)
    a.metric('Clubes', len(data))
    b.metric('Jogos disputados', int(data['jogos'].sum() // 2))
    c.metric('Líder', str(data.iloc[0]['clube']) if len(data) else '-')
    cols = ['posicao','clube','pontos','jogos','vitorias','empates','derrotas','saldo_gols','aproveitamento']
    labels = {'posicao':'Pos.','clube':'Clube','pontos':'Pts','jogos':'J','vitorias':'V','empates':'E','derrotas':'D','saldo_gols':'SG','aproveitamento':'Apr. %'}
    def color_row(row):
        p = int(row['Pos.'])
        color = '#60a5fa' if p <= 4 else ('#f87171' if p >= 17 else '#f8fafc')
        return ['color: {}; background-color: #1e293b'.format(color)] * len(row)
    result = data[cols].rename(columns=labels)
    st.dataframe(result.style.apply(color_row, axis=1).format({'Apr. %':'{:.2f}'}), use_container_width=True, hide_index=True)
    st.caption('Posições calculadas pela regra estatística da tabela Gold; critérios oficiais de desempate podem diferir.')

elif page == 'Mandante x Visitante':
    st.subheader('DESEMPENHO • MANDANTE X VISITANTE')
    data = filter_season(load_table('tb_desempenho_clube'), season)
    if data.empty:
        st.warning('Sem dados para esta temporada.')
    else:
        clubs = sorted(data['clube'].dropna().unique().tolist())
        selected = st.multiselect('Clubes', clubs, default=clubs[:5])
        view = data[data['clube'].isin(selected)] if selected else data
        fig = px.bar(view, x='aproveitamento', y='clube', color='mando', barmode='group', orientation='h',
                     color_discrete_sequence=['#22c55e','#60a5fa'], labels={'clube':'Clube','aproveitamento':'Aproveitamento (%)','mando':'Mando'})
        fig.update_layout(paper_bgcolor='#101827', plot_bgcolor='#101827', font_color='#f8fafc', height=max(420, len(view['clube'].unique()) * 42))
        st.plotly_chart(fig, use_container_width=True)
        show_table(view.sort_values(['clube','mando']), ['clube','mando','jogos','vitorias','empates','derrotas','pontos','aproveitamento'])

elif page == 'Evolução por rodada':
    st.subheader('EVOLUÇÃO DA CLASSIFICAÇÃO')
    data = filter_season(load_table('tb_estatisticas_rodada'), season)
    if data.empty:
        st.warning('Sem dados para esta temporada.')
    else:
        clubs = sorted(data['clube'].dropna().unique().tolist())
        selected = st.multiselect('Clubes', clubs, default=clubs[:4])
        view = data[data['clube'].isin(selected)] if selected else data
        fig = px.line(view.sort_values('rodada'), x='rodada', y='posicao_apos_rodada', color='clube', markers=True,
                      labels={'rodada':'Rodada','posicao_apos_rodada':'Posição','clube':'Clube'})
        fig.update_yaxes(autorange='reversed', dtick=1)
        fig.update_layout(paper_bgcolor='#101827', plot_bgcolor='#101827', font_color='#f8fafc', height=520)
        st.plotly_chart(fig, use_container_width=True)
        st.caption('Evolução registrada nas rodadas com partidas finalizadas.')

elif page == 'Monitoramento':
    show_monitoramento()

elif page == 'Forma recente':
    st.subheader('FORMA RECENTE • ÚLTIMOS CINCO JOGOS')
    data = filter_season(load_table('tb_forma_recente'), season)
    if data.empty:
        st.warning('Sem dados para esta temporada.')
    else:
        cols = ['clube','sequencia_resultados','jogos','vitorias','empates','derrotas','pontos','aproveitamento']
        show_table(data.sort_values('pontos', ascending=False), cols,
                   {'clube':'Clube','sequencia_resultados':'Sequência','jogos':'J','vitorias':'V','empates':'E','derrotas':'D','pontos':'Pts','aproveitamento':'Apr. %'})

elif page == 'Gols e Artilharia':
    st.subheader('GOLS E ARTILHARIA')
    st.caption('Indicadores da camada Gold; não representam estatísticas oficiais verificadas externamente.')
    try:
        art = filter_season(load_table('tb_artilharia'), season)
        clubes_gols = filter_season(load_table('tb_gols_por_clube'), season)
        periodos = filter_season(load_table('tb_gols_por_periodo'), season)
    except (FileNotFoundError, ValueError) as exc:
        st.warning('Snapshots de gols indisponíveis. Execute localmente python exportar_gold.py e atualize os CSVs.')
        st.caption(str(exc))
    else:
        required_art = {'jogador', 'clube', 'gols'}
        required_clube = {'clube', 'gols', 'gols_normais', 'gols_contra_favor'}
        required_periodo = {'tempo', 'faixa_minuto', 'gols', 'gols_normais', 'gols_contra_favor'}
        missing = {
            'tb_artilharia': required_art - set(art.columns),
            'tb_gols_por_clube': required_clube - set(clubes_gols.columns),
            'tb_gols_por_periodo': required_periodo - set(periodos.columns),
        }
        missing = {name: cols for name, cols in missing.items() if cols}
        if missing:
            for name, cols in missing.items():
                st.error('{}: faltam as colunas {}.'.format(name, ', '.join(sorted(cols))))
            st.info('Atualize os três jobs Gold e execute exportar_gold.py para gerar os CSVs com as novas colunas.')
        else:
            art = art.copy()
            clubes_gols = clubes_gols.copy()
            periodos = periodos.copy()
            for df in (art, clubes_gols, periodos):
                for col in ('gols', 'gols_normais', 'gols_contra_favor'):
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
            # Defesa adicional para snapshots antigos: nunca atribuir gols contra à artilharia.
            art = art[~art['jogador'].fillna('').astype(str).str.contains(r'\(\s*contra\s*\)', case=False, regex=True)].copy()
            art = art.dropna(subset=['jogador', 'clube'])
            art = art.groupby(['jogador', 'clube'], as_index=False)['gols'].sum()
            clubes = sorted(set(art['clube'].astype(str)) | set(clubes_gols['clube'].dropna().astype(str)))
            escolhido = st.selectbox('Clube', ['Todos os clubes'] + clubes)
            todos = escolhido == 'Todos os clubes'
            ranking = art if todos else art[art['clube'].astype(str) == escolhido]
            ranking = ranking.sort_values(['gols', 'jogador', 'clube'], ascending=[False, True, True]).copy()
            gc = clubes_gols if todos else clubes_gols[clubes_gols['clube'].astype(str) == escolhido]
            gc = gc.dropna(subset=['clube']).copy()
            totais = gc.groupby('clube', as_index=False)[['gols_normais', 'gols_contra_favor', 'gols']].sum()
            totais = totais.sort_values(['gols', 'clube'], ascending=[False, True])
            a, b, c, d = st.columns(4)
            a.metric('Gols a favor', int(gc['gols'].sum()))
            b.metric('Gols normais', int(gc['gols_normais'].sum()))
            c.metric('Gols contra a favor', int(gc['gols_contra_favor'].sum()))
            d.metric('Jogadores com gols', int((ranking['gols'] > 0).sum()))
            if not gc.empty and abs(gc['gols'].sum() - gc['gols_normais'].sum() - gc['gols_contra_favor'].sum()) > 0.001:
                st.warning('Os totais da Gold não conciliam: gols ≠ gols normais + gols contra a favor.')

            st.markdown('#### Ranking de artilheiros')
            st.caption('Somente gols normais. Gols contra não são creditados aos jogadores.')
            if ranking.empty:
                st.info('Não há artilheiros para o filtro selecionado.')
            else:
                show_table(ranking, ['jogador', 'clube', 'gols'], {'jogador': 'Jogador', 'clube': 'Clube', 'gols': 'Gols'})
                top = ranking.head(15).copy()
                # Um clube: nomes simples e sem legenda. Todos: identificar o clube.
                top['rotulo'] = (top['jogador'].astype(str) + ' (' + top['clube'].astype(str) + ')') if todos else top['jogador'].astype(str)
                # Plotly exibe a primeira categoria na parte inferior por padrão.
                # Inverter o eixo coloca o maior artilheiro no topo.
                fig = px.bar(top, x='gols', y='rotulo', color='clube', orientation='h',
                             category_orders={'rotulo': top['rotulo'].tolist()},
                             labels={'gols': 'Gols', 'rotulo': 'Jogador', 'clube': 'Clube'}, text='gols')
                fig.update_yaxes(categoryorder='array', categoryarray=top['rotulo'].tolist(), autorange='reversed')
                fig.update_traces(textposition='outside', cliponaxis=False)
                fig.update_layout(paper_bgcolor='#101827', plot_bgcolor='#101827', font_color='#f8fafc',
                                  height=max(440, len(top) * 34), legend_title_text='Clube',
                                  showlegend=todos,
                                  margin=dict(l=15, r=35, t=20, b=20))
                st.plotly_chart(fig, use_container_width=True)

            st.markdown('#### Gols por clube')
            st.caption('Gols a favor = gols normais + gols contra marcados pelos adversários.')
            if totais.empty:
                st.info('Sem gols por clube para o filtro selecionado.')
            else:
                show_table(totais, ['clube', 'gols_normais', 'gols_contra_favor', 'gols'],
                           {'clube': 'Clube', 'gols_normais': 'Gols normais',
                            'gols_contra_favor': 'Gols contra a favor', 'gols': 'Total de gols'})
                if 'mando' in gc.columns:
                    with st.expander('Detalhamento por mando'):
                        detalhe = gc.groupby(['clube', 'mando'], as_index=False, dropna=False)[['gols_normais', 'gols_contra_favor', 'gols']].sum()
                        show_table(detalhe.sort_values(['clube', 'mando']),
                                   ['clube', 'mando', 'gols_normais', 'gols_contra_favor', 'gols'],
                                   {'clube': 'Clube', 'mando': 'Mando', 'gols_normais': 'Gols normais',
                                    'gols_contra_favor': 'Gols contra a favor', 'gols': 'Total de gols'})
                barras = totais.melt(id_vars=['clube'], value_vars=['gols_normais', 'gols_contra_favor'],
                                     var_name='tipo', value_name='quantidade')
                barras['tipo'] = barras['tipo'].map({'gols_normais': 'Gols normais', 'gols_contra_favor': 'Gols contra a favor'})
                fig = px.bar(barras, x='clube', y='quantidade', color='tipo', barmode='stack',
                             category_orders={'clube': totais['clube'].tolist()},
                             color_discrete_map={'Gols normais': '#7dd3fc', 'Gols contra a favor': '#fbbf24'},
                             labels={'clube': 'Clube', 'quantidade': 'Gols', 'tipo': 'Tipo'})
                fig.update_layout(paper_bgcolor='#101827', plot_bgcolor='#101827', font_color='#f8fafc',
                                  xaxis_tickangle=-45, height=480, margin=dict(t=35, b=90))
                st.plotly_chart(fig, use_container_width=True)

            st.markdown('#### Gols por período')
            if not todos:
                st.info('Os períodos são agregados para toda a temporada: a tabela Gold não possui dimensão clube.')
            if periodos.empty:
                st.info('Sem gols por período para esta temporada.')
            else:
                gp = periodos.groupby(['tempo', 'faixa_minuto'], as_index=False, dropna=False)[['gols_normais', 'gols_contra_favor', 'gols']].sum()
                import re
                def ordem_tempo(valor):
                    valor = str(valor).strip().lower()
                    if valor.startswith('1') or valor.startswith('primeiro'):
                        return 1
                    if valor.startswith('2') or valor.startswith('segundo'):
                        return 2
                    return 99
                def ordem_faixa(valor):
                    numeros = re.findall(r'\d+', str(valor))
                    return int(numeros[0]) if numeros else 999
                gp['_tempo'] = gp['tempo'].map(ordem_tempo)
                gp['_faixa'] = gp['faixa_minuto'].map(ordem_faixa)
                gp = gp.sort_values(['_tempo', '_faixa', 'faixa_minuto'])
                gp['rotulo'] = gp['tempo'].fillna('Não informado').astype(str) + ' / ' + gp['faixa_minuto'].fillna('Não informado').astype(str)
                show_table(gp, ['tempo', 'faixa_minuto', 'gols_normais', 'gols_contra_favor', 'gols'],
                           {'tempo': 'Tempo', 'faixa_minuto': 'Faixa de minutos',
                            'gols_normais': 'Gols normais', 'gols_contra_favor': 'Gols contra a favor', 'gols': 'Total de gols'})
                barras = gp.melt(id_vars=['rotulo'], value_vars=['gols_normais', 'gols_contra_favor'],
                                 var_name='tipo', value_name='quantidade')
                barras['tipo'] = barras['tipo'].map({'gols_normais': 'Gols normais', 'gols_contra_favor': 'Gols contra a favor'})
                fig = px.bar(barras, x='rotulo', y='quantidade', color='tipo', barmode='stack',
                             category_orders={'rotulo': gp['rotulo'].tolist()},
                             color_discrete_map={'Gols normais': '#7dd3fc', 'Gols contra a favor': '#fbbf24'},
                             labels={'rotulo': 'Período', 'quantidade': 'Gols', 'tipo': 'Tipo'})
                fig.update_layout(paper_bgcolor='#101827', plot_bgcolor='#101827', font_color='#f8fafc',
                                  height=450, xaxis_tickangle=-30, margin=dict(t=35, b=75))
                st.plotly_chart(fig, use_container_width=True)

st.divider()
st.caption('Brasileirão Data Platform | Python • GCP • BigQuery • Streamlit')
