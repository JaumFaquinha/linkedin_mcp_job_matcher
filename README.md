# LinkedIn MCP Job Matcher (HTTP)

Serviço web em **FastAPI** que:
1. Recebe a descrição de uma vaga (escolaridade, requisitos, desejáveis, tempo de experiência, observações)  
2. Varre um **dataset** (CSV/JSON/TXT) com URLs de perfis do LinkedIn  
3. Usa um **MCP Server** (LinkedIn MCP) para coletar dados dos perfis  
4. Calcula a **aderência** e apresenta os **Top 5** candidatos

Interface web simples (PicoCSS) + endpoint `POST /analyze`.

---

## 1) Requisitos

- **Docker** ≥ 24
- **Docker Compose** v2
- Acesso a um **MCP Server HTTP** rodando e expondo:
  - `GET /mcp` para handshake (streamable HTTP do MCP)
  - Uma **tool** (padrão: `linkedin.fetch_profile`) que aceite `{ "url": "<linkedin-profile-url>" }`
- (Opcional) `make` para atalho de comandos

> ⚠️ O serviço **não faz login** no LinkedIn. O MCP Server deve ser responsável por qualquer autenticação necessária e retornar dados estruturados do perfil.

---

## 2) Estrutura do Projeto (sugestão)

```
project-root/
├─ app/
│  ├─ main.py                # FastAPI app
│  ├─ linkedin_mcp.py        # Cliente MCP (streamable HTTP)
│  ├─ scoring.py             # Regras de pontuação
│  ├─ templates/
│  │  ├─ index.html
│  │  └─ results.html
│  └─ static/
│     └─ ...                 # (opcional)
├─ Dockerfile
├─ docker-compose.yml
├─ .env                      # variáveis de ambiente
└─ README.md
```

---

## 3) Variáveis de Ambiente (`.env`)

Crie um arquivo `.env` na raiz com:

```env
# Porta pública do app FastAPI
APP_PORT=8000

# Conexão com o MCP Server (modo HTTP streamable)
MCP_HOST=host.docker.internal   # dentro do container, aponta para máquina host (ajuste se necessário)
MCP_PORT=8080                   # porta onde o MCP Server está ouvindo
MCP_PATH=/mcp                   # path do endpoint HTTP do MCP

# Nome da tool exposta pelo MCP para buscar o perfil:
MCP_PROFILE_TOOL=linkedin.fetch_profile

# Concorrência e timeout das chamadas ao MCP
MCP_CONCURRENCY=3
FETCH_TIMEOUT_S=60
```

> **Dica (Linux):** `host.docker.internal` pode não existir. Se o MCP rodar no host, use o IP do host (ex.: `172.17.0.1`) ou faça ambos funcionarem editando `/etc/hosts`.  
> **Dica (Compose em rede compartilhada):** Se o MCP estiver **em outro serviço do docker-compose** (ex.: `mcp`), você pode usar `MCP_HOST=mcp` e `MCP_PORT=<porta interna>`.

---

## 4) Dockerfile

