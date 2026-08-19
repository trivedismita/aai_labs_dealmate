# shellcheck shell=bash
#
# Shared configuration and helpers for the infra/aws scripts.
#
# Sourced, never executed. Every value here is overridable from the
# environment so a second environment (staging) is a matter of exporting a
# different DB_ID rather than editing the scripts.

set -euo pipefail

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

REGION="${AWS_REGION:-us-west-2}"

# Account 236087862727 is the one deploy-prod.yml targets. The scripts refuse to
# run against anything else unless EXPECTED_ACCOUNT is overridden, because the
# repo history contains two other account numbers (588710971691, and a "105 vs
# 106" correction in 1b8f11c) and picking the wrong one is silent until you go
# looking for an instance that was created somewhere else.
EXPECTED_ACCOUNT="${EXPECTED_ACCOUNT:-236087862727}"

DB_ID="${DB_ID:-dealmate-pg16}"
DB_NAME="${DB_NAME:-dealmate}"
DB_USER="${DB_USER:-dealmate}"

# db.t4g.micro, not the db.t3.medium in the unmerged HOSTING_AWS.md. That doc
# sized for "20 tables + vector 384 x3" but the vector columns carry no ANN
# index at MVP (see 0002_vector_columns.py: exact scan over ~200 rows) and the
# seeded corpus is 24 deals. t4g.micro is roughly a quarter the cost and can be
# resized in place later without a snapshot restore.
DB_CLASS="${DB_CLASS:-db.t4g.micro}"
DB_STORAGE="${DB_STORAGE:-20}"

DB_SG_NAME="${DB_SG_NAME:-dealmate-db-sg}"
DB_SUBNET_GROUP="${DB_SUBNET_GROUP:-dealmate-db-subnets}"

# The application reads DATABASE_URL and nothing else (backend/app/core/config.py).
# One secret holding the whole URL keeps the service configuration to a single
# entry rather than five that have to be reassembled correctly at runtime.
SECRET_NAME="${SECRET_NAME:-dealmate/database_url}"

#: Shared secret for the §6.8 internal jobs. Separate from the connection
#: string so the two rotate and are granted independently — a job runner needs
#: one and not the other.
INTERNAL_SECRET_NAME="${INTERNAL_SECRET_NAME:-dealmate/internal_api_token}"

BACKEND_IMAGE_REPO="${BACKEND_IMAGE_REPO:-dealmate-backend}"
APPRUNNER_SERVICE="${APPRUNNER_SERVICE:-dealmate-api}"

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

log()  { printf '\033[1;34m==>\033[0m %s\n' "$*" >&2; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }

aws_() { aws --region "$REGION" "$@"; }

need() { command -v "$1" >/dev/null 2>&1 || die "$1 is required but not on PATH"; }

preflight() {
  need aws
  need jq

  local account
  account="$(aws_ sts get-caller-identity --query Account --output text 2>/dev/null)" \
    || die "no AWS credentials. Run 'aws sso login' (or export keys) and retry."

  if [ "$account" != "$EXPECTED_ACCOUNT" ]; then
    die "authenticated as account $account, expected $EXPECTED_ACCOUNT.
     Set EXPECTED_ACCOUNT=$account to override if this is deliberate."
  fi
  ACCOUNT="$account"
  log "account $ACCOUNT, region $REGION"
}

# Latest 16.x. Sorted with sort -V, not lexically: '16.9' sorts above '16.10'
# as a string, which would pin you to an older minor every time AWS ships a
# double-digit patch.
latest_pg16() {
  aws_ rds describe-db-engine-versions --engine postgres \
    --query "DBEngineVersions[?starts_with(EngineVersion,'16.')].EngineVersion" \
    --output text | tr '\t' '\n' | sort -V | tail -1
}

db_exists() {
  aws_ rds describe-db-instances --db-instance-identifier "$DB_ID" >/dev/null 2>&1
}

db_endpoint() {
  aws_ rds describe-db-instances --db-instance-identifier "$DB_ID" \
    --query 'DBInstances[0].Endpoint.Address' --output text
}

# The VPC everything lands in. Prefers the dedicated dealmate-vpc, then the
# account's default VPC, because this account has no default VPC at all — SCP
# p-u7m871v6 blocks Internet Gateway creation, and the VPC that exists was
# created by hand. Looking only for the default one fails before doing any work.
VPC_NAME="${VPC_NAME:-dealmate-vpc}"

resolve_vpc() {
  if [ -n "${VPC_ID:-}" ]; then
    log "using VPC_ID=$VPC_ID from the environment"
    return
  fi
  VPC_ID="$(aws_ ec2 describe-vpcs --filters "Name=tag:Name,Values=$VPC_NAME" \
    --query 'Vpcs[0].VpcId' --output text 2>/dev/null || true)"
  if [ -n "$VPC_ID" ] && [ "$VPC_ID" != "None" ]; then
    log "using $VPC_NAME $VPC_ID"
    return
  fi
  VPC_ID="$(aws_ ec2 describe-vpcs --filters Name=isDefault,Values=true \
    --query 'Vpcs[0].VpcId' --output text)"
  if [ -z "$VPC_ID" ] || [ "$VPC_ID" = "None" ]; then
    die "no VPC tagged $VPC_NAME and no default VPC in $REGION. Export VPC_ID=vpc-... explicitly."
  fi
  log "using default VPC $VPC_ID"
}

# The group actually attached to the running instance, rather than one looked up
# by name: 01-provision-rds.sh creates dealmate-db-sg, but the instance in this
# account sits behind dealmate-ecs-sg. Trusting the name grants ingress on a
# group nothing is using and the migration then times out against the database.
resolve_db_sg() {
  DB_SG_ID="$(aws_ rds describe-db-instances --db-instance-identifier "$DB_ID" \
    --query 'DBInstances[0].VpcSecurityGroups[0].VpcSecurityGroupId' --output text 2>/dev/null || true)"
  if [ -z "$DB_SG_ID" ] || [ "$DB_SG_ID" = "None" ]; then
    DB_SG_ID="$(aws_ ec2 describe-security-groups \
      --filters "Name=group-name,Values=$DB_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
      --query 'SecurityGroups[0].GroupId' --output text)"
  fi
  [ -n "$DB_SG_ID" ] && [ "$DB_SG_ID" != "None" ] || die "cannot resolve the database security group"
  log "database security group $DB_SG_ID"
}

# A DB subnet group needs subnets in at least two availability zones, so this
# takes one subnet per AZ rather than every subnet it finds.
resolve_subnets() {
  resolve_vpc
  SUBNET_IDS="$(aws_ ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC_ID" \
    --query 'Subnets[].[AvailabilityZone,SubnetId]' --output text \
    | sort -u -k1,1 | awk '{print $2}' | tr '\n' ' ')"
  local count
  count="$(printf '%s' "$SUBNET_IDS" | wc -w)"
  [ "$count" -ge 2 ] || die "found $count subnet(s) in $VPC_ID; RDS needs two AZs."
  log "subnets: $SUBNET_IDS"
}
