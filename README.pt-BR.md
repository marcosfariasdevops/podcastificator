<div align="center">
  <img src="src/podcastificator/app/icon.svg" alt="Podcastificator" width="96" height="96" />
  <h1>Podcastificator</h1>
  <p>
    Entram os clipes brutos, sai o podcast editado.<br />
    Limpe o áudio, transcreva com o Whisper e edite o episódio riscando palavras da transcrição, não recortando ondas sonoras.<br />
    Software livre para editar podcasts localmente. O uso de IA na nuvem é opcional.
  </p>
  <p>
    <a href="https://github.com/marcosfariasdevops/podcastificator/releases"><img src="https://img.shields.io/github/v/release/marcosfariasdevops/podcastificator?include_prereleases&label=release" alt="Versão" /></a>
    <a href="https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml"><img src="https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <img src="https://img.shields.io/badge/platform-Linux%20(Flatpak)-4A86CF" alt="Plataforma: Linux (Flatpak)" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="Licença: GPL-3.0-or-later" /></a>
    <a href="https://discord.gg/6YwrdjWSfZ"><img src="https://img.shields.io/badge/chat-Discord-5865F2?logo=discord&logoColor=white" alt="Discord" /></a>
  </p>
  <p>
    <a href="README.md">English</a> · Português (Brasil)
  </p>
  <p>
    <a href="#como-funciona">Como funciona</a> ·
    <a href="#recursos">Recursos</a> ·
    <a href="#instalação">Instalação</a> ·
    <a href="#primeiros-passos">Primeiros passos</a> ·
    <a href="#recursos-de-ia">IA</a> ·
    <a href="#documentação">Documentação</a>
  </p>
</div>

## Como funciona

Você grava o episódio em clipes separados (as perguntas de quem apresenta, os áudios de WhatsApp de quem é entrevistado) e os adiciona ao projeto. O Podcastificator limpa cada clipe com a cadeia de ffmpeg do próprio programa, transcreve e escreve o episódio inteiro como um texto editável, o `edit.md`. Você corta o áudio apagando texto e depois gera um arquivo masterizado em loudness, que é verificado e recebe uma nota.

```mermaid
flowchart LR
    raw["clipes brutos<br/>001_Host.m4a, 004_Guest.mp3, ..."] --> order["ordenar e nomear<br/>números, pistas do WhatsApp, IA"]
    order --> enhance["melhorar<br/>redução de ruído, EQ, compressão, nível"]
    enhance --> transcribe["transcrever<br/>Whisper, tempo de cada palavra"]
    transcribe --> edit["edit.md<br/>cortes sugeridos já riscados"]
    edit --> you(["você edita o texto<br/>na página ou em qualquer editor"])
    you --> render["gerar<br/>correção automática, acelerar para caber, master"]
    render --> out["out/episodio-v1.mp3<br/>verificado, nota de 0 a 100"]
    out -. "ainda não ficou bom" .-> you
```

Cada versão gerada fica ao lado dos cortes de que saiu, então voltar a um corte anterior é um clique.

## Recursos

