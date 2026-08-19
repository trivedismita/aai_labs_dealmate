#!/usr/bin/env bash
#
# Lets deploy-prod.yml assume an AWS role from GitHub Actions without any
# long-lived access key, and — the part that actually caused an outage-shaped
# problem — pins the trust policy to the subject claim this enterprise really
# issues.
#
# Every public example writes the subject as `repo:<org>/<repo>:*`. This
# enterprise appends numeric org and repo IDs:
#
#   repo:metainternal-aai@276698425/aai-labs-dealmate@1318746682:ref:refs/heads/main
#
# `repo:metainternal-aai/*:*` does not match that — the character after the org
# name is `@`, not `/`. The failure mode is nasty because nothing looks broken:
# the provider exists, the role exists, the policies are attached, and the
# workflow is syntactically fine. Every run just fails AccessDenied on
# sts:AssumeRoleWithWebIdentity, and because a *failed* assume never populates
# it, `RoleLastUsed` stays empty and reads as "the workflow never ran."
#
# Between 2026-08-15 and 2026-08-19 that silently meant zero automated deploys;
# prod only moved when someone pushed images by hand.
#
#   ./infra/aws/05-github-oidc.sh
#
# Re-runnable. Verifies against CloudTrail at the end rather than trusting the
# IDs below, so a repo transfer or rename surfaces here instead of in a deploy.

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight

GH_ORG="${GH_ORG:-metainternal-aai}"
GH_ORG_ID="${GH_ORG_ID:-276698425}"
GH_REPO="${GH_REPO:-aai-labs-dealmate}"
GH_REPO_ID="${GH_REPO_ID:-1318746682}"

# Deploys come from main and nowhere else. workflow_dispatch on a branch will be
# denied by design: this role can write ECR, App Runner, ECS, CloudFront and S3,
# and a role that any branch can assume is a role any pull request can assume.
# Widen to ':*' only if you decide branch deploys are worth that.
GH_REF="${GH_REF:-ref:refs/heads/main}"

ROLE_NAME="${ROLE_NAME:-GitHubActionsDealmateDeploy}"
PROVIDER_HOST="token.actions.githubusercontent.com"
PROVIDER_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/${PROVIDER_HOST}"
SUBJECT="repo:${GH_ORG}@${GH_ORG_ID}/${GH_REPO}@${GH_REPO_ID}:${GH_REF}"

MANAGED_POLICIES="
arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryFullAccess
arn:aws:iam::aws:policy/AWSAppRunnerFullAccess
arn:aws:iam::aws:policy/AmazonECS_FullAccess
arn:aws:iam::aws:policy/CloudFrontFullAccess
arn:aws:iam::aws:policy/AmazonS3FullAccess
"

# --------------------------------------------------------------------------- #
# OIDC provider
# --------------------------------------------------------------------------- #
# No --thumbprint-list. IAM has verified this endpoint against its own trust
# store since 2023; a pinned thumbprint is one more thing that expires.

if aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER_ARN" >/dev/null 2>&1; then
  log "OIDC provider already present"
else
  log "creating OIDC provider $PROVIDER_HOST"
  aws iam create-open-id-connect-provider \
    --url "https://${PROVIDER_HOST}" \
    --client-id-list sts.amazonaws.com >/dev/null
fi

# --------------------------------------------------------------------------- #
# Role and trust policy
# --------------------------------------------------------------------------- #

TRUST_DOC="{
  \"Version\": \"2012-10-17\",
  \"Statement\": [{
    \"Effect\": \"Allow\",
    \"Principal\": {\"Federated\": \"${PROVIDER_ARN}\"},
    \"Action\": [\"sts:AssumeRoleWithWebIdentity\", \"sts:TagSession\"],
    \"Condition\": {
      \"StringEquals\": {\"${PROVIDER_HOST}:aud\": \"sts.amazonaws.com\"},
      \"StringLike\": {\"${PROVIDER_HOST}:sub\": \"${SUBJECT}\"}
    }
  }]
}"

if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  log "updating trust policy on $ROLE_NAME"
  aws iam update-assume-role-policy --role-name "$ROLE_NAME" --policy-document "$TRUST_DOC"
else
  log "creating role $ROLE_NAME"
  aws iam create-role --role-name "$ROLE_NAME" \
    --description "GitHub Actions deploy role for ${GH_ORG}/${GH_REPO} (main only)" \
    --assume-role-policy-document "$TRUST_DOC" >/dev/null
  log "waiting for role propagation"
  sleep 10
fi

for policy in $MANAGED_POLICIES; do
  aws iam attach-role-policy --role-name "$ROLE_NAME" --policy-arn "$policy"
  log "attached ${policy##*/}"
done

