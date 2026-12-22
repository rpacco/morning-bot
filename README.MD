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

**Arquitetura**

O caminho de um rascunho num dia normal, da coleta até o post:

```mermaid
flowchart TD
    sched["Cloud Scheduler<br/>a cada 5 min, 8h às 10h55, dias úteis"] --> mtt["m-tt · coletores<br/>BCB, IBGE, FGV, ABICOM e SSP"]
    mtt --> tg["Telegram · chat privado<br/>gráfico, texto, botões e buscas no X"]
    mtt --> fs[("Firestore · tt-bot<br/>status de cada rascunho")]
    tg --> x["Você posta no X<br/>e responde quem comenta o dado"]
    tg -- "webhook (botões e links de posts)" --> hook["m-tt-telegram<br/>registra o botão ou o link do seu post,<br/>ou lê o post de outra conta"]
    hook --> fs
    hook -- "post e nossos posts recentes" --> llm["Modelos grátis do OpenRouter<br/>3 sugestões que citam o nosso post"]
    llm -. "sugestões" .-> tg

    classDef gcp fill:#EEEDFE,stroke:#534AB7,color:#26215C
    classDef voce fill:#E1F5EE,stroke:#0F6E56,color:#04342C
    classDef ext fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    class sched,mtt,fs,hook gcp
    class tg,x voce
    class llm ext
```

O que a função `m-tt` faz com cada indicador:

```mermaid
flowchart LR
    subgraph fontes["Fontes externas"]
        direction LR
        bcb["BCB<br/>SGS e agenda"]
        ibge["IBGE<br/>calendário e SIDRA"]
        fgv["FGV IBRE<br/>IGP-M e IGP-DI via SGS"]
        abicom["ABICOM<br/>PPI, histórico no BigQuery"]
        ssp["SSP-SP<br/>API de estatísticas"]
        anfavea["ANFAVEA<br/>desligada desde dez/2026"]
    end

    subgraph etapas["Função m-tt, para cada indicador"]
        direction TB
        s1["Saiu algo hoje?<br/>calendário de cada fonte"] -- sim --> s2["Já foi entregue hoje?<br/>consulta ao Firestore"]
        s2 -- não --> s3["Texto e gráfico<br/>pandas e matplotlib"]
        s3 --> s4["Revisor automático<br/>valores nan, tamanho, lacunas"]
        s4 --> s5["Envio para aprovação<br/>Telegram e Firestore pendente"]
    end

    fontes --> etapas

    classDef fonte fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    classDef off fill:#F1EFE8,stroke:#888780,stroke-dasharray:4 3,color:#888780
    classDef gcp fill:#EEEDFE,stroke:#534AB7,color:#26215C
    class bcb,ibge,fgv,abicom,ssp fonte
    class anfavea off
    class s1,s2,s3,s4,s5 gcp
    style fontes fill:transparent,stroke:#888780
    style etapas fill:transparent,stroke:#534AB7
```

Como o código chega ao Google Cloud a cada push na `main`:

```mermaid
flowchart TD
    push["Push na main<br/>repositório no GitHub"] --> actions["GitHub Actions<br/>roda o gcloud deploy"]
    actions --> build["Cloud Build<br/>monta a imagem"]
    build --> ar["Artifact Registry<br/>limpeza: mantém 1 versão, apaga após 3 dias"]
    ar --> mtt["m-tt<br/>chamada pelo Scheduler"]
    ar --> hook["m-tt-telegram<br/>chamada pelo Telegram"]
    mtt --> logs["Cloud Logging<br/>logs das duas funções"]
    hook --> logs

    classDef github fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
    classDef gcp fill:#EEEDFE,stroke:#534AB7,color:#26215C
    class push,actions github
    class build,ar,mtt,hook,logs gcp
```

**Publicação com aprovação manual (Telegram)**

Nada é postado no X automaticamente. Para cada indicador divulgado, o bot manda para um chat privado no Telegram:

1. o gráfico;
2. o texto pronto para copiar, com os avisos do revisor no topo;
3. os botões **Abrir no X** (abre o editor do X com o texto), **✅ Postei** e **🗑 Descartar**;
4. os botões de busca no X, para achar quem está comentando o mesmo dado:
   * **🔥 Repercussão hoje**: os posts em português mais relevantes sobre o indicador desde o dia do rascunho, de qualquer conta;
   * **🔎 Contas da lista**: os posts mais recentes sobre o indicador feitos pelas contas de [`config/x_watchlist.txt`](config/x_watchlist.txt) (pessoas que comentam os indicadores), um @ por linha. Com uma lista longa, a busca é dividida em até 4 botões;
   * **📣 Perfis de notícia**: o mesmo para os perfis grandes de notícia de [`config/x_watchlist_noticias.txt`](config/x_watchlist_noticias.txt). Esses posts juntam dezenas de respostas em minutos, então só vale responder logo depois da publicação.

