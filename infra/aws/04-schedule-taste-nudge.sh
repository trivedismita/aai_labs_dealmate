#!/usr/bin/env bash
#
# Schedules the §F5 behavioural nudge — the job that makes a user's own saves
# and votes reach their own ranking.
#
# Without this the loop is open: `POST /v1/events` records what a user engaged
# with, `recompute.py` knows how to fold it into their taste vector, and nothing
# connects the two. The feed then personalises on onboarding answers alone,
# forever.
#
# EventBridge Scheduler → ECS RunTask, reusing the task definition family and
# execution role that 02-run-migrations.sh already created. Runs the script
# directly against the database rather than calling the internal endpoint, so
# the schedule needs no network path to the service and no copy of the token.
#
#   ./infra/aws/04-schedule-taste-nudge.sh
#
# Idempotent. Re-run to change the cadence.

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight
resolve_subnets

CLUSTER="${CLUSTER:-dealmate-ops}"
TASK_FAMILY="${TASK_FAMILY:-dealmate-taste-nudge}"
EXEC_ROLE="${EXEC_ROLE:-dealmate-migrate-exec}"
SCHEDULER_ROLE="${SCHEDULER_ROLE:-dealmate-scheduler-invoke}"
SCHEDULE_NAME="${SCHEDULE_NAME:-dealmate-taste-nudge}"
LOG_GROUP="/ecs/${TASK_FAMILY}"
MIGRATE_SG_NAME="${MIGRATE_SG_NAME:-dealmate-migrate-sg}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
IMAGE="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${BACKEND_IMAGE_REPO}:${IMAGE_TAG}"

# Hourly, not the nightly 02:00 this originally used. The job is incremental —
# it selects only profiles with engagement newer than their own watermark, so a
# quiet hour costs one indexed query — and the interval is a latency floor on
# two things users feel directly: how long a new user waits before their saves
# start shaping their feed, and how long two people who both skipped onboarding
# stay invisible to each other, since neighbours are only findable once they
# have a profile. A day of that is a bad first session.
SCHEDULE_EXPRESSION="${SCHEDULE_EXPRESSION:-rate(1 hour)}"

db_exists || die "$DB_ID does not exist. Run 01-provision-rds.sh first."
SECRET_ARN="$(aws_ secretsmanager describe-secret --secret-id "$SECRET_NAME" \
  --query ARN --output text 2>/dev/null)" || die "secret $SECRET_NAME not found"
EXEC_ROLE_ARN="$(aws iam get-role --role-name "$EXEC_ROLE" --query 'Role.Arn' --output text 2>/dev/null)" \
  || die "$EXEC_ROLE not found. Run 02-run-migrations.sh first — it creates the role."

MIGRATE_SG_ID="$(aws_ ec2 describe-security-groups \
  --filters "Name=group-name,Values=$MIGRATE_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text)"
[ "$MIGRATE_SG_ID" != "None" ] || die "$MIGRATE_SG_NAME not found. Run 02-run-migrations.sh first."

aws_ logs describe-log-groups --log-group-name-prefix "$LOG_GROUP" \
  --query "logGroups[?logGroupName=='$LOG_GROUP']" --output text | grep -q . \
  || { log "creating log group $LOG_GROUP"
       aws_ logs create-log-group --log-group-name "$LOG_GROUP"
       aws_ logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days 30; }

# --------------------------------------------------------------------------- #
# Task definition
# --------------------------------------------------------------------------- #

log "registering task definition $TASK_FAMILY"
TASK_DEF_ARN="$(aws_ ecs register-task-definition \
  --family "$TASK_FAMILY" \
  --requires-compatibilities FARGATE \
  --network-mode awsvpc \
  --cpu 256 --memory 512 \
  --execution-role-arn "$EXEC_ROLE_ARN" \
  --container-definitions "[{
    \"name\": \"nudge\",
    \"image\": \"$IMAGE\",
    \"essential\": true,
    \"command\": [\"python\", \"backend/scripts/recompute_taste.py\"],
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
# Role EventBridge Scheduler assumes to start the task
# --------------------------------------------------------------------------- #

if ! SCHEDULER_ROLE_ARN="$(aws iam get-role --role-name "$SCHEDULER_ROLE" --query 'Role.Arn' --output text 2>/dev/null)"; then
  log "creating IAM role $SCHEDULER_ROLE"
  SCHEDULER_ROLE_ARN="$(aws iam create-role --role-name "$SCHEDULER_ROLE" \
    --assume-role-policy-document '{
      "Version": "2012-10-17",
      "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "scheduler.amazonaws.com"},
        "Action": "sts:AssumeRole"
      }]
    }' --query 'Role.Arn' --output text)"
  log "waiting for role propagation"
  sleep 10
