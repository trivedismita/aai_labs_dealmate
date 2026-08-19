#!/usr/bin/env bash
#
# Applies alembic migrations to the RDS instance created by 01-provision-rds.sh.
#
# Runs as a one-off Fargate task built from the backend image already in ECR,
# rather than from your laptop. The database is deliberately not publicly
# accessible, so a local `alembic upgrade head` cannot reach it — and the usual
# workaround, flipping PubliclyAccessible on for a few minutes, means the window
# where anything on the internet can reach an unmigrated database is however
# long your migration takes plus however long you forget to close it.
#
# The image already carries what is needed: alembic and psycopg2-binary are in
# backend/requirements.txt, and backend/Dockerfile copies backend/ (including
# alembic.ini and migrations/) and features/.
#
#   ./infra/aws/02-run-migrations.sh

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight
resolve_subnets

CLUSTER="${CLUSTER:-dealmate-ops}"
TASK_FAMILY="${TASK_FAMILY:-dealmate-migrate}"
EXEC_ROLE="${EXEC_ROLE:-dealmate-migrate-exec}"
LOG_GROUP="/ecs/${TASK_FAMILY}"
MIGRATE_SG_NAME="${MIGRATE_SG_NAME:-dealmate-migrate-sg}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
IMAGE="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${BACKEND_IMAGE_REPO}:${IMAGE_TAG}"

db_exists || die "$DB_ID does not exist. Run 01-provision-rds.sh first."

SECRET_ARN="$(aws_ secretsmanager describe-secret --secret-id "$SECRET_NAME" \
  --query ARN --output text 2>/dev/null)" || die "secret $SECRET_NAME not found"

aws_ ecr describe-images --repository-name "$BACKEND_IMAGE_REPO" \
  --image-ids imageTag="$IMAGE_TAG" >/dev/null 2>&1 \
  || die "no image $IMAGE. Push the backend image before migrating."

# --------------------------------------------------------------------------- #
# Cluster, log group, security group
# --------------------------------------------------------------------------- #

aws_ ecs describe-clusters --clusters "$CLUSTER" \
  --query 'clusters[?status==`ACTIVE`]' --output text | grep -q . \
  || { log "creating cluster $CLUSTER"; aws_ ecs create-cluster --cluster-name "$CLUSTER" >/dev/null; }

aws_ logs describe-log-groups --log-group-name-prefix "$LOG_GROUP" \
  --query "logGroups[?logGroupName=='$LOG_GROUP']" --output text | grep -q . \
  || { log "creating log group $LOG_GROUP"
       aws_ logs create-log-group --log-group-name "$LOG_GROUP"
       aws_ logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 30; }

if ! MIGRATE_SG_ID="$(aws_ ec2 describe-security-groups \
      --filters "Name=group-name,Values=$MIGRATE_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
      --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null)" \
   || [ "$MIGRATE_SG_ID" = "None" ]; then
  log "creating security group $MIGRATE_SG_NAME"
  MIGRATE_SG_ID="$(aws_ ec2 create-security-group --group-name "$MIGRATE_SG_NAME" \
    --description "Dealmate one-off migration tasks" --vpc-id "$VPC_ID" \
    --query GroupId --output text)"
fi

resolve_db_sg

# Source is the migrate task's group, not a CIDR: the rule stays correct when
# Fargate hands the task a different private IP on every run.
aws_ ec2 authorize-security-group-ingress --group-id "$DB_SG_ID" \
  --protocol tcp --port 5432 --source-group "$MIGRATE_SG_ID" >/dev/null 2>&1 \
  && log "allowed 5432 from $MIGRATE_SG_NAME" \
  || log "5432 from $MIGRATE_SG_NAME already allowed"

# --------------------------------------------------------------------------- #
# Execution role
# --------------------------------------------------------------------------- #
# Two grants: the managed ECS policy so the agent can pull from ECR and write
# logs, and one inline statement scoped to this single secret. Not a blanket
# secretsmanager:* — the whole point of moving the URL out of the workflow is
# that reading it is an auditable, narrow permission.

if ! aws iam get-role --role-name "$EXEC_ROLE" >/dev/null 2>&1; then
  log "creating IAM role $EXEC_ROLE"
  # Expected to fail in CI, which cannot write IAM by design. Say so plainly
  # rather than surfacing a bare AccessDenied from create-role.
  aws iam create-role --role-name "$EXEC_ROLE" --assume-role-policy-document '{
    "Version": "2012-10-17",
    "Statement": [{
      "Effect": "Allow",
      "Principal": {"Service": "ecs-tasks.amazonaws.com"},
      "Action": "sts:AssumeRole"
    }]
  }' >/dev/null 2>&1 \
    || die "$EXEC_ROLE does not exist and cannot be created with these credentials.
     Run this script once as an operator (SSO admin) to create it."
  aws iam attach-role-policy --role-name "$EXEC_ROLE" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
  log "waiting for role propagation"
  sleep 10
fi

# Tolerated rather than required, because the deploy role deliberately cannot
# write IAM. A pipeline that can create roles and attach policies to them can
# grant itself anything, which is a worse problem than the one it solves — so
# CI gets iam:GetRole and a PassRole scoped to this one role, and nothing more.
# An operator running this script has the permissions to repair the grant; CI
# just proceeds on the assumption that they already did.
aws iam put-role-policy --role-name "$EXEC_ROLE" --policy-name read-database-url \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [{
      \"Effect\": \"Allow\",
      \"Action\": \"secretsmanager:GetSecretValue\",
      \"Resource\": \"$SECRET_ARN\"
    }]
  }" 2>/dev/null \
  || warn "cannot write $EXEC_ROLE's inline policy; assuming it is already correct"