Exemplo de `Dockerfile` mínimo:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Sistema
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl && \
    rm -rf /var/lib/apt/lists/*

# Dependências Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Código
COPY app ./app

# Porta interna do Uvicorn
EXPOSE 8000

# Entrypoint
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
```

> Certifique-se de ter um `requirements.txt` contendo (exemplo):
> ```
> fastapi==0.115.0
> uvicorn[standard]==0.30.6
> jinja2==3.1.4
> python-dotenv==1.0.1
> httpx==0.27.2
> anyio==4.6.2
> mcp[cli]==1.12.0
> ```
> (As versões podem variar; mantenha compatíveis com o seu código.)

---

## 5) docker-compose.yml

Exemplo com **apenas** o app (assumindo MCP já está rodando fora ou em outro compose):

```yaml
services:
  job-matcher-app:
    build:
      context: .
      dockerfile: Dockerfile
    container_name: job-matcher-app
    env_file:
      - .env
    ports:
      - "${APP_PORT}:8000"
    restart: unless-stopped
```

> Se você **também** quiser orquestrar o MCP Server neste compose, adicione um serviço `mcp` e aponte `MCP_HOST=mcp`. Exemplo (ilustrativo):
> ```yaml
> services:
>   mcp:
>     image: seu-registro/linkedIn-mcp:latest
>     ports:
>       - "8080:8080"
>     environment:
>       - SOME_AUTH_TOKEN=...
>   job-matcher-app:
>     build: .
>     env_file: .env
>     environment:
>       - MCP_HOST=mcp
>       - MCP_PORT=8080
>     depends_on:
>       - mcp
>     ports:
>       - "${APP_PORT}:8000"
> ```

---

## 6) Build & Run

```bash
# 1) Build
docker compose build

# 2) Subir
docker compose up -d

# 3) Logs (opcional)
docker compose logs -f job-matcher-app
```

Acesse:  
**http://localhost:8000** (ou `http://<seu-host>:${APP_PORT}`)

Health check rápido:
```bash
curl http://localhost:8000/health || true
```

---

## 7) Uso via Interface Web

1. Abra `http://localhost:8000`
2. Preencha:
   - **Education required** (ex.: `Bachelor`, `Master`, `High School`)
   - **Required skills** (ex.: `Python, FastAPI, Docker`)
   - **Desired skills** (ex.: `AWS, GitHub Actions`)
   - **Min years experience** (ex.: `3`)
   - **Notes** (opcional)
3. **Upload do dataset**
   - **CSV** com cabeçalho `linkedin_url` ou `url`
   - **JSON** array de objetos com `linkedin_url` ou `url`
   - **TXT** com uma URL por linha
4. Enviar. A página `results` mostrará:
   - Quantos perfis foram processados
   - Top 5 candidatos
   - Componentes da pontuação (required/desired/education/experience/keywords/penalty)
   - (Opcional) bloco `<details>` com erros agregados se algum perfil falhar

---

## 8) Uso via cURL (endpoint direto)

```bash
curl -F "education_required=Bachelor" \
     -F "required_skills=Python,FastAPI,Docker" \
     -F "desired_skills=AWS,GitHub Actions" \
     -F "min_years_experience=3" \
     -F "notes=We value clean code." \
     -F "dataset=@/caminho/para/dataset.csv" \
     http://localhost:8000/analyze
```

---

## 9) Formato de Dataset

### CSV (recomendado)
```csv
linkedin_url
https://www.linkedin.com/in/fulano/
https://www.linkedin.com/in/ciclano/
```
ou
```csv
url
https://www.linkedin.com/in/fulano/
https://www.linkedin.com/in/ciclano/
```

### JSON
```json
[
  {"linkedin_url": "https://www.linkedin.com/in/fulano/"},
  {"url": "https://www.linkedin.com/in/ciclano/"}
]
```

### TXT
```
https://www.linkedin.com/in/fulano/
https://www.linkedin.com/in/ciclano/
```

> O backend deduplica e mantém apenas URLs que contenham `"linkedin.com"`.

---

## 10) Configurações Úteis

- **Concorrência** (máximo de perfis analisados em paralelo):
  - `MCP_CONCURRENCY` (padrão: 3)
- **Timeout** de cada chamada ao MCP:
  - `FETCH_TIMEOUT_S` em segundos (padrão: 60)
- **Tool do MCP**:
  - `MCP_PROFILE_TOOL` (padrão: `linkedin.fetch_profile`)
- **Endpoint MCP**:
  - `MCP_HOST`, `MCP_PORT`, `MCP_PATH`

Altere no `.env` e **reinicie** o serviço:
```bash
docker compose up -d --build
```

---

## 11) Solução de Problemas (Troubleshooting)

### 11.1 “Profile could not be analyzed.” nos cards
- O MCP pode ter falhado, expirado, ou a URL estar inválida
- Veja o bloco `<details>` no topo da página `results` (se habilitado no template)  
- Confira os logs do app:
  ```bash
  docker compose logs -f job-matcher-app
  ```

### 11.2 Erros do `anyio` / `TaskGroup` / “Attempted to exit cancel scope…”
- Ocorre quando a sessão MCP HTTP é encerrada fora da task que a criou.  
- A implementação sugere **sessão por chamada** (`async with streamablehttp_client(...)`) para mitigar.  
- Se persistir:
  - Garanta `mcp[cli]` atualizado (`mcp[cli]>=1.12.0`)
  - Reduza `MCP_CONCURRENCY`
  - Aumente `FETCH_TIMEOUT_S`

### 11.3 “Cannot send a request, as the client has been closed.”
- Indica encerramento do cliente HTTPX no MCP antes do envio.  
- Verifique a **saúde do MCP Server** e a conectividade `MCP_HOST/MCP_PORT/MCP_PATH`.  
- Teste conectividade **de dentro** do container:
  ```bash
  docker exec -it job-matcher-app sh
  # dentro do container:
  apt-get update && apt-get install -y curl || true
  curl -v http://$MCP_HOST:$MCP_PORT$MCP_PATH
  ```

### 11.4 Todos os scores 0%
- Confirme se o MCP retorna dados estruturados (skills, experiences, education).  
- Verifique `MCP_PROFILE_TOOL`.  
- Revise `linkedin_mcp.py` (normalização) e `scoring.py` (pesos e regras).

### 11.5 “TypeError: Undefined doesn’t define __round__”
- O template usa `|round(1)`.  
- O backend deve sempre enviar números com `_safe_components()`.  
- Se alterou o template, use `|default(0)|float|round(1)`.

### 11.6 Acesso ao MCP no host (Linux)
- `host.docker.internal` pode não resolver.  
- Use o IP da bridge docker (ex.: `172.17.0.1`) ou ajuste `/etc/hosts`.

---

## 12) Desenvolvimento & Hot Reload (opcional)

Rodar local com hot reload:
```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

---

## 13) Parar e Remover

```bash
docker compose down
# Para remover imagens (cuidado):
# docker compose down --rmi all --volumes --remove-orphans
```

---

## 14) Licença

Defina aqui a licença do seu projeto (MIT, Apache-2.0, etc.).