| | O que você tem |
|---|---|
| **Edição pelo texto** | Clique ou arraste sobre palavras para cortá-las, descarte ou reordene clipes inteiros, ouça um clipe como editado, desfaça, e veja a duração do episódio contra o limite do programa enquanto edita. |
| **Áudio limpo** | Cada voz passa pela cadeia de filtros ffmpeg do programa (redução de ruído, EQ, compressão, nivelamento), com etapas que só valem para gravações ruidosas ou estouradas. |
| **Transcrição** | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) na CPU, com o tempo de cada palavra e um vocabulário de nomes para escrever certo o nome de quem participa. |
| **Cortes sugeridos** | Conversa de produção no começo ou no fim de um clipe ("tá gravando?", "are we recording?") já vem riscada; para manter, tire o risco. |
| **Ordem dos clipes** | Áudios de WhatsApp sem número são ordenados pelo nome e pelas tags do arquivo, pela alternância de vozes e pelo que dizem; uma resposta longa pode ser dividida em pedaços. |
| **Verificações** | Silêncio morto, corte no meio da fala, palavras de hesitação, áudio estourado, falhas, clipes ruidosos e loudness, cada um com o tempo que leva até a palavra. |
| **Nota** | Cada versão recebe uma nota de 0 a 100 para áudio e edição, para comparar versões do mesmo programa. |
| **Caber no tempo** | A correção automática leva as bordas dos cortes para momentos de silêncio; acelerar para caber toca os clipes mais lentos mais rápido, no mesmo tom, até o episódio caber. |
| **Formatos de programa** | Tudo o que muda de um programa para outro (vozes, cadeias, frases de corte, duração, loudness, vinheta de abertura e de encerramento) fica num arquivo YAML por programa. |
| **IA opcional** | Conferir a ordem, achar regravações, cortes para caber, nomes próprios e texto do episódio, com um modelo local do [Ollama](https://ollama.com/) ou com a API do Claude, da OpenAI ou do OpenCode. |
| **Janela nativa** | GTK 4 e libadwaita, tema claro e escuro, notificação quando um trabalho longo termina, em inglês e português do Brasil. |

## Instalação

**Windows x64 e Macs com Apple Silicon (experimental)** — Extraia todo o ZIP e abra `Podcastificator.exe` no Windows ou `Podcastificator.app` no macOS. Mantenha os arquivos auxiliares junto ao executável. O editor abre no navegador padrão do seu computador. Use Sair no editor para encerrar o servidor local. O Whisper baixa o modelo no primeiro uso. O TinyASR está disponível só no Linux. Os pacotes ainda não têm assinatura de distribuidor nem notarização da Apple e podem ser bloqueados pelo sistema.

**Linux** — Baixe o `podcastificator.flatpak` da [versão mais recente](https://github.com/marcosfariasdevops/podcastificator/releases) e instale:

```bash
flatpak install --user podcastificator.flatpak
flatpak run io.github.marcosfariasdevops.Podcastificator                                  # a janela
flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator --help # a linha de comando
```

Ele precisa do runtime GNOME 51, que o `flatpak install` baixa do Flathub. O que vem dentro e quais permissões pede: [Flatpak](docs/flatpak.md) (em inglês).

> [!NOTE]
> O primeiro **Preparar** baixa o modelo do Whisper (uns 500 MB para o `small`). Tudo roda na CPU, então preparar um episódio longo leva alguns minutos; gerar o áudio final é rápido.

No Linux x86-64, escolha **TinyASR (experimental)** em **Novo projeto → Modelo de transcrição**. Auto detecta português ou inglês. Espanhol e italiano usam o mesmo pacote de 34,1 MB, incluindo o detector de voz compartilhado. Se escolher outro idioma, o app baixa o pacote correspondente na primeira preparação. Os arquivos são verificados contra uma [revisão fixa do TinyASR](https://huggingface.co/TelegramMessenger/TinyASR/tree/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/models) e reutilizados offline. O vocabulário personalizado requer Whisper. Confira os limites das palavras antes de cortar.

## Primeiros passos

Abra o **Podcastificator** pelo menu de apps: crie um projeto, adicione o áudio, clique em **Preparar**, edite na página e **Exportar**.

Ou pela linha de comando (aqui, `podcastificator` quer dizer `flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator`):

```bash
podcastificator new ~/Música/Podcastificator/meu-programa ~/Downloads/0*_* -f interview --title "Meu programa"
podcastificator prepare ~/Música/Podcastificator/meu-programa    # melhora, transcreve, escreve o edit.md
$EDITOR ~/Música/Podcastificator/meu-programa/edit.md           # corte apagando texto
podcastificator render ~/Música/Podcastificator/meu-programa     # out/meu-programa-v1.mp3, verificado e com nota
```

`interview` (quem apresenta e convidados) e `solo` (uma voz) são os formatos iniciais; copie um para fazer o do seu programa ([Formatos de programa](docs/formats.md), em inglês).

## Recursos de IA

A IA é opcional e cada recurso pode ser desligado. Na primeira execução o Podcastificator pergunta se você quer usá-la; se sim, instala o [Ollama](https://ollama.com/) na pasta de dados do próprio app, inicia e baixa o `llama3.2:3b`, e nada sai do seu computador. **Configurações → IA → IA local** refaz essa instalação ou aponta para o Ollama do sistema, outra URL ou outro modelo.

Para usar um modelo na nuvem, escolha **Claude (Anthropic API)**, **OpenAI API** ou **OpenCode API** em **Configurações → IA → Provedor de IA** e adicione uma chave de API. Com um provedor na nuvem, as transcrições que os recursos de IA leem são enviadas a ele. O Claude usa `claude-opus-5-5` por padrão; um servidor compatível com a OpenAI funciona pela **URL base**; o OpenCode lista os modelos de chat pagos ativados na sua conta (não o OpenCode Go, que é para agentes de programação, nem os gratuitos, que só respondem dentro do OpenCode). As chaves ficam no `ai.yaml`, que só você pode ler; `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` ou `OPENCODE_API_KEY` no ambiente vale mais que uma chave salva, e `PODCASTIFICATOR_AI` (`ollama`, `anthropic`, `openai`, `opencode`) mais que o provedor salvo.

## Onde fica cada coisa

| O quê | Onde |
|---|---|
| Episódios | **Configurações → Geral → Biblioteca**, por padrão `Podcastificator` dentro da sua pasta de Música (`$PODCASTIFICATOR_EPISODES` muda isso) |
| Formatos de programa | `formats/` na pasta de configuração (`$PODCASTIFICATOR_FORMATS` muda isso), que começa com os formatos que vêm no app |
| Configurações | `settings.json` e `ai.yaml` na pasta de configuração |
| Pasta de configuração | `~/.var/app/io.github.marcosfariasdevops.Podcastificator/config/podcastificator` no Flatpak, `~/.config/podcastificator` num checkout |

## Documentação

Como cada etapa funciona está em [docs/](docs/README.md), em inglês, com diagramas dos fluxos principais:

- [Fazendo um episódio](docs/episodes.md): os comandos, a pasta, o cache do `prepare` e a edição do `edit.md`
- [A interface web e a janela do app](docs/web-ui.md): a página de projetos, o editor, as configurações e os botões de IA
- [Ordenar e dividir clipes](docs/ordering.md): arquivos sem número, um arquivo longo cortado em pedaços
- [Verificações de qualidade](docs/quality.md): as verificações, a correção automática, acelerar para caber e a nota
- [Formatos de programa](docs/formats.md): o YAML que descreve um programa
- [Mapa do código](docs/code-map.md): o que cada módulo faz
- [Glossário](GLOSSARY.md): as palavras que o app e a documentação usam

## Situação

Antes da 1.0. Nasceu do fluxo de um programa (fala em português, áudios de WhatsApp) e está sendo generalizado: formatos, comandos e arquivos ainda podem mudar entre versões menores, como registra o [CHANGELOG.md](CHANGELOG.md). As versões saem no [GitHub](https://github.com/marcosfariasdevops/podcastificator/releases); ainda não está no Flathub. O que está planejado fica nas [issues](https://github.com/marcosfariasdevops/podcastificator/issues).

## Comunidade e contribuições

Dúvidas, ideias e conversa sobre o seu programa são bem-vindas no [Discord](https://discord.gg/6YwrdjWSfZ). Relatos de bugs, ideias e pull requests também: o [CONTRIBUTING.md](CONTRIBUTING.md) explica como montar um checkout (`uv sync`, `uv run podcastificator web`) e como uma mudança entra, e o [Código de Conduta](CODE_OF_CONDUCT.md) vale para todo mundo que participa. Relate vulnerabilidades em particular, como diz o [SECURITY.md](SECURITY.md).

## Licença

GPL-3.0-or-later: veja [LICENSE](LICENSE).

O Podcastificator se apoia no [ffmpeg](https://ffmpeg.org/), no [faster-whisper](https://github.com/SYSTRAN/faster-whisper), no [GTK](https://gtk.org/) e na [libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/) e, para os recursos de IA local, no [Ollama](https://ollama.com/).
