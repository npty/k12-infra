# Onboarding a new app to the K12 rail

## One command

In the app's folder, with a production `Dockerfile`:

```bash
new-app --public --health /api/health   # drop --public for an internal app
```

`new-app --help` lists options; `--dry-run` shows the diff to this repo. It is safe to rerun. After it, `git push` to the app's `main` is the whole deploy.

Secrets (cluster Secret, never git):

```bash
set-app-secret <app> SESSION_KEY --random
printf %s "$value" | set-app-secret <app> API_KEY
```

Both scripts live in `scripts/`, linked into `~/.local/bin`.

## How it fits together

```text
app repo: push to main
  -> Actions .github/workflows/k12.yml pushes ghcr.io/<owner>/<repo>:<git sha>   (GITHUB_TOKEN only)
  -> ArgoCD Image Updater writes the sha to apps/<app>/.argocd-source-<app>.yaml here
  -> ArgoCD renders charts/web-app and rolls the pod
  -> https://<app>.npty.online (public apps)
```

| Piece | Where (set up once, for every app) |
| --- | --- |
| Application per app | `argocd/appsets/apps.yaml`: each `apps/*/auto.yaml` becomes one |
| Tag updates | `apps/argocd-image-updater/`; write deploy key in Secret `argocd/image-updater-git` |
| Image pulls | `/etc/rancher/k3s/registries.yaml` on K12; Image Updater reads the same token from Secret `argocd/ghcr-pull` |
| DNS | `*.npty.online` wildcard in `npty-org/infra` -> in-cluster tunnel |
| Routes | `apps/cloudflared/config.yaml`, one entry per public host; pushing rolls cloudflared |
| Monitoring | `apps/gatus/values.yaml` |

`apps/<app>/values.yaml` sets everything else under `web-app:` (see `charts/web-app/values.yaml`: `env`, `secretEnv`, `cronJobs`, `persistence`, `postgres`). Keep `image.tag: pending`: the recorded tag overrides it, and without a value the chart cannot render the first time.

## Verify, roll back, remove

- Live: `kubectl -n <app> get deploy <app> -o wide` shows the pushed sha.
- Stuck: CI run, then `.argocd-source-<app>.yaml`, then `kubectl -n argocd logs deploy/argocd-image-updater-controller`.
- Rollback: revert in the app repo and push. A tag edited here is overwritten by the newest image.
- Remove: delete `apps/<app>/`, its route and monitor, push, then `kubectl delete namespace <app>` (the ApplicationSet keeps resources on purpose).

## Apps off the rail

Only `vegapunk` still has `argocd/applications/vegapunk.yaml` and bumps `tag:` from its own CI with `K12_INFRA_TOKEN` (`set-k12-token <owner/repo>`), because its post-deploy gate reverts the tag it bumped. Do not copy that pattern for anything new.

Two behaviours to expect on the rail: a workflow-only commit can build an image identical to the running one (same build time), so nothing rolls out and that is correct; and `apps/<app>/values.yaml` keeps the old `tag:` as a base while `.argocd-source-<app>.yaml` holds the live one.

`selfHeal` reverts `kubectl edit`: change git, not the cluster.