**Opções de gráfico do IPCA e do IPCA-15.** Logo depois do rascunho chegam mais dois gráficos, para postar no lugar do principal. Cada um traz na legenda uma frase pronta para copiar:

* **12 meses na história:** a taxa em 12 meses nos últimos 10 anos. O título diz "maior nível desde" ou "menor nível desde" quando faz pelo menos 6 meses que a taxa não chegava a esse valor; senão, compara com o mês anterior. A comparação começa em junho de 1995, a primeira taxa em 12 meses só com meses do Real.
* **Contribuição por grupo:** quantos pontos percentuais cada um dos 9 grupos somou ou tirou do índice do mês (variação × peso, do SIDRA). O gráfico só é enviado se a soma dos grupos bater com o índice publicado, com tolerância de 0,02 ponto.

As opções não têm botões nem registro próprio: o status continua na mensagem do rascunho. Se uma opção falhar, o rascunho não é afetado. Se você postar só a frase pronta, sem o texto do rascunho, mande o link do post como resposta ao rascunho ou a um dos gráficos, porque o bot não acha o rascunho pelo texto.

**Celulares roubados em São Paulo.** Quando a SSP-SP publica um mês novo na base "Celulares Subtraídos" (cerca de uma vez por mês, sem data marcada), chegam três gráficos:

* **Mapa da capital** (rascunho principal, com os botões): a variação dos roubos no ano em cada um dos 93 distritos policiais, com as 5 maiores altas e as 5 maiores quedas em número de casos.
* **Horário** (opção): roubos na capital por dia da semana e hora, nos últimos 12 meses. Não há versão para furtos porque dois terços deles não têm hora.
* **Evolução** (opção): roubos e furtos por mês no estado, contra o ano anterior.

Cada boletim conta uma vez (delegacia + ano + número) e no lugar onde o crime ocorreu, como pede a metodologia da SSP. A base não é estatística oficial, e os posts dizem isso. As planilhas têm cerca de 100 MB, então o bot só baixa uma quando ela muda, no máximo uma por execução, e guarda no Firestore (coleção `state`) apenas os totais por mês. Para simular: `python -m src.run_ssp_phones --dry-run --out <pasta>`.

**Registro do seu post.** Depois de postar um rascunho, mande o link do seu post no chat do bot, ou compartilhe o post pelo app do X com o chat. O bot reconhece que o post é do @EconDataViz (ou da conta em `X_HANDLE`) e acha o rascunho de origem. Ele usa a mensagem do rascunho, se o link vier como resposta a ela, ou procura nos rascunhos dos últimos 7 dias o texto mais parecido com o do post. O rascunho vira **✅ Postado**, como se você tivesse tocado no botão. O link só fica guardado no Firestore (`post_url`) se o post tiver imagem, conferida pelo embed do X. As respostas só citam posts com o gráfico, e um post sem imagem é marcado como postado, mas nunca é citado. O botão **Abrir no X** do rascunho preenche só o texto, então anexe o gráfico antes de postar.

**Sugestões de resposta.** Achou um post de outra conta para responder? Mande o link dele no chat. O bot lê o post pelo embed público do X e manda ao modelo de linguagem os nossos posts dos últimos 7 dias, mais os rascunhos de hoje ainda não postados. O modelo escolhe o nosso post sobre o mesmo assunto e escreve 3 respostas com ângulos diferentes, usando os números desse post: o número que faltou, o contexto e uma leitura curta.

* **Com link registrado:** o botão **✍️ Responder** abre o X já respondendo ao post, com o texto e o link do nosso post. O X mostra o nosso post, com o gráfico, logo abaixo da resposta. As sugestões ficam em até 250 caracteres, para caber o link.
* **Sem link registrado:** a mensagem avisa. Mande o link do seu post e peça as sugestões de novo, ou anexe o gráfico.
* **Nenhum post sobre o assunto:** as respostas saem sem números.

Para usar um rascunho específico, mande o link como resposta à mensagem dele (texto ou gráfico). Um texto junto com o link vira uma nota para o modelo, por exemplo "foco em serviços". A mensagem marca com ⚠️ os números que não aparecem nos nossos posts nem no post original e diz qual modelo escreveu as sugestões. Confira os números antes de postar. Se o post for privado ou o embed falhar, mande o link com o texto do post colado junto.

Os modelos, em ordem (lista em [`utils/reply_suggestions.py`](utils/reply_suggestions.py)):

