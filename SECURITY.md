# Security

podcastificator runs a web UI on your computer that can rewrite your episodes, passes the filter chains of show formats to ffmpeg, and can install Ollama (with `sudo dnf` or Ollama's install script) and run its own `ollama serve`. A flaw in it can let a web page, another user of the machine or a shared format file read or change your files. Please report one privately.

## Reporting a vulnerability

Use GitHub's [private vulnerability reporting](https://github.com/marcosfariasdevops/podcastificator/security/advisories/new) (the repository's Security tab, "Report a vulnerability"). Do not open a public issue or pull request for it.

Say what an attacker can do, on which commit, and how to reproduce it. The fix and the advisory are published together, and you are credited unless you ask not to be. Expect an answer within a week; this is a one-person project, so a fix takes as long as its size asks for, and the advisory says when one is out.

These are in scope:
- the web UI (`podcastificator web` and `podcastificator edit`): it listens on 127.0.0.1 only and refuses requests that name another host (DNS rebinding) or come from another origin. A way for a web page, or a process of another user, to read or change episodes, formats or `edit.md` through it;
- paths: a project name, a file name, an upload or an `edit.md` that makes podcastificator read, write or delete outside the episode's folder and `formats/` (the one other thing the web UI deletes is a Whisper model's folder in the Hugging Face cache, by a name from `whispermodels.MODELS`: `POST /api/whisper-models/remove`);
- settings and the folder picker (`settings.py`, `portal.py`): the episodes folder set through `PUT /api/settings` or the portal's chooser. The Ollama instance (`ollama`) is kept there too, and it is where transcripts go: a way for a web page or another process to point it at an instance the user did not choose sends transcripts to a host they did not pick, like the cloud case below, and a way to write `ollama_pulled` (the app's own record of what it may remove, refused by `PUT /api/settings`) makes the app delete a model it did not pull. A way for a web page or another process to point the episodes folder at a folder the user did not choose, or, in the Flatpak, to reach a folder beyond `Music/Podcastificator` and the ones picked through the portal;
- AI provider keys (`aiprovider.py`): an API key in `ai.yaml` or the environment that is readable by other users, written to a log, or sent anywhere but the chosen provider, and transcripts sent to a cloud provider the user did not pick;
- show formats and `episode.yaml`: a file that makes podcastificator run a program, or makes ffmpeg read or write files beyond the episode's audio;
- the local AI setup (`localai.py`): the setup doing more than install Ollama (only for the app's own instance) and pull the model, removing a model it did not pull or one on an instance it did not pull it into, or the `ollama serve` it starts answering beyond localhost.

A flaw in ffmpeg, faster-whisper or Ollama goes to that project.

## Supported versions

The project is before 1.0: security fixes go to `dev`, then `main`, and ship in a new [release](https://github.com/marcosfariasdevops/podcastificator/releases). Only the latest release gets them.