EXEC_ROLE_ARN="$(aws iam get-role --role-name "$EXEC_ROLE" --query 'Role.Arn' --output text)"

# --------------------------------------------------------------------------- #
# Task definition
# --------------------------------------------------------------------------- #
# `secrets`, not `environment`: the URL is fetched by the agent at start and
# never appears in the task definition, which is world-readable to anyone with
# ecs:DescribeTaskDefinition.

log "registering task definition $TASK_FAMILY"
TASK_DEF_ARN="$(aws_ ecs register-task-definition \
  --family "$TASK_FAMILY" \
  --requires-compatibilities FARGATE \
  --network-mode awsvpc \
  --cpu 256 --memory 512 \
  --execution-role-arn "$EXEC_ROLE_ARN" \
  --container-definitions "[{
    \"name\": \"migrate\",
    \"image\": \"$IMAGE\",
    \"essential\": true,
    \"command\": [\"alembic\", \"-c\", \"backend/alembic.ini\", \"upgrade\", \"head\"],
    \"secrets\": [{\"name\": \"DATABASE_URL\", \"valueFrom\": \"$SECRET_ARN\"}],
    \"logConfiguration\": {
      \"logDriver\": \"awslogs\",
      \"options\": {
        \"awslogs-group\": \"$LOG_GROUP\",
        \"awslogs-region\": \"$REGION\",
        \"awslogs-stream-prefix\": \"ecs\"
      }
    }
  }]" --query 'taskDefinition.taskDefinitionArn' --output text)"

# --------------------------------------------------------------------------- #
# Run it
# --------------------------------------------------------------------------- #
# A Fargate task needs a route to ECR, S3 (layers), CloudWatch Logs and Secrets
# Manager. Three topologies, and picking the wrong one fails at image pull with
# a CannotPullContainerError that reads like a permissions problem:
#
#   public subnets + IGW  -> assignPublicIp=ENABLED
#   private subnets + NAT -> DISABLED
#   no egress at all      -> DISABLED, and interface endpoints must exist
#
# dealmate-vpc is the third case: SCP p-u7m871v6 blocks Internet Gateway
# creation account-wide, so there is no IGW to assign a public IP from and
# ENABLED simply fails. Detect rather than assume — this is the setting most
# likely to be wrong when the script is reused in another account.

if [ -z "${ASSIGN_PUBLIC_IP:-}" ]; then
  if aws_ ec2 describe-internet-gateways \
       --filters "Name=attachment.vpc-id,Values=$VPC_ID" \
       --query 'InternetGateways[0].InternetGatewayId' --output text 2>/dev/null | grep -q '^igw-'; then
    ASSIGN_PUBLIC_IP=ENABLED
  else
    ASSIGN_PUBLIC_IP=DISABLED
  fi
fi
log "assignPublicIp=$ASSIGN_PUBLIC_IP"

# With no IGW the interface endpoints are the only path off the task, so the
# task's group has to be allowed to talk to them on 443. Skipped when the
# migrate group *is* the endpoint group, which is already self-referencing.
if [ "$ASSIGN_PUBLIC_IP" = "DISABLED" ]; then
  for esg in $(aws_ ec2 describe-vpc-endpoints \
      --filters "Name=vpc-id,Values=$VPC_ID" \
      --query 'VpcEndpoints[?VpcEndpointType==`Interface`].Groups[].GroupId' \
      --output text | tr '\t' '\n' | sort -u); do
    [ "$esg" = "$MIGRATE_SG_ID" ] && continue
    aws_ ec2 authorize-security-group-ingress --group-id "$esg" \
      --protocol tcp --port 443 --source-group "$MIGRATE_SG_ID" >/dev/null 2>&1 \
      && log "allowed 443 to endpoint group $esg" \
      || log "443 to endpoint group $esg already allowed"
  done
fi

SUBNET_CSV="$(printf '%s' "$SUBNET_IDS" | tr ' ' ',' | sed 's/,$//')"

log "running migration task"
TASK_ARN="$(aws_ ecs run-task --cluster "$CLUSTER" --launch-type FARGATE \
  --task-definition "$TASK_DEF_ARN" \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET_CSV],securityGroups=[$MIGRATE_SG_ID],assignPublicIp=$ASSIGN_PUBLIC_IP}" \
  --query 'tasks[0].taskArn' --output text)"
if [ -z "$TASK_ARN" ] || [ "$TASK_ARN" = "None" ]; then
  die "run-task returned no task — check the ECS service quota and subnet capacity"
fi

log "waiting for $TASK_ARN"
aws_ ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"

EXIT_CODE="$(aws_ ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query 'tasks[0].containers[0].exitCode' --output text)"
REASON="$(aws_ ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query 'tasks[0].stoppedReason' --output text)"

log "task output:"
aws_ logs get-log-events --log-group-name "$LOG_GROUP" \
  --log-stream-name "ecs/migrate/${TASK_ARN##*/}" \
  --query 'events[].message' --output text 2>/dev/null | sed 's/^/    /' || true

[ "$EXIT_CODE" = "0" ] || die "migration exited $EXIT_CODE ($REASON)"

cat <<EOF

Schema applied to $DB_ID.

The database is now migrated but empty of deals. backend/scripts/seed_dev_data.py
seeds a demo corpus AND a demo@example.com / dealmate-demo account whose password
is hardcoded in the repo — do not run it against an instance you intend to treat
as production.

Next: ./infra/aws/03-wire-service.sh
EOF
