# Project website

The English page is `index.html`; the Brazilian Portuguese page is `pt-br/index.html`. Both use the same stylesheet. Keep both pages in sync when changing product descriptions.

Build and check locally:

```sh
python3 site/build.py
python3 site/check_site.py
python3 -m http.server 8000 --directory site/dist
```

The site uses the real application icon at build time and illustrates a text edit, rather than presenting a mockup as a screenshot. Download links point to the latest published release; link to its notes and documentation rather than guessing asset names. Do not describe features in development as published.

## GitHub Pages

In the repository, select **Settings → Pages → Build and deployment → Source → GitHub Actions**. The site workflow builds and checks pull requests without deployment, and deploys from `dev` on path changes or a manual run. Enable Pages before merging the site PR for the first deployment. Until Pages is enabled, the workflow builds without publishing. If enabled after that merge, a subsequent change under site/ on dev triggers deployment; a manual run is available once the workflow is on the default branch. The github-pages environment must allow deployments from dev.

The deployment URL for the repository is expected to be `https://marcosfariasdevops.github.io/podcastificator/`. Verify the URL in the deployment log before treating the site as live.
