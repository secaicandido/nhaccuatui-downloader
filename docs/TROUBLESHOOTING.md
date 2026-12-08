# Problemas frequentes

Sintomas comuns, causa provável e solução. Se não resolver, abra uma
issue (sem URLs assinadas nem cookies) com a saída de `info <URL> --json`.

| Sintoma | O que fazer |
|---|---|
| `nhaccuatui-downloader: comando não encontrado` / `No module named 'typer'` | Estás sem a venv activada ou a usar o Python do sistema. Corre `./run.sh ...` a partir da pasta do projeto (cria a venv e instala tudo), ou `source .venv/bin/activate` antes do comando. Não uses o `python3` do sistema: faltam as dependências (httpx/typer/…), que só existem dentro da `.venv`. |
| Browser: `ERR_CONNECTION_REFUSED` em `127.0.0.1:8000` | O servidor web não está a correr nesse momento. Abre um terminal, corre `./run.sh web` e **mantém esse terminal aberto** enquanto usas a UI; depois recarrega a página. Se a porta estiver ocupada, o comando avisa — tenta `./run.sh web --port 8001`. |
| `Conteúdo não encontrado (404)` | A música foi removida do catálogo ou a chave está errada. Confere a URL no navegador. |
| `Todas as qualidades desta música são VIP` | Esperado: a qualidade só existe para assinantes. Usa `--quality 128` se houver versão pública, ou a tua sessão via `NCT_COOKIE` para conteúdo da tua conta. |
| `Não foi possível extrair o stream` | O site mudou o HTML. Corre `info <URL> --json`, ajusta `NCT_USER_AGENT` se houver bloqueio, e abre uma issue com a saída (sem URLs assinadas/cookie). |
| `requer ffmpeg` | Instala: `sudo apt install ffmpeg` (Linux), `brew install ffmpeg` (macOS) ou descarrega de ffmpeg.org. O Docker já traz o ffmpeg. |
| Download parou no meio | Corre o mesmo comando de novo: o `.part` é retomado automaticamente. Usa `--overwrite` para recomeçar. |
| Link exportado devolve 403 | URLs de stream são assinadas e expiram. Exporta de novo (`list`) ou baixa directamente — o download renova o link uma vez em caso de 403. |
