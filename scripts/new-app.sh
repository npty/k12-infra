#!/bin/bash
# Put the app in the current folder on K12, end to end. Safe to rerun.
# After the first run, `git push` to main is the whole deploy.
set -euo pipefail

readonly INFRA=https://github.com/npty/k12-infra.git
readonly DOMAIN=npty.online
readonly WORKFLOW=k12.yml

usage() {
  cat <<EOF
usage: new-app [options]        run inside the app's folder (needs a Dockerfile)
  --name NAME    app, namespace and hostname (default: folder name)
  --port N       port the container listens on (default 3000)
  --health PATH  path that answers 200 when healthy (default /)
  --public       serve at https://NAME.$DOMAIN and monitor it
  --disk         1Gi persistent volume at /data
  --owner OWNER  GitHub owner when creating the repo (default npty)
  --dry-run      show the k12-infra diff, change nothing
EOF
}
die() { echo "error: $*" >&2; exit 1; }
say() { echo "==> $*"; }
# cap SECONDS CMD...: a laptop that sleeps leaves dead connections that hang forever.
cap() {
  perl -e '
    my $secs = shift;
    my $pid = fork // die "fork: $!\n";
    if (!$pid) { setpgrp; exec @ARGV; exit 127 }
    $SIG{ALRM} = sub { kill "TERM", -$pid; exit 124 };
    alarm $secs;
    waitpid $pid, 0;
    exit($? & 127 ? 128 + ($? & 127) : $? >> 8);
  ' "$@"
}
# GitHub over HTTPS with the gh login, even where the remote is SSH.
g() {
  cap 120 git -c credential.helper= -c credential.helper='!gh auth git-credential' \
    -c url.https://github.com/.insteadOf=git@github.com: \
    -c url.https://github.com/.insteadOf=ssh://git@github.com/ "$@"
}
# ssh may wait on a 1Password approval nobody will give: cap it, and let callers go on without.
k12() { cap "${K12_TIMEOUT:-25}" ssh -n -o ConnectTimeout=10 k12 "$@"; }

name=$(basename "$PWD" | tr 'A-Z_ ' 'a-z--')
port=3000 health=/ public=0 disk=0 owner=npty dry=0
args=("$@")
while [ $# -gt 0 ]; do
  case $1 in
    --name) name=$2; shift 2 ;;
    --port) port=$2; shift 2 ;;
    --health) health=$2; shift 2 ;;
    --owner) owner=$2; shift 2 ;;
    --public) public=1; shift ;;
    --disk) disk=1; shift ;;
    --dry-run) dry=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
done

if [ -z "${NEW_APP_AWAKE:-}" ] && command -v caffeinate >/dev/null; then
  NEW_APP_AWAKE=1 exec caffeinate -i "$0" "${args[@]+"${args[@]}"}"
fi