fi

# ecs:RunTask plus the PassRole for the execution role it hands to the task.
# Scoped to this family rather than "*": a scheduler that can run any task
# definition in the account is a lateral-movement primitive.
aws iam put-role-policy --role-name "$SCHEDULER_ROLE" --policy-name run-nudge-task \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [
      {
        \"Effect\": \"Allow\",
        \"Action\": \"ecs:RunTask\",
        \"Resource\": \"arn:aws:ecs:${REGION}:${ACCOUNT}:task-definition/${TASK_FAMILY}:*\"
      },
      {
        \"Effect\": \"Allow\",
        \"Action\": \"iam:PassRole\",
        \"Resource\": \"$EXEC_ROLE_ARN\"
      }
    ]
  }"

# --------------------------------------------------------------------------- #
# The schedule
# --------------------------------------------------------------------------- #

SUBNET_JSON="$(printf '%s' "$SUBNET_IDS" | tr ' ' '\n' | sed '/^$/d' | jq -R . | jq -sc .)"
CLUSTER_ARN="$(aws_ ecs describe-clusters --clusters "$CLUSTER" \
  --query 'clusters[0].clusterArn' --output text)"

TARGET="$(jq -nc \
  --arg arn "$CLUSTER_ARN" --arg role "$SCHEDULER_ROLE_ARN" \
  --arg td "$TASK_DEF_ARN" --arg sg "$MIGRATE_SG_ID" --argjson subnets "$SUBNET_JSON" '{
    Arn: $arn,
    RoleArn: $role,
    EcsParameters: {
      TaskDefinitionArn: $td,
      LaunchType: "FARGATE",
      NetworkConfiguration: {
        AwsvpcConfiguration: {
          Subnets: $subnets,
          SecurityGroups: [$sg],
          AssignPublicIp: "ENABLED"
        }
      }
    },
    RetryPolicy: { MaximumRetryAttempts: 2 }
  }')"

# FlexibleTimeWindow lets AWS spread the start over 15 minutes. The job is
# idempotent — `last_nudged_at` is the watermark, so a run that starts late
# simply picks up whatever arrived meanwhile — and spreading avoids every
# schedule in the account firing on the same tick.
if aws_ scheduler get-schedule --name "$SCHEDULE_NAME" >/dev/null 2>&1; then
  log "updating schedule $SCHEDULE_NAME"
  ACTION=update-schedule
else
  log "creating schedule $SCHEDULE_NAME"
  ACTION=create-schedule
fi

aws_ scheduler "$ACTION" --name "$SCHEDULE_NAME" \
  --schedule-expression "$SCHEDULE_EXPRESSION" \
  --schedule-expression-timezone UTC \
  --flexible-time-window '{"Mode":"FLEXIBLE","MaximumWindowInMinutes":15}' \
  --target "$TARGET" >/dev/null

cat <<EOF

Scheduled.

  schedule   $SCHEDULE_NAME  ($SCHEDULE_EXPRESSION UTC, +/-15 min)
  task       $TASK_DEF_ARN
  logs       $LOG_GROUP

Run it once now, without waiting for the next hour:

  aws ecs run-task --cluster $CLUSTER --launch-type FARGATE \\
    --task-definition $TASK_FAMILY --region $REGION \\
    --network-configuration 'awsvpcConfiguration={subnets=[$(printf '%s' "$SUBNET_IDS" | tr ' ' ',' | sed 's/,$//')],securityGroups=[$MIGRATE_SG_ID],assignPublicIp=ENABLED}'

Expect "profiles examined: 0" on a quiet database — only profiles with a save
or vote newer than their own updated_at are recomputed.
EOF
