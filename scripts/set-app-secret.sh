#!/bin/bash
# Give a new-app app a secret env var. The value goes over SSH into a cluster
# Secret; it is never written to git, disk on this Mac, or a command line.
#   printf %s "$value" | set-app-secret <app> <ENV_NAME>
#   set-app-secret <app> <ENV_NAME> --random
set -euo pipefail

die() { echo "error: $*" >&2; exit 1; }
[ $# -ge 2 ] || die "usage: set-app-secret <app> <ENV_NAME> [--random]   (value on stdin)"
app=$1 key=$2 mode=${3:-}
[[ $app =~ ^[a-z0-9-]+$ ]] || die "bad app name: $app"
[[ $key =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "bad env name: $key"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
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
g() { cap 120 git -c credential.helper= -c credential.helper='!gh auth git-credential' "$@"; }
g clone -q --depth 20 https://github.com/npty/k12-infra.git "$tmp/infra"
values=$tmp/infra/apps/$app/values.yaml
[ -f "$tmp/infra/apps/$app/auto.yaml" ] || die "$app was not made by new-app"

if [ "$mode" = --random ]; then
  value=$(openssl rand -hex 32)
else
  [ -z "$mode" ] || die "unknown option: $mode"
  [ ! -t 0 ] || die "pipe the value in; do not type it into a command"
  value=$(cat)
fi
[ -n "$value" ] || die "empty value"

secret=$app-env
printf %s "$value" | cap 90 ssh -o ConnectTimeout=10 k12 "set -euo pipefail
  umask 077; f=\$(mktemp); trap 'rm -f \$f' EXIT
  jq -Rs '{stringData: {\"$key\": .}}' > \$f
  K() { sudo -n k3s kubectl \"\$@\"; }
  K get namespace $app >/dev/null 2>&1 </dev/null || K create namespace $app </dev/null >/dev/null
  K -n $app get secret $secret >/dev/null 2>&1 </dev/null || K -n $app create secret generic $secret </dev/null >/dev/null
  K -n $app patch secret $secret --type merge --patch-file \$f </dev/null >/dev/null"

changed=$(python3 - "$values" "$key" "$secret" <<'EOF'
import pathlib, re, sys

path, key, secret = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = path.read_text()
if re.search(rf"^    - name: {re.escape(key)}\n      secretName: ", text, re.M):
    sys.exit(0)
entry = f"    - name: {key}\n      secretName: {secret}\n      key: {key}\n"
marker = "\n  secretEnv:\n"
if marker in text:
    text = text.replace(marker, marker + entry, 1)
else:
    text = text.replace("\n  resources:\n", "\n  secretEnv:\n" + entry + "  resources:\n", 1)
assert entry in text, "could not place secretEnv in values.yaml"
path.write_text(text)
print("changed")
EOF
)

if [ -n "$changed" ]; then
  cd "$tmp/infra"
  git commit -qam "$app: read $key from a cluster secret"
  g pull -q --rebase origin main
  g push -q origin main
  echo "ok: $key set; $app rolls out with it in a few minutes"
else
  # Same variable, new value: pods only read secrets at start.
  cap 60 ssh -n -o ConnectTimeout=10 k12 "sudo -n k3s kubectl -n $app rollout restart deploy/$app" >/dev/null
  echo "ok: $key updated; $app restarted"
fi
