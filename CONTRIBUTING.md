# Contribuindo

Obrigado por contribuir! Processo rápido e profissional — e
[`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) aplica-se a todas as interacções.

## Setup

```bash
git clone https://github.com/secaicandido/nhaccuatui-downloader.git
cd nhaccuatui-downloader
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
make check       # lint (ruff) + testes com cobertura — a mesma porta do CI
```

> Atalho sem activar nada: `./run.sh --help` cria a `.venv` e instala tudo.

## Fluxo de trabalho (trunk-based)

- `main` está sempre publicável; nada de branches de longa duração.
- Trabalho novo ⇒ branch curta a partir de `main`: `feat/<slug>`,
  `fix/<slug>`, `docs/<slug>`, `chore/<slug>`, `ci/<slug>`.
- Abra um PR contra `main` preenchendo o template (checklist incluída).
  O CI (`lint` + testes em Python 3.10–3.13 + build) tem de ficar verde.

## Commits

Conventional Commits, em português, imperativo:

```
feat: v0.8.0 — pesquisa por artista na UI
fix:    album via Graph API quando SSR vem truncado
docs:   actualiza FAQ de certificados
chore:  organiza templates do GitHub
ci:     separa job de lint da matriz de testes
```

Tipos: `feat`, `fix`, `docs`, `chore`, `ci`, `refactor`, `test`, `style`.
Um commit = uma mudança lógica; nada de misturar refactor com feature.

## Antes de abrir o PR

```bash
make lint       # ruff (erros bloqueiam o CI)
make test       # suíte offline (pytest)
make coverage   # cobertura mínima configurada: 70%
make check      # os três, de uma vez
```

- Testes **não** devem depender de rede: use `httpx.MockTransport` e fixtures
  sintéticas em `tests/fixtures/` (URLs `fake`/`st=fake` são intencionais).
- Um comportamento novo ⇒ um teste novo. Mudança no extrator ⇒ fixture nova
  reproduzindo o formato.
- Mudança visível ao utilizador ⇒ entrada em `CHANGELOG.md` sob `[Unreleased]`.
- Mensagens/UX da CLI em português; código e docstrings técnicas em português
  também são bem-vindos (o projeto é bilíngue por convenção de clareza).

## Estilo

- Python 3.10+, type hints, dataclasses;
- Sem `shell=True`, sem segredos no código, sem URLs assinadas reais em fixtures;
- Erros esperados viram exceções de `exceptions.py` com mensagem acionável;
- `.editorconfig` define o formato (LF, UTF-8, final newline) — respeite-o.

## Versionamento e release (mantenedor)

SemVer (`MAJOR.MINOR.PATCH`) com **fonte única de verdade**:
`[project] version` em `pyproject.toml` (o pacote lê-a via
`importlib.metadata`; nunca hardcode a versão noutros ficheiros).

1. Mova as notas de `[Unreleased]` para `## [X.Y.Z] - YYYY-MM-DD` no CHANGELOG
   e suba `version` no `pyproject.toml`.
2. `make check` verde. Commit de release: `chore(release): vX.Y.Z`.
3. Tag anotada e push:
   ```bash
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin main vX.Y.Z
   ```
4. O workflow `release.yml` constrói wheel/sdist e cria a GitHub Release
   com as notas extraídas do CHANGELOG (sem publicação no PyPI).

## Estrutura útil

- `docs/ARCHITECTURE.md` — como as peças se encaixam e por quê;
- `docs/SECURITY.md` — invariantes de segurança que não podem regredir;
- `docs/TROUBLESHOOTING.md` — problemas frequentes e soluções.
