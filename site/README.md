# Project website

The English page is `index.html`; the Brazilian Portuguese page is `pt-br/index.html`. Both use the same stylesheet. Keep both pages in sync when changing product descriptions.

Build and check locally:

```sh
python3 site/build.py
python3 site/check_site.py
python3 -m http.server 8000 --directory site/dist
```

The site uses the real application icon at build time and illustrates a text edit, rather than presenting a mockup as a screenshot. The native preview links point to the exact published RC; the stable link remains /releases/latest. Link to notes and documentation rather than guessing asset names. The deploy job checks that the RC and all expected assets are public before publishing the new pages. Do not describe features in development as published.

## GitHub Pages

In the repository, select **Settings → Pages → Build and deployment → Source → GitHub Actions**. The site workflow builds and checks pull requests without deployment, and also checks path changes on `dev` without publishing. It deploys from `main` on path changes or a manual run. Until Pages is enabled, the workflow builds without publishing. The `github-pages` environment must allow deployments from `main`.

The deployment URL for the repository is expected to be `https://marcosfariasdevops.github.io/podcastificator/`. Verify the URL in the deployment log before treating the site as live.
