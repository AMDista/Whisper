# Whisper Transcription

Serviço local de transcrição de áudio e vídeo, com interface web em português. Corre **faster-whisper** (CTranslate2) sobre CPU ou GPU, guarda cada transcrição num JSON canónico e exporta-a a pedido para Markdown, texto, SRT, VTT, CSV ou JSON.

## Funcionalidades

- Interface web em português, tema claro e escuro, sem dependências de CDN.
- Upload em streaming de áudio e vídeo (até 4 GB por ficheiro, configurável), com progresso.
- Fila de trabalhos sequencial (um modelo em memória de cada vez), progresso percentual e cancelamento.
- Escolha de modelo (`tiny` … `large-v3`, `turbo`, `distil-large-v3`), idioma ou detecção automática.
- Prompt inicial e *hotwords* para estabilizar nomes próprios e vocabulário do domínio.
- Filtro de silêncios (VAD) e *temperature fallback* para reduzir alucinações e repetições.
- Cada transcrição é guardada uma vez (JSON com segmentos e metadados); os formatos de exportação são gerados a pedido, com ou sem marcas de tempo.
- Pré-visualização na interface, com pesquisa dentro da transcrição.
- Ficheiros identificados por hash SHA-256: um upload repetido devolve o ficheiro já existente.
- Recuperação após reinício: trabalhos interrompidos voltam à fila.

## Requisitos

- Python 3.10–3.12 (o `faster-whisper` ainda não publica binários para 3.13+)
- `ffmpeg` (leitura de áudio e vídeo)

```bash
# Arch
sudo pacman -S ffmpeg

# Debian/Ubuntu
sudo apt install ffmpeg

# macOS
brew install ffmpeg
```

## Instalação

```bash
git clone https://github.com/AMDista/Whisper.git
cd Whisper
chmod +x start.sh
./start.sh
```

O script cria o ambiente virtual (`.venv`), instala as dependências (reinstala quando `requirements.txt` muda), verifica o `ffmpeg` e arranca o servidor em **http://127.0.0.1:5002**. Se existir `uv`, usa-o para criar o ambiente com Python 3.12.

### Manual

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m transcriptor
```

### Docker

```bash
docker build -t whisper-transcription .
docker run --rm -p 5002:5002 -v whisper-data:/data whisper-transcription
```

O volume `/data` guarda uploads, transcrições, base de dados e os modelos descarregados.

## Utilização

1. Arraste ficheiros de áudio ou vídeo para a zona de envio (ou clique para escolher) e prima **Enviar ficheiros**.
2. Ajuste as definições: modelo, idioma, prompt, hotwords, VAD e marcas de tempo. As definições ficam guardadas no navegador.
3. Em cada ficheiro, prima **Transcrever**. O progresso aparece na lista; a transcrição pode ser cancelada durante a execução.
4. Quando termina, **Ver** abre a pré-visualização com pesquisa; os botões **MD, TXT, SRT, VTT, CSV, JSON** descarregam o formato pretendido.

### Formatos de entrada

- **Áudio**: WAV, MP3, M4A, FLAC, OGG, OPUS, AAC, WMA
- **Vídeo**: MP4, MKV, MOV, AVI, WEBM, MPEG, MPG, M4V, FLV, WMV

### Modelos

| Modelo | Tamanho aprox. | Notas |
|---|---|---|
| `tiny`, `base` | 75–150 MB | Testes rápidos |
| `small`, `medium` | 0,5–1,5 GB | Equilíbrio |
| `large-v3` | ~3 GB | Máxima qualidade (por omissão) |
| `turbo` | ~1,6 GB | Rápido, qualidade próxima do large |
| `distil-large-v3` | ~1,5 GB | Inglês; rápido |

Sem GPU, `large-v3` corre em CPU com `int8` a cerca de um terço do tempo real; para entrevistas longas, considere `turbo` ou `medium`. Os modelos são descarregados do Hugging Face na primeira utilização e ficam em cache.

### Prompt e hotwords

O **prompt** (vocabulário) e as **hotwords** são entregues ao modelo antes do reconhecimento e são o que fixa topónimos, antropónimos e termos do domínio (ex.: *Sociedade Filarmónica Figueirense, Figueira da Foz, Espera dos Reis, maestro*). Devem ser ajustados por entrevista.

## Configuração

Variáveis de ambiente:

| Variável | Omissão | Descrição |
|---|---|---|
| `WHISPER_DATA_DIR` | `./data` | Pasta de dados (uploads, transcrições, `whisper.db`) |
| `WHISPER_HOST` | `127.0.0.1` | Interface onde o servidor escuta |
| `WHISPER_PORT` | `5002` | Porta |
| `WHISPER_MAX_UPLOAD_MB` | `4096` | Limite de tamanho por ficheiro |
| `WHISPER_DEFAULT_MODEL` | `large-v3` | Modelo proposto na interface |
| `WHISPER_DEVICE` | `auto` | `auto`, `cpu` ou `cuda` |
| `WHISPER_COMPUTE_TYPE` | `auto` | `auto`, `int8`, `float16`, `float32`, … |
| `WHISPER_THREADS` | `0` | Threads de CPU (0 = automático) |
| `WHISPER_MODEL_CACHE_DIR` | cache do Hugging Face | Onde guardar os modelos |

Também aceita `--host` e `--port` na linha de comandos.

## API

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/health` | Versão, dispositivo, modelos, idiomas, formatos e limite de upload |
| `POST` | `/api/media` | Upload em `multipart/form-data` (campo `file`) |
| `GET` | `/api/media` | Lista de ficheiros, trabalhos e trabalho ativo |
| `DELETE` | `/api/media/{id}` | Elimina ficheiro, trabalhos e transcrições |
| `POST` | `/api/media/{id}/transcribe` | Enfileira transcrição (`model`, `language`, `prompt`, `hotwords`, `vad`, `timestamps`, `task`) |
| `GET` | `/api/jobs/{id}` | Estado e progresso do trabalho |
| `POST` | `/api/jobs/{id}/cancel` | Cancela trabalho em fila ou em curso |
| `GET` | `/api/jobs/{id}/transcript` | JSON canónico da transcrição |
| `GET` | `/api/jobs/{id}/export/{fmt}` | Exporta em `md`, `txt`, `srt`, `vtt`, `csv` ou `json` (`?timestamps=0` remove marcas de tempo) |

