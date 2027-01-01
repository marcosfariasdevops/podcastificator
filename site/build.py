"""Copy the static website into an isolated Pages artifact; no network or dependencies."""
from pathlib import Path
from shutil import copyfile, rmtree

SITE = Path(__file__).resolve().parent
DIST = SITE / "dist"
FILES = ("index.html", "pt-br/index.html", "style.css")


def build():
    if DIST.exists():
        rmtree(DIST)
    for name in FILES:
        target = DIST / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(SITE / name, target)
    assets = DIST / "assets"
    assets.mkdir()
    copyfile(SITE.parent / "src/podcastificator/app/icon.svg", assets / "icon.svg")
    (DIST / ".nojekyll").touch()


if __name__ == "__main__":
    build()