# --------------------------------------------------------------------------- #
# What the deploy needs on top of the managed policies
# --------------------------------------------------------------------------- #
# The five managed policies cover building and shipping images, and nothing
# either end of the deploy actually needs. Two gaps, both found only by running
# it:
#
# Migrations — finding the database, reading its secret's ARN, and handing the
# execution role to ECS. Without them the deploy authenticates, builds, pushes,
# then dies at `db_exists` in 02-run-migrations.sh claiming the instance does
# not exist, which is what an AccessDenied on rds:DescribeDBInstances looks like.
#
# App Runner — passing dealmateApprunnerEcrAccessRole. AWSAppRunnerFullAccess
# grants UpdateService but not the iam:PassRole that carrying an
# AuthenticationConfiguration requires. The old workflow never hit this because
# it omitted the access role entirely, which is the bug that would have broken
# the ECR pull; preserving it correctly is what makes the grant necessary.
#
# That statement carries no iam:PassedToService condition, unlike the ECS one
# just above it. App Runner does not populate the key on this call, so a
# condition on it can never be satisfied — the statement silently stops
# applying and the deploy fails with "no identity-based policy allows the
# iam:PassRole action" while the policy plainly appears to allow it. Note that
# simulate-principal-policy will happily report `allowed` if you hand it the
# key yourself; simulate this one WITHOUT --context-entries, the way the real
# caller sends it.
#
# Deliberately absent: iam:CreateRole, iam:AttachRolePolicy, iam:PutRolePolicy.
# A pipeline that can attach policies to roles can grant itself anything.
# 02-run-migrations.sh treats those as best-effort so CI proceeds without them.

log "granting deploy support permissions"
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name dealmate-deploy-support \
  --policy-document "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {\"Sid\": \"FindTheDatabase\",
     \"Effect\": \"Allow\",
     \"Action\": [\"rds:DescribeDBInstances\"],
     \"Resource\": \"*\"},
    {\"Sid\": \"ReadSecretMetadataNotItsValue\",
     \"Effect\": \"Allow\",
     \"Action\": [\"secretsmanager:DescribeSecret\"],
     \"Resource\": \"arn:aws:secretsmanager:${REGION}:${ACCOUNT}:secret:dealmate/*\"},
    {\"Sid\": \"InspectTheMigrateExecutionRole\",
     \"Effect\": \"Allow\",
     \"Action\": [\"iam:GetRole\"],
     \"Resource\": \"arn:aws:iam::${ACCOUNT}:role/dealmate-migrate-exec\"},
    {\"Sid\": \"PassItOnlyToEcsTasks\",
     \"Effect\": \"Allow\",
     \"Action\": [\"iam:PassRole\"],
     \"Resource\": \"arn:aws:iam::${ACCOUNT}:role/dealmate-migrate-exec\",
     \"Condition\": {\"StringEquals\": {\"iam:PassedToService\": \"ecs-tasks.amazonaws.com\"}}},
    {\"Sid\": \"PassEcrAccessRoleToAppRunner\",
     \"Effect\": \"Allow\",
     \"Action\": [\"iam:PassRole\"],
     \"Resource\": \"arn:aws:iam::${ACCOUNT}:role/dealmateApprunnerEcrAccessRole\"},
    {\"Sid\": \"MigrationTaskLogs\",
     \"Effect\": \"Allow\",
     \"Action\": [\"logs:PutRetentionPolicy\", \"logs:GetLogEvents\", \"logs:DescribeLogStreams\"],
     \"Resource\": [
       \"arn:aws:logs:${REGION}:${ACCOUNT}:log-group:/ecs/dealmate-migrate\",
       \"arn:aws:logs:${REGION}:${ACCOUNT}:log-group:/ecs/dealmate-migrate:log-stream:*\"
     ]}
  ]
}"

# --------------------------------------------------------------------------- #
# Verify against what GitHub actually sent
# --------------------------------------------------------------------------- #
# The IDs above are constants, and constants rot. CloudTrail records the real
# subject on every attempt, successful or not, so compare rather than assume.

log "checking the configured subject against CloudTrail"
OBSERVED="$(aws_ cloudtrail lookup-events \
  --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity \
  --max-results 1 --query 'Events[0].Username' --output text 2>/dev/null || true)"

if [ -z "$OBSERVED" ] || [ "$OBSERVED" = "None" ]; then
  warn "no AssumeRoleWithWebIdentity events in the last 90 days."
  warn "Push to main, then re-run this script to confirm the subject matches."
elif [ "$OBSERVED" = "$SUBJECT" ]; then
  log "subject matches the last real attempt"
else
  warn "configured subject does not match the last attempt GitHub made:"
  warn "  configured: $SUBJECT"
  warn "  observed:   $OBSERVED"
  warn "Re-run with GH_ORG_ID / GH_REPO_ID / GH_REF set from the observed value."
fi

cat <<EOF

Role ${ROLE_NAME} trusts:
  ${SUBJECT}

Deploys are restricted to main. A push to main now runs deploy-prod.yml end to
end; workflow_dispatch from any other branch is denied on purpose.
EOF
