#!/bin/bash
# Copy K12_INFRA_TOKEN from 1Password into app repos' GitHub Actions secrets.
# The token is never printed, written to disk, or passed as a command argument.
{ set +xa; } 2>/dev/null # no tracing or auto-export, even under "bash -x"
set -euo pipefail

readonly SECRET=K12_INFRA_TOKEN
readonly TARGET=npty/k12-infra
readonly ACCOUNT=my.1password.com
# Personal vault > "GitHub  K12 Infra Token" > token. IDs survive renames.
readonly REF=op://kkzb7qoadmyephuicudqgljdry/gkspadxgdiomrtdjddsxz757iq/pruntaejjt6hxuuiio2gwgevam
readonly OP_TIMEOUT=${K12_OP_TIMEOUT:-90} # seconds, includes Touch ID approval
readonly GH_TIMEOUT=${K12_GH_TIMEOUT:-30}

unset GH_DEBUG DEBUG # no request logging around the token

usage() {
  cat <<'EOF'
usage: set-k12-token [--dry-run] <owner/repo>...

Sets the K12_INFRA_TOKEN Actions secret on each repo from 1Password.
  --dry-run  run every check, change nothing
Exit: 0 all repos done, 1 failure, 2 bad usage.
EOF
}
die() { echo "error: $*" >&2; exit 1; }
bad_usage() { echo "error: $*" >&2; usage >&2; exit 2; }

# with_timeout SECONDS CMD...: exit 124 on timeout (macOS has no timeout(1)).
with_timeout() {
  perl -e '
    my $secs = shift;
    my $pid = fork // die "fork: $!\n";
    if (!$pid) { exec @ARGV; exit 127 }
    $SIG{ALRM} = sub { kill "TERM", $pid; sleep 2; kill "KILL", $pid; exit 124 };
    alarm $secs;
    waitpid $pid, 0;
    exit($? & 127 ? 128 + ($? & 127) : $? >> 8);
  ' "$@"
}

# Prints when the secret was last updated, or nothing if it does not exist.
updated_at() {
  with_timeout "$GH_TIMEOUT" gh secret list -R "$1" --app actions \
    --json name,updatedAt --jq ".[] | select(.name == \"$SECRET\") | .updatedAt"
}

put_secret() { # repo [extra gh flags]
  local repo=$1
  shift
  printf %s "$token" |
    with_timeout "$GH_TIMEOUT" gh secret set "$SECRET" -R "$repo" --app actions "$@"
}

dry_run=0
repos=()
for arg in "$@"; do
  case $arg in
    --dry-run) dry_run=1 ;;
    -h | --help) usage; exit 0 ;;
    -*) bad_usage "unknown option: $arg" ;;
    *)
      [[ $arg =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]] || bad_usage "not owner/repo: $arg"
      repos+=("$arg")
      ;;
  esac
done
[ ${#repos[@]} -gt 0 ] || bad_usage "no repo given"

for cmd in op gh perl; do
  command -v "$cmd" >/dev/null || die "$cmd not found (brew install 1password-cli gh)"
done

# 1. Check every repo before touching any of them.
before=()
for repo in "${repos[@]}"; do
  at=$(updated_at "$repo") ||
    die "cannot manage secrets on $repo (check the name and 'gh auth status'). Nothing changed."
  before+=("$at")
done

# 2. Read the token once, and make sure it works before copying it anywhere.
rc=0
token=$(with_timeout "$OP_TIMEOUT" op read --account "$ACCOUNT" --no-newline "$REF") || rc=$?
[ "$rc" -ne 124 ] ||
  die "1Password timed out after ${OP_TIMEOUT}s. Unlock the app, approve the prompt, rerun. Nothing changed."
[ "$rc" -eq 0 ] ||
  die "1Password read failed. Unlock the app, approve the prompt, rerun. Nothing changed."
[[ $token =~ ^github_pat_[A-Za-z0-9_]+$ ]] ||
  die "1Password value is empty or not a fine-grained GitHub token. Nothing changed."
(
  export GH_TOKEN="$token"
  with_timeout "$GH_TIMEOUT" gh api "repos/$TARGET" --silent
) || die "could not verify the token against $TARGET (expired, revoked, or network). Nothing changed."

# 3. Write, then confirm GitHub recorded the change.
failed=0
i=0
for repo in "${repos[@]}"; do
  previous=${before[$i]}
  i=$((i + 1))
  if [ "$dry_run" -eq 1 ]; then
    if put_secret "$repo" --no-store >/dev/null; then
      echo "ok (dry run, nothing changed): $repo"
    else
      echo "FAILED (dry run): $repo" >&2
      failed=1
    fi
    continue
  fi

  if ! put_secret "$repo"; then
    echo "FAILED: $repo: could not set $SECRET" >&2
    failed=1
    continue
  fi
  after=
  for attempt in 1 2 3; do
    after=$(updated_at "$repo") || after=
    [ -n "$after" ] && [ "$after" != "$previous" ] && break
    after=
    [ "$attempt" -eq 3 ] || sleep 2
  done
  if [ -n "$after" ]; then
    echo "ok: $repo: $SECRET updated $after"
  else
    echo "FAILED: $repo: write sent but not confirmed, rerun" >&2
    failed=1
  fi
done
exit "$failed"
