FROM python:3.12-slim

# Impede o python de criar arquivos .pyc e força o output para o terminal (sem buffer)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Instala as dependências do sistema necessárias para algumas bibliotecas compiladas (como lxml)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

# Instala os pacotes do requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Instala e fixa o framework do GCP apenas no ambiente Docker local, 
# para replicar o ambiente Cloud Function sem poluir o requirements.txt de prod
RUN pip install --no-cache-dir functions-framework==3.8.1

COPY . .

EXPOSE 8080

# Inicia o servidor do functions-framework apontando para nsssa função
CMD ["functions-framework", "--target=main_run", "--port=8080", "--debug"]