[[ $name =~ ^[a-z0-9]([a-z0-9-]{0,50}[a-z0-9])?$ ]] || die "bad app name '$name' (use --name)"
[[ $port =~ ^[0-9]+$ ]] || die "bad port: $port"
[[ $health == /* ]] || die "--health must start with /"
[ -f Dockerfile ] || die "no Dockerfile here"
for cmd in git gh python3 perl curl; do command -v "$cmd" >/dev/null || die "$cmd not found"; done
if [ -d .github/workflows ] && grep -rqs 'K12_INFRA_TOKEN' .github/workflows; then
  die "this repo bumps k12-infra from CI (old pattern); remove that step from the workflow and publish a sha tag only, not new-app"
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
g clone -q --depth 20 "$INFRA" "$tmp/infra"
[ ! -e "$tmp/infra/argocd/applications/$name.yaml" ] || die "'$name' already has a hand-written Application"

registered=0
if [ -d "$tmp/infra/apps/$name" ]; then
  [ -f "$tmp/infra/apps/$name/auto.yaml" ] || die "apps/$name exists and was not made by new-app"
  registered=1
else
  # Namespaces not created from apps/: taking one of these names would clobber it.
  case $name in
    argocd | cloudflared | data | default | gatus | monitoring | kube-*) die "'$name' is reserved; pick another --name" ;;
  esac
fi

have_ssh=0
k12 true >/dev/null 2>&1 && have_ssh=1
if [ $registered = 0 ] && [ $have_ssh = 1 ] && k12 "sudo -n k3s kubectl get namespace $name" >/dev/null 2>&1; then
  die "namespace '$name' already exists on K12; pick another --name"
fi

routed=0
grep -qF -- "- hostname: $name.$DOMAIN" "$tmp/infra/apps/cloudflared/config.yaml" && routed=1
if [ $public = 1 ] && [ $routed = 0 ]; then
  # A free name hits the tunnel's catch-all: 404 with an empty body.
  got=$(curl -s -m 15 -o "$tmp/body" -w '%{http_code}' "https://$name.$DOMAIN/" || true)
  [ "$got" = 404 ] && [ ! -s "$tmp/body" ] || die "$name.$DOMAIN is already in use (HTTP $got)"
fi

# --- app repo -----------------------------------------------------------------
if [ $dry = 0 ]; then
  [ -d .git ] || git init -q -b main
  [ "$(git symbolic-ref --short HEAD)" = main ] || die "switch to main first"
  leaks=$(git ls-files --others --cached --exclude-standard |
    grep -E '(^|/)(\.env(\..*)?|id_rsa|id_ed25519|.*\.pem|.*\.key)$' | grep -vE '\.(example|sample)$' || true)
  [ -z "$leaks" ] || die "secret-looking files are not gitignored:"$'\n'"$leaks"

  agents_dirty=0
  [ -z "$(git status --porcelain -- AGENTS.md 2>/dev/null)" ] || agents_dirty=1

  mkdir -p .github/workflows
  [ -f ".github/workflows/$WORKFLOW" ] || cat >".github/workflows/$WORKFLOW" <<'EOF'
# Builds the image K12 runs. ArgoCD Image Updater (npty/k12-infra) picks up the
# new sha tag by itself, so this needs no secret beyond GITHUB_TOKEN.
name: Publish to K12
on:
  push:
    branches: [main]
  workflow_dispatch:
jobs:
  publish:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v4
      - name: Image name (GHCR needs lowercase)
        run: echo "IMAGE=ghcr.io/${GITHUB_REPOSITORY,,}" >> "$GITHUB_ENV"
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - uses: docker/setup-buildx-action@v3
      - uses: docker/build-push-action@v6
        with:
          context: .
          push: true
          platforms: linux/amd64
          tags: ${{ env.IMAGE }}:${{ github.sha }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
EOF

  new_agents=0
  if ! grep -qs 'Deploys to K12' AGENTS.md; then
    [ -f AGENTS.md ] || new_agents=1
    printf '\nDeploys to K12: push to `main` and the cluster rolls out the new image. Config: `apps/%s/` in `npty/k12-infra` (skill `deploy-k12`).\n' "$name" >>AGENTS.md
  fi

  if git remote get-url origin >/dev/null 2>&1; then
    git add ".github/workflows/$WORKFLOW"
    if [ $agents_dirty = 0 ] || [ $new_agents = 1 ]; then git add AGENTS.md; else echo "note: AGENTS.md had your edits; left uncommitted"; fi
    git diff --cached --quiet || git commit -qm "Deploy to K12"
    say "pushing"
    g push -q origin main
  else
    git add -A
    git diff --cached --quiet || git commit -qm "Initial commit"
    say "creating private repo $owner/$name"
    gh repo create "$owner/$name" --private >/dev/null
    git remote add origin "https://github.com/$owner/$name.git"
    git config credential.helper '!gh auth git-credential'
    g push -q -u origin main
  fi
fi

if git remote get-url origin >/dev/null 2>&1; then
  repo=$(git remote get-url origin | sed -E 's#^.*github\.com[:/]##; s#\.git$##')
else
  repo=$owner/$name
fi
image=ghcr.io/$(echo "$repo" | tr 'A-Z' 'a-z')

if [ $dry = 0 ]; then
  sha=$(git rev-parse HEAD)
  say "waiting for CI on ${sha:0:7}"
  run=
  for i in $(seq 1 30); do
    run=$(cap 30 gh run list -R "$repo" -w "$WORKFLOW" -c "$sha" -L 1 --json databaseId --jq '.[0].databaseId // empty' 2>/dev/null || true)
    [ -n "$run" ] && break
    [ "$i" != 10 ] || gh workflow run "$WORKFLOW" -R "$repo" >/dev/null 2>&1 || true
    sleep 5
  done
  [ -n "$run" ] || die "no CI run appeared for $sha"
  result=
  for _ in $(seq 1 180); do
    result=$(cap 30 gh run view "$run" -R "$repo" --json status,conclusion --jq 'select(.status == "completed") | .conclusion' 2>/dev/null || true)
    [ -n "$result" ] && break
    sleep 10
  done
  [ "$result" = success ] || die "CI ${result:-still running}: gh run view $run -R $repo --log-failed"
fi

# --- k12-infra ----------------------------------------------------------------
NAME=$name IMAGE=$image PORT_=$port HEALTH=$health PUBLIC=$public DISK=$disk ZONE=$DOMAIN \
  REGISTERED=$registered ROUTED=$routed python3 - "$tmp/infra" <<'EOF'
import os, pathlib, re, sys

root = pathlib.Path(sys.argv[1])
e = os.environ
name, image, port, health = e["NAME"], e["IMAGE"], e["PORT_"], e["HEALTH"]
public, host = e["PUBLIC"] == "1", f'{name}.{e["ZONE"]}'
app = root / "apps" / name

if e["REGISTERED"] == "0":
    app.mkdir(parents=True)
    (app / "Chart.yaml").write_text(f"""apiVersion: v2
name: {name}
type: application
version: 0.1.0
dependencies:
  - name: web-app
    version: 0.1.0
    repository: file://../../charts/web-app
""")
    disk = "  persistence:\n    enabled: true\n" if e["DISK"] == "1" else ""
    (app / "values.yaml").write_text(f"""# The deployed tag lives in .argocd-source-{name}.yaml, written by Image Updater.
# `pending` only lets the chart render before the first write.
web-app:
  image:
    repository: {image}
    tag: pending
    pullPolicy: IfNotPresent
  containerPort: {port}
  service:
    port: 80
    targetPort: {port}
  host: "{host if public else ''}"
  env:
    - name: HOSTNAME
      value: 0.0.0.0
    - name: PORT
      value: "{port}"
{disk}  resources:
    requests: {{ cpu: 50m, memory: 128Mi }}
    limits: {{ cpu: "1", memory: 512Mi }}
""")
    (app / "auto.yaml").write_text(f"image: {image}\n")

if public and e["ROUTED"] == "0":
    cfg = root / "apps/cloudflared/config.yaml"
    text = cfg.read_text()
    m = re.search(r"^- service: http_status:404", text, re.M)
    assert m, "catch-all rule not found in cloudflared config"
    route = f"- hostname: {host}\n  service: http://{name}.{name}.svc.cluster.local\n"
    cfg.write_text(text[: m.start()] + route + text[m.start() :])

    gatus = root / "apps/gatus/values.yaml"
    text = gatus.read_text()
    marker = "\n  endpoints:\n"
    assert text.count(marker) == 1, "endpoints list not found in gatus values"
    entry = f"""    - name: {name}
      group: k12-apps
      url: "https://{host}{health}"
      interval: 60s
      conditions:
        - "[STATUS] == 200"
        - "[CERTIFICATE_EXPIRATION] > 720h"
"""
    gatus.write_text(text.replace(marker, marker + entry))
EOF

cd "$tmp/infra"
git add -A
if [ $dry = 1 ]; then
  git diff --cached
  say "dry run: nothing changed"
  exit 0
fi
if ! git diff --cached --quiet; then
  say "registering in k12-infra"
  git commit -qm "$name: add to the K12 rail (new-app)"
  g pull -q --rebase origin main
  g push -q origin main
  [ $have_ssh = 0 ] || k12 'sudo -n k3s kubectl -n argocd annotate applicationset apps argocd.argoproj.io/application-set-refresh=true --overwrite' >/dev/null || true
fi

# --- verify -------------------------------------------------------------------
say "waiting for Image Updater to record ${sha:0:7} (a few minutes on the first deploy)"
recorded=0
for _ in $(seq 1 60); do
  g pull -q --rebase origin main || true # retried next round
  grep -qs "value: $sha" "apps/$name/.argocd-source-$name.yaml" && { recorded=1; break; }
  sleep 10
done
[ $recorded = 1 ] || die "k12-infra never got $sha: check the argocd-image-updater-controller logs"

rolled=0
if [ $have_ssh = 1 ]; then
  want=$image:$sha
  for _ in $(seq 1 60); do
    got=$(k12 "sudo -n k3s kubectl -n $name get deploy $name -o jsonpath='{.spec.template.spec.containers[0].image}'" 2>/dev/null || true)
    [ "$got" = "$want" ] && break
    sleep 10
  done
  if [ "$got" = "$want" ] && K12_TIMEOUT=200 k12 "sudo -n k3s kubectl -n $name rollout status deploy/$name --timeout=180s" >/dev/null; then
    rolled=1
  else
    k12 "sudo -n k3s kubectl -n argocd get app $name -o jsonpath='{.status.conditions}'; echo; sudo -n k3s kubectl -n $name get pods; sudo -n k3s kubectl -n $name logs deploy/$name --tail=30" || true
    die "K12 is not running $want"
  fi
fi

if [ $public = 1 ]; then
  url=https://$name.$DOMAIN$health code=
  for i in $(seq 1 60); do
    code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' "$url" || true)
    [ "$code" = 200 ] && break
    sleep 6
  done
  [ "$code" = 200 ] || die "$url answered $code"
  if [ $rolled = 1 ]; then say "live: $url"; else say "answering (version unknown): $url"; fi
else
  say "in the cluster: http://$name.$name.svc.cluster.local"
fi
[ $rolled = 1 ] || say "NOT CHECKED: no ssh to K12. ${sha:0:7} is recorded and usually rolls out within 3 minutes, but the old version may still be serving"