1. **Modelos grátis do [OpenRouter](https://openrouter.ai)**, com `OPENROUTER_API_KEY`: primeiro os de uso geral da lista `PREFERRED_FREE_MODELS` que ainda estiverem grátis, depois o roteador `openrouter/free`, que escolhe ao acaso um modelo grátis disponível. Se um falha ou responde fora do formato, vai para o próximo. Uma conta sem créditos comprados pode fazer 50 pedidos por dia aos modelos grátis (20 por minuto). Os provedores desses modelos podem guardar ou usar os textos para treino, o que aqui não é problema: só vão o post, que é público, e os rascunhos. Para trocar a lista sem mexer no código, defina `OPENROUTER_MODELS` com os ids separados por vírgula.
2. **Claude** (pago), com `ANTHROPIC_API_KEY`: usado sozinho, ou quando todos os modelos grátis falham.

Você acrescenta a sua leitura do dado, posta pelo app do X e manda o link do post no chat (ou toca em **✅ Postei**, que só registra o status). O status (`pending`, `posted`, `discarded`) fica na coleção `posts` do Firestore, e um indicador entregue não é reenviado no mesmo dia. Depois de **✅ Postei** os botões de busca continuam na mensagem: responda à mão os posts que encontrar, de preferência com o gráfico e um dado que o post não trouxe. As regras do X proíbem respostas automáticas a posts achados por busca, por isso o bot só abre a busca.

Configuração (uma vez):

1. Crie o bot com o [@BotFather](https://t.me/BotFather) (`/newbot`) e guarde o token. Abra o bot e mande `/start`.
2. Coloque `TELEGRAM_BOT_TOKEN=<token>` no `.env` (ignorado pelo git; o script de setup lê esse arquivo). Rode `python -m scripts.telegram_setup chat-id` e acrescente `TELEGRAM_CHAT_ID=<id>`; rode `python -m scripts.telegram_setup secret` e acrescente `TELEGRAM_WEBHOOK_SECRET=<valor>`. Confira com `python -m scripts.telegram_setup ping`.
3. Cadastre os três valores nos secrets do GitHub (Settings → Secrets and variables → Actions) **antes** do deploy: sem eles as funções sobem com as variáveis vazias. Para as sugestões de resposta, cadastre também `OPENROUTER_API_KEY` (chave grátis criada em [openrouter.ai](https://openrouter.ai)) e, se quiser o Claude como alternativa paga, `ANTHROPIC_API_KEY` (criada em [platform.claude.com](https://platform.claude.com)). Sem nenhuma das duas, o bot responde aos links avisando que falta a chave.
4. Faça o deploy (push na `main`). O workflow publica duas funções: `m-tt` (coletores) e `m-tt-telegram` (botões).
5. Aponte os botões para a função: `python -m scripts.telegram_setup set-webhook "$(gcloud functions describe m-tt-telegram --gen2 --region=us-central1 --format='value(serviceConfig.uri)')"` e confira com `webhook-info`. Rode de novo depois de atualizar o bot para receber as mensagens com links (o webhook passou a pedir `message` além de `callback_query`).
6. Teste o ciclo completo com `python -m scripts.telegram_setup test-draft` (precisa de `GOOGLE_APPLICATION_CREDENTIALS=gcp-credentials.json` no `.env`, porque grava no Firestore): toque em **✅ Postei** e o botão deve virar "✅ Postado · …".

Para testar um coletor sem enviar nada: `python -m src.run_bcb --dry-run` (também `run_ibge`, `run_ssp`). Para testar as sugestões de resposta no terminal, com `OPENROUTER_API_KEY` (ou `ANTHROPIC_API_KEY`) no `.env`: `python -m scripts.telegram_setup suggest <link do post> --nosso-post <link de um post nosso>` (repita `--nosso-post` para vários; `--rascunho "<texto>"` simula um rascunho ainda não postado). Acrescente `--modelo <id>` para comparar um modelo grátis específico.

**Fontes**

| Fonte | Como é coletada |
|---|---|
| BCB | API do SGS e agenda de divulgações do BCB |
| IBGE | API oficial de calendário (`servicodados.ibge.gov.br/api/v3/calendario`) + API do SIDRA |
| FGV IBRE | Calendário público do Portal IBRE; dados do IGP-M (com IPA-M e IPC-M) e do IGP-DI (com IPA-DI) pelas cópias no SGS do BCB. O portal de dados do FGV passou a exigir captcha e MFA no login (dez/2026), então IGP-10, Sondagens, ICE, IIE-Br, IAEmp, IVAR e Monitor do PIB estão sem fonte pública. A variação em 12 meses recalculada pelo SGS pode diferir alguns centésimos do release; o rascunho avisa isso no Telegram. |
| ABICOM | Relatórios diários do PPI no site da ABICOM |
| SSP-SP | API de estatísticas da SSP e planilhas anuais de celulares subtraídos; áreas das delegacias pelo GeoSampa (`src/ssp/distritos_policiais.json`) |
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
* `utils`: contém scripts que tratam dos logs/banco de dados, a revisão dos textos, a entrega/aprovação via Telegram, os botões de busca no X e as sugestões de resposta.
* `scripts`: utilitários de configuração do bot do Telegram.
* `main.py`: script principal que contem a função para deployment no GCP.
* `.github`: contém workflow file para automatização do deployment
* `requirements.txt`: contém os requisitos a serem instalados pela máquina que hospedará a função principal

**Contato**

Se você tiver alguma dúvida ou sugestão, por favor, entre em contato através do perfil no X/Twitter (@EconDataViz).