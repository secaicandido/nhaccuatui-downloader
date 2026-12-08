# Contribuindo

Obrigado por contribuir! Processo rápido e profissional:

## Setup

```bash
git clone <url-deste-repo> nhaccuatui-downloader
cd nhaccuatui-downloader
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Antes de abrir o PR

```bash
make lint       # ruff (erros bloqueiam o CI)
make test       # suíte offline (pytest)
make coverage   # cobertura mínima configurada: 70%
```

- Testes **não** devem depender de rede: use `httpx.MockTransport` e fixtures
  sintéticas em `tests/fixtures/` (URLs `fake`/`st=fake` são intencionais).
- Um comportamento novo ⇒ um teste novo. Mudança no extrator ⇒ fixture nova
  reproduzindo o formato.
- Mensagens/UX da CLI em português; código e docstrings técnicas em português
  também são bem-vindos (o projeto é bilíngue por convenção de clareza).

## Estilo

- Python 3.10+, type hints, dataclasses;
- Sem `shell=True`, sem segredos no código, sem URLs assinadas reais em fixtures;
- Erros esperados viram exceções de `exceptions.py` com mensagem acionável.

## Estrutura útil

- `docs/ARCHITECTURE.md` — como as peças se encaixam e por quê;
- `docs/SECURITY.md` — invariantes de segurança que não podem regredir.