Exemplo:

```bash
curl -F "file=@entrevista.mp3" http://127.0.0.1:5002/api/media
curl -X POST http://127.0.0.1:5002/api/media/<id>/transcribe \
  -H "Content-Type: application/json" \
  -d '{"model":"large-v3","language":"pt","prompt":"Sociedade Filarmónica Figueirense","hotwords":"Figueira da Foz"}'
curl -OJ http://127.0.0.1:5002/api/jobs/<job_id>/export/srt
```

## Estrutura do projeto

```
Whisper/
├── transcriptor/
│   ├── __main__.py      # ponto de entrada (uvicorn)
│   ├── config.py        # configuração e listas de opções
│   ├── db.py            # SQLite (media, jobs)
│   ├── engine.py        # faster-whisper, cache de modelos, progresso
│   ├── exporter.py      # MD, TXT, SRT, VTT, CSV, JSON
│   ├── jobs.py          # fila e worker
│   ├── main.py          # FastAPI: API REST e rotas da interface
│   └── static/          # index.html, style.css, app.js
├── tests/               # pytest (API, exportação, fila)
├── requirements.txt     # dependências
├── requirements-dev.txt # dependências de desenvolvimento
├── start.sh             # arranque local
├── Dockerfile
└── LICENSE
```

Dados em `data/` (criado automaticamente):

```
data/
├── whisper.db                     # metadados (media, jobs)
├── uploads/<media_id>/source.ext  # ficheiros enviados
└── transcripts/<job_id>.json      # transcrições canónicas
```

## Testes

```bash
pip install -r requirements-dev.txt
pytest
```

Os testes usam um motor simulado; não descarregam modelos nem precisam de GPU.

## Segurança

A aplicação destina-se a uso local (`127.0.0.1`). Não tem autenticação nem limites de taxa; para a expor na rede, coloque-a atrás de um proxy inverso com autenticação e TLS. Os caminhos são sempre resolvidos a partir de identificadores gerados pelo servidor (sem nomes de ficheiro fornecidos pelo cliente) e todos os ficheiros ficam dentro de `WHISPER_DATA_DIR`.

## Licença

MIT — ver [LICENSE](LICENSE).

## Créditos

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) e [CTranslate2](https://github.com/OpenNMT/CTranslate2) — motor de transcrição
- [OpenAI Whisper](https://github.com/openai/whisper) — modelos
- [FastAPI](https://fastapi.tiangolo.com/) — servidor web
