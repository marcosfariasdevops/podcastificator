#!/bin/sh
# flatpak run io.github.marcosfariasdevops.Podcastificator: the app window. The CLI is there too: flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator --help
exec podcastificator app "$@"
