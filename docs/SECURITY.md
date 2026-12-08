# Segurança (modelo de ameaças resumido)

Projeto pessoal/CLI local: o "atacante" relevante é, principalmente,
**conteúdo não confiável** (páginas e metadados vindos da rede) e URLs
fornecidas por terceiros. Resumo STRIDE aplicado ao fluxo principal:

| Categoria | Ameaça | Mitigação implementada | Onde |
|---|---|---|---|
| Spoofing | URL de host estranho disfarçada de NCT | Allowlist de hosts de página (`*.nhaccuatui.com`, `lumomusic.id`); credenciais embutidas na URL são recusadas | `urls.py`, `client.py` |
| Tampering | Path traversal via título/template (`../`, `/`, `\`) | `sanitize_filename` remove separadores/ilegais; template rejeita absoluto e `..`; destino conferido com `resolve()` dentro da pasta de saída | `utils.py`, `downloader.py` |
| Tampering | Página adulterada apontando stream para servidor arbitrário (SSRF no download) | Streams só via HTTPS de `*.nct.vn`/`*.nhaccuatui.com` | `client.py`, `downloader.py` |
| Information disclosure | Vazamento de cookie/sessão do usuário | Cookie vem só de `NCT_COOKIE`; nunca logado, nunca incluído em mensagens de erro; `.env` ignorado pelo git | `config.py`, `.gitignore` |
| Information disclosure | URLs assinadas (query `st=&e=`) exibidas/compartilhadas | `info` oculta a query por padrão (`--show-url`); JSON inclui as URLs porque são efêmeras e necessárias à automação — trate-as como temporárias | `cli.py` |
| Denial of service | Loop infinito/arquivo gigante/playlist infinita | Timeouts, retries limitados com backoff, workers limitados (1–16), busca limitada (≤50) | `config.py`, `downloader.py`, `cli.py` |
| Elevation of privilege | Shell injection no ffmpeg | `subprocess.run` com lista de argumentos, sem `shell=True`; URL validada antes | `downloader.py` |
| Repudiation | "Baixei sem saber" | `--dry-run` mostra destinos antes; saída padrão lista cada item | `cli.py` |

## O que este projeto deliberadamente **não** faz

- Não contorna VIP/paywall, login, CAPTCHA ou DRM;
- Não coleta credenciais, cookies de terceiros ou tokens de visitante embutidos no SSR;
- Não executa JavaScript da página nem carrega navegador headless;
- Não faz upload, telemetria ou qualquer coleta de dados.

## Relatando um problema

Abra uma issue descrevendo o impacto e um exemplo mínimo **sem** URLs
assinadas, cookies ou credenciais. Para uso local, mantenha `NCT_COOKIE`
apenas no ambiente/shell — nunca em arquivos versionados.
