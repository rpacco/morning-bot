# @EconDataViz: Um Projeto de divulgação e visualização de Dados no X/Twitter

**Descrição**

O perfil criado (@EconDataViz) é um projeto pessoal que visa fornecer dados e gráficos atualizados de dezenas de indicadores econômicos e sociais. A coleta, os gráficos e os rascunhos são automatizados; a publicação no X/Twitter é manual: cada rascunho chega no Telegram para aprovação e é postado à mão.

**Funcionamento**

* Coleta de dados de fontes públicas e privadas, incluindo API's e webscrapping de releases oficiais.
* Tratamento e parsing de dados utilizando ferramentas como BeautifulSoup, requests/httpx e pandas.
* Criação de gráficos personalizados para cada indicador monitorado, utilizando matplotlib e seaborn.
* Uso de ferramentas do Google Cloud Platform (GCP), incluindo Scheduler, Cloud Functions e Big Query, dentro da quota free-tier.
* Integração contínua do código através do Github Actions, garantindo o deploy automático das atualizações.
* Revisão automática de cada texto (valores `nan`, variáveis não preenchidas, tamanho) e envio para aprovação no Telegram.

**Publicação com aprovação manual (Telegram)**

Nada é postado no X automaticamente. Para cada indicador divulgado, o bot manda para um chat privado no Telegram:

1. o gráfico;
2. o texto pronto para copiar, com os avisos do revisor no topo;
3. os botões **Abrir no X** (abre o editor do X com o texto), **✅ Postei** e **🗑 Descartar**.

Você acrescenta a sua leitura do dado, posta pelo app do X e toca em **✅ Postei**. O status (`pending`, `posted`, `discarded`) fica na coleção `posts` do Firestore, e um indicador entregue não é reenviado no mesmo dia.

Configuração (uma vez):

1. Crie o bot com o [@BotFather](https://t.me/BotFather) (`/newbot`) e guarde o token. Abra o bot e mande `/start`.
2. Coloque `TELEGRAM_BOT_TOKEN=<token>` no `.env` (ignorado pelo git; o script de setup lê esse arquivo). Rode `python -m scripts.telegram_setup chat-id` e acrescente `TELEGRAM_CHAT_ID=<id>`; rode `python -m scripts.telegram_setup secret` e acrescente `TELEGRAM_WEBHOOK_SECRET=<valor>`. Confira com `python -m scripts.telegram_setup ping`.
3. Cadastre os três valores nos secrets do GitHub (Settings → Secrets and variables → Actions) **antes** do deploy: sem eles as funções sobem com as variáveis vazias.
4. Faça o deploy (push na `main`). O workflow publica duas funções: `m-tt` (coletores) e `m-tt-telegram` (botões).
5. Aponte os botões para a função: `python -m scripts.telegram_setup set-webhook "$(gcloud functions describe m-tt-telegram --gen2 --region=us-central1 --format='value(serviceConfig.uri)')"` e confira com `webhook-info`.
6. Teste o ciclo completo com `python -m scripts.telegram_setup test-draft` (precisa de `GOOGLE_APPLICATION_CREDENTIALS=gcp-credentials.json` no `.env`, porque grava no Firestore): toque em **✅ Postei** e o botão deve virar "✅ Postado · …".

Para testar um coletor sem enviar nada: `python -m src.run_bcb --dry-run` (também `run_ibge`, `run_ssp`).

**Fontes**

| Fonte | Como é coletada |
|---|---|
| BCB | API do SGS e agenda de divulgações do BCB |
| IBGE | API oficial de calendário (`servicodados.ibge.gov.br/api/v3/calendario`) + API do SIDRA |
| FGV IBRE | Calendário público do Portal IBRE; dados do IGP-M (com IPA-M e IPC-M) e do IGP-DI (com IPA-DI) pelas cópias no SGS do BCB. O portal de dados do FGV passou a exigir captcha e MFA no login (dez/2026), então IGP-10, Sondagens, ICE, IIE-Br, IAEmp, IVAR e Monitor do PIB estão sem fonte pública. A variação em 12 meses recalculada pelo SGS pode diferir alguns centésimos do release; o rascunho avisa isso no Telegram. |
| ABICOM | Relatórios diários do PPI no site da ABICOM |
| SSP-SP | API de estatísticas da SSP |
| ANFAVEA | **Desligada** (dez/2026): o site novo não tem mais as planilhas em Excel nem a data da coletiva na home, e a "Central de Dados" só entrega os dados por um endpoint interno. O código continua em `src/anfavea/` e `src/run_anfavea.py`. |

**Tecnologias Utilizadas**

* Python
* BeautifulSoup
* requests/httpx
* pandas
* matplotlib
* seaborn
* Google Cloud Platform (GCP)
* Github Actions

**Repositório**

Este repositório contém o código-fonte do bot. Você pode encontrar os seguintes diretórios e arquivos:

* `src`: contém os scripts de coleta/tratamento/postagem dos indicadores
* `utils`: contém scripts que tratam dos logs/banco de dados, a revisão dos textos e a entrega/aprovação via Telegram.
* `scripts`: utilitários de configuração do bot do Telegram.
* `main.py`: script principal que contem a função para deployment no GCP.
* `.github`: contém workflow file para automatização do deployment
* `requirements.txt`: contém os requisitos a serem instalados pela máquina que hospedará a função principal

**Contato**

Se você tiver alguma dúvida ou sugestão, por favor, entre em contato através do perfil no X/Twitter (@EconDataViz).