#!/usr/bin/env bash
set -euo pipefail

repo=huynhhoang124/product-web
default_branch=$(gh repo view "$repo" --json defaultBranchRef --jq '.defaultBranchRef.name')
if [[ "$default_branch" != main ]]; then
  echo "Expected main as the default branch of $repo. Found: $default_branch" >&2
  exit 1
fi

ruleset_name=protect-main
ruleset_id=$(gh api --paginate "repos/$repo/rulesets" \
  --jq '.[] | select(.name == "protect-main" and .source_type == "Repository") | .id')
method=POST
endpoint="repos/$repo/rulesets"
if [[ -n "$ruleset_id" ]]; then
  method=PUT
  endpoint="$endpoint/$ruleset_id"
fi

gh api -X "$method" "$endpoint" --input - <<EOF
{
  "name": "$ruleset_name",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 1,
      "require_code_owner_review": true,
      "dismiss_stale_reviews_on_push": true,
      "require_last_push_approval": false,
      "required_review_thread_resolution": false
    }},
    {"type": "required_status_checks", "parameters": {
      "strict_required_status_checks_policy": true,
      "required_status_checks": [
        {"context": "test", "integration_id": 15368},
        {"context": "build-scan-push", "integration_id": 15368}
      ]
    }}
  ]
}
EOF
