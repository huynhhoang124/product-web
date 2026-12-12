#!/usr/bin/env bash
set -euo pipefail

checkout=${1:?GitOps checkout is required}
image=${2:?Image repository is required}
digest=${3:?Image digest is required}
sha=${4:?Source commit is required}
: "${GH_TOKEN:?Set GITOPS_PR_TOKEN in product-web}"
[[ "$image" =~ ^docker\.io/[a-z0-9_-]+/product-web$ ]]
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
repo=huynhhoang124/product-gitops
branch="promote/$sha"

cd "$checkout"
git config user.name ci-bot
git config user.email ci-bot@users.noreply.github.com

updated=false
for attempt in 1 2 3; do
  git fetch origin main
  git switch --detach FETCH_HEAD
  (cd overlays/staging && kustomize edit set image "product-web=$image:$sha")
  kustomize build overlays/staging >/dev/null
  git add overlays/staging/kustomization.yaml
  if git diff --cached --quiet; then
    updated=true
    break
  fi
  git commit -m "staging: product-web ${sha:0:7}"
  if git push origin HEAD:refs/heads/main; then
    updated=true
    break
  fi
  sleep 2
done
if [[ "$updated" != true ]]; then
  echo "Unable to update GitOps staging after three attempts." >&2
  exit 1
fi

existing=$(gh pr list -R "$repo" --head "$branch" --state all --limit 1 --json url --jq '.[0].url // empty')
if [[ -n "$existing" ]]; then
  printf 'Promotion PR: %s\n' "$existing"
  exit 0
fi

git fetch origin main
git switch --detach FETCH_HEAD
remote_branch=$(git ls-remote --heads origin "refs/heads/$branch")
if [[ -z "$remote_branch" ]]; then
  (cd overlays/production && kustomize edit set image "product-web=$image@$digest")
  kustomize build overlays/production >/dev/null
  git add overlays/production/kustomization.yaml
  if git diff --cached --quiet; then
    echo 'Production already references the requested digest.'
    exit 0
  fi
  git commit -m "production: promote product-web ${sha:0:7}"
  git push origin "HEAD:refs/heads/$branch"
else
  git fetch origin "refs/heads/$branch"
  git show FETCH_HEAD:overlays/production/kustomization.yaml | grep -F -- "$digest" >/dev/null
fi

gh pr create -R "$repo" --base main --head "$branch" \
  --title "Promote product-web ${sha:0:7}" --body "$(cat <<EOF
Source commit: \`$sha\`
Image: \`$image@$digest\`

Staging was updated to tag \`$sha\`. Before approving, confirm staging is
Healthy, /version reports this commit, and staging is running this digest.
EOF
)"
