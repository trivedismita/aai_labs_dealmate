#!/usr/bin/env bash
#
# Creates the managed Postgres the application runs against, and writes its
# connection string to Secrets Manager as $SECRET_NAME.
#
# Idempotent: every step checks for the resource first, so re-running after a
# failure resumes rather than erroring. Creates nothing outside the VPC it
# resolves and never opens the database to the internet.
#
#   ./infra/aws/01-provision-rds.sh
#
# Roughly 6-10 minutes, almost all of it waiting for the instance to come up.

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight
resolve_subnets

# --------------------------------------------------------------------------- #
# Security group — created empty
# --------------------------------------------------------------------------- #
# No ingress rule here on purpose. 03-wire-service.sh adds exactly one, sourced
# from the application's security group rather than a CIDR, so the database is
# reachable from the service and from nothing else. An 0.0.0.0/0 rule on 5432 is
# the single most common way a hackathon database ends up enumerated.

if ! DB_SG_ID="$(aws_ ec2 describe-security-groups \
      --filters "Name=group-name,Values=$DB_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
      --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null)" \
   || [ "$DB_SG_ID" = "None" ]; then
  log "creating security group $DB_SG_NAME"
  DB_SG_ID="$(aws_ ec2 create-security-group \
    --group-name "$DB_SG_NAME" \
    --description "Dealmate Postgres — ingress added per-consumer, never by CIDR" \
    --vpc-id "$VPC_ID" --query GroupId --output text)"
else
  log "security group $DB_SG_NAME exists ($DB_SG_ID)"
fi

# --------------------------------------------------------------------------- #
# Subnet group
# --------------------------------------------------------------------------- #

if ! aws_ rds describe-db-subnet-groups --db-subnet-group-name "$DB_SUBNET_GROUP" >/dev/null 2>&1; then
  log "creating DB subnet group $DB_SUBNET_GROUP"
  # SUBNET_IDS is a deliberate word-split list, not one argument.
  # shellcheck disable=SC2086
  aws_ rds create-db-subnet-group \
    --db-subnet-group-name "$DB_SUBNET_GROUP" \
    --db-subnet-group-description "Dealmate Postgres subnets" \
    --subnet-ids $SUBNET_IDS >/dev/null
else
  log "DB subnet group $DB_SUBNET_GROUP exists"
fi

# --------------------------------------------------------------------------- #
# The instance
# --------------------------------------------------------------------------- #
# No custom parameter group. HOSTING_AWS.md on the unmerged docs branch sets
# shared_preload_libraries=vector and reboots for it — pgvector does not need
# that. It is a plain relocatable extension; 0002_vector_columns.py does
# CREATE EXTENSION IF NOT EXISTS vector and that is the whole requirement.
# citext and pgcrypto (0001_initial_schema.py:47-48) are likewise stock on RDS
# Postgres 16 and creatable by the master user, which holds rds_superuser.

if db_exists; then
  log "instance $DB_ID already exists — skipping creation"
else
  ENGINE_VERSION="${DB_ENGINE_VERSION:-$(latest_pg16)}"
  [ -n "$ENGINE_VERSION" ] || die "could not resolve a Postgres 16 engine version"
  log "creating $DB_ID — postgres $ENGINE_VERSION, $DB_CLASS, ${DB_STORAGE}GB gp3"

  # --manage-master-user-password puts the password in a Secrets Manager secret
  # that RDS owns and rotates. The alternative, --master-user-password, means
  # the password exists in your shell history and in this script's argv.
  aws_ rds create-db-instance \
    --db-instance-identifier "$DB_ID" \
    --db-instance-class "$DB_CLASS" \
    --engine postgres \
    --engine-version "$ENGINE_VERSION" \
    --allocated-storage "$DB_STORAGE" \
    --storage-type gp3 \
    --storage-encrypted \
    --db-name "$DB_NAME" \
    --master-username "$DB_USER" \
    --manage-master-user-password \
    --db-subnet-group-name "$DB_SUBNET_GROUP" \
    --vpc-security-group-ids "$DB_SG_ID" \
    --no-publicly-accessible \
    --backup-retention-period 7 \
    --copy-tags-to-snapshot \
    --deletion-protection \
    --tags Key=app,Value=dealmate Key=managed-by,Value=infra/aws >/dev/null

  log "waiting for $DB_ID to become available (this is the slow part)"
  aws_ rds wait db-instance-available --db-instance-identifier "$DB_ID"
fi

ENDPOINT="$(db_endpoint)"
log "endpoint: $ENDPOINT"

# --------------------------------------------------------------------------- #
# Connection string secret
# --------------------------------------------------------------------------- #
# sslmode=require is not decorative. Without it libpq will happily fall back to
# an unencrypted connection, and the session cookie hashes and argon2 password
# hashes in this schema are exactly what you do not want on the wire in clear.

MASTER_SECRET_ARN="$(aws_ rds describe-db-instances --db-instance-identifier "$DB_ID" \
  --query 'DBInstances[0].MasterUserSecret.SecretArn' --output text)"
[ "$MASTER_SECRET_ARN" != "None" ] || die "no managed master secret on $DB_ID"

DB_PASSWORD="$(aws_ secretsmanager get-secret-value --secret-id "$MASTER_SECRET_ARN" \
  --query SecretString --output text | jq -r .password)"
[ -n "$DB_PASSWORD" ] && [ "$DB_PASSWORD" != "null" ] || die "could not read the master password"

# URL-encode the password: RDS-generated passwords contain characters that are
# reserved in a URI userinfo field, and an unencoded one silently truncates the
# host and produces a baffling "could not translate host name" at runtime.
DB_PASSWORD_ENC="$(printf '%s' "$DB_PASSWORD" | jq -sRr @uri)"
DATABASE_URL="postgresql://${DB_USER}:${DB_PASSWORD_ENC}@${ENDPOINT}:5432/${DB_NAME}?sslmode=require"

if aws_ secretsmanager describe-secret --secret-id "$SECRET_NAME" >/dev/null 2>&1; then
  log "updating secret $SECRET_NAME"
  aws_ secretsmanager put-secret-value --secret-id "$SECRET_NAME" \
    --secret-string "$DATABASE_URL" >/dev/null
else
  log "creating secret $SECRET_NAME"
  aws_ secretsmanager create-secret --name "$SECRET_NAME" \
    --description "Dealmate DATABASE_URL — consumed by backend/app/core/config.py" \
    --secret-string "$DATABASE_URL" >/dev/null
fi

SECRET_ARN="$(aws_ secretsmanager describe-secret --secret-id "$SECRET_NAME" \
  --query ARN --output text)"

unset DB_PASSWORD DB_PASSWORD_ENC DATABASE_URL

cat <<EOF

Provisioned.

  instance   $DB_ID  ($DB_CLASS, private, encrypted, 7-day backups)
  endpoint   $ENDPOINT
  security   $DB_SG_ID  (no ingress yet — 03-wire-service.sh adds one)
  secret     $SECRET_ARN

The connection string was printed nowhere; read it with
  aws secretsmanager get-secret-value --secret-id $SECRET_NAME --query SecretString --output text

Next: ./infra/aws/02-run-migrations.sh
EOF
