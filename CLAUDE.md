# k12-infra

GitOps repo for the K12 k3s cluster. ArgoCD watches `main`; push here = deploy. See `README.md` and `docs/onboarding-a-new-app.md`.

## Never use `tag: latest`

- Avoid `image.tag: latest` at all cost, for every app, new or existing. Use an immutable git-sha tag with `pullPolicy: IfNotPresent`.
- **Why:** ArgoCD only redeploys when the manifest changes. With `latest` the manifest never changes, so a push builds an image but nothing rolls out. The pod keeps the old image until someone runs `kubectl rollout restart`. No ArgoCD Image Updater runs on the cluster. Found 2026-12-11: manga-reader served a 27-day-old image while ArgoCD showed Synced/Healthy.
- **How to apply:**
  - The app repo's `publish` job pushes `ghcr.io/<org>/<repo>:${GITHUB_SHA}`, then bumps `tag:` in `apps/<app>/values.yaml` using `K12_INFRA_TOKEN` (copy `npty-org/pmdr` `deploy.yml`).
  - Set the secret with `set-k12-token <owner/repo>`.
  - New apps: never commit `tag: latest`, not even for the first deploy. Use an existing sha.
  - Enforced: `charts/web-app` and `charts/vegapunk` have no default tag and fail to render on an empty tag or `latest`. Third-party images (e.g. bird-eyes `srh`, `cloudflared`) are pinned to a version too.
  - History: manga-reader, article-archive, rail-console and sentence-gym were migrated off `latest` on 2026-12-11; the undeployed `euro-sapporo-itinerary` stub (no image, no CI) was removed.
  - The shared `data` Postgres and Redis are hand-installed Helm releases (`helm -n data`, charts bitnamicharts/postgresql 18.12.4 and redis 28.3.1, no user values). Docker Hub `bitnami/*` has no versioned tags, so they are pinned by digest via `image.digest` (2026-12-11: postgres 18.6 `sha256:9ce7bd55…`, redis 8.10.2 `sha256:33dbb7a4…`). Bump with `helm upgrade --reuse-values --set image.digest=<new>` after a backup. Backups from the pin: `~/backups/data-ns-20261211/` on K12 and the Mac.
  - CI guard: `.github/workflows/check-no-latest.yml` runs `scripts/check-no-latest.sh` on every push and PR and fails on `tag: latest` or `image: …:latest` in `apps/`, `charts/` and `argocd/`. Run it locally before pushing.
  - Cluster audit (expect no output): list pod images ending in `:latest` or with no tag.
  - Do not fix a stale pod with `kubectl rollout restart`. Fix the CI bump instead.
