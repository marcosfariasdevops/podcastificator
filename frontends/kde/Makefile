PREFIX ?= /usr/local
CARGO ?= cargo

.PHONY: build install
build:
	$(CARGO) build --locked --release

install: build
	install -Dm755 target/release/podcastificator-kde "$(DESTDIR)$(PREFIX)/bin/podcastificator-kde"
	install -Dm644 data/dev.marcosfarias.Podcastificator.Kde.desktop "$(DESTDIR)$(PREFIX)/share/applications/dev.marcosfarias.Podcastificator.Kde.desktop"
	install -Dm644 ../../src/podcastificator/app/icon.svg "$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/dev.marcosfarias.Podcastificator.Kde.svg"
