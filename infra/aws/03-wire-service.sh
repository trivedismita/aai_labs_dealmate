#!/usr/bin/env bash
#
# Points the running backend at the RDS instance by injecting DATABASE_URL from
# Secrets Manager, and opens 5432 from the service's security group only.
#
# Handles both hosting shapes, because the repo disagrees with itself about
# which one is live: deploy-prod.yml drives App Runner, its own log line asks
# "maybe ECS path?", and the deployed site answers with `server: envoy`. This
# script detects rather than assumes.
#
#   ./infra/aws/03-wire-service.sh

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight
resolve_subnets

APP_SG_NAME="${APP_SG_NAME:-dealmate-app-sg}"
CONNECTOR_NAME="${CONNECTOR_NAME:-dealmate-vpc-connector}"
INSTANCE_ROLE="${INSTANCE_ROLE:-dealmate-apprunner-instance}"

db_exists || die "$DB_ID does not exist. Run 01-provision-rds.sh first."
SECRET_ARN="$(aws_ secretsmanager describe-secret --secret-id "$SECRET_NAME" \
  --query ARN --output text 2>/dev/null)" || die "secret $SECRET_NAME not found"

# The §6.8 internal surface fails closed: with INTERNAL_API_TOKEN unset every
# /internal call is refused. That is the right default, and it also means a
# deployment that never sets it has quietly disabled its own jobs — so the
# token is generated here rather than left as a step someone remembers.
if ! INTERNAL_SECRET_ARN="$(aws_ secretsmanager describe-secret \
      --secret-id "$INTERNAL_SECRET_NAME" --query ARN --output text 2>/dev/null)"; then
  log "creating secret $INTERNAL_SECRET_NAME"
  INTERNAL_SECRET_ARN="$(aws_ secretsmanager create-secret \
    --name "$INTERNAL_SECRET_NAME" \
    --description "Dealmate INTERNAL_API_TOKEN — gates the §6.8 job endpoints" \
    --secret-string "$(openssl rand -hex 32)" --query ARN --output text)"
fi

DB_SG_ID="$(aws_ ec2 describe-security-groups \
  --filters "Name=group-name,Values=$DB_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text)"

ensure_app_sg() {
  if ! APP_SG_ID="$(aws_ ec2 describe-security-groups \
        --filters "Name=group-name,Values=$APP_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
        --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null)" \
     || [ "$APP_SG_ID" = "None" ]; then
    log "creating security group $APP_SG_NAME"
    APP_SG_ID="$(aws_ ec2 create-security-group --group-name "$APP_SG_NAME" \
      --description "Dealmate backend — the only thing allowed to reach the database" \
      --vpc-id "$VPC_ID" --query GroupId --output text)"
  fi
  aws_ ec2 authorize-security-group-ingress --group-id "$DB_SG_ID" \
    --protocol tcp --port 5432 --source-group "$APP_SG_ID" >/dev/null 2>&1 \
    && log "allowed 5432 from $APP_SG_NAME" \
    || log "5432 from $APP_SG_NAME already allowed"
}

# --------------------------------------------------------------------------- #
# App Runner
# --------------------------------------------------------------------------- #

wire_apprunner() {
  local arn="$1"
  ensure_app_sg

  # App Runner has no VPC presence by default; its egress goes straight out to
  # the internet and it cannot open a socket to a private RDS endpoint at all.
  # A VPC connector puts an ENI for the service in these subnets, which is what
  # makes $APP_SG_ID a meaningful source in the rule above.
  local connector
  connector="$(aws_ apprunner list-vpc-connectors \
    --query "VpcConnectors[?VpcConnectorName=='$CONNECTOR_NAME' && Status=='ACTIVE'].VpcConnectorArn" \
    --output text 2>/dev/null || true)"

  if [ -z "$connector" ] || [ "$connector" = "None" ]; then
    log "creating VPC connector $CONNECTOR_NAME"
    # Deliberate word-split on SUBNET_IDS.
    # shellcheck disable=SC2086
    connector="$(aws_ apprunner create-vpc-connector \
      --vpc-connector-name "$CONNECTOR_NAME" \
      --subnets $SUBNET_IDS --security-groups "$APP_SG_ID" \
      --query 'VpcConnector.VpcConnectorArn' --output text)"
  fi
  log "connector: $connector"

  warn "Switching egress to VPC routes ALL of the service's outbound traffic through"
  warn "these subnets. If they have an internet gateway but no NAT gateway, outbound"
  warn "internet stops working — which breaks RSS ingestion (fetch_feed.py) and any"
  warn "Resend email call. Add a NAT gateway, or accept that those paths go dark."

  # The instance role, not the execution/access role, is what the running
  # container uses to resolve a secret reference.
  local role_arn
  if ! role_arn="$(aws iam get-role --role-name "$INSTANCE_ROLE" --query 'Role.Arn' --output text 2>/dev/null)"; then
    log "creating instance role $INSTANCE_ROLE"
    role_arn="$(aws iam create-role --role-name "$INSTANCE_ROLE" --assume-role-policy-document '{
      "Version": "2012-10-17",
      "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "tasks.apprunner.amazonaws.com"},
        "Action": "sts:AssumeRole"
      }]
    }' --query 'Role.Arn' --output text)"
    sleep 10
  fi
  aws iam put-role-policy --role-name "$INSTANCE_ROLE" --policy-name read-database-url \
    --policy-document "{
      \"Version\": \"2012-10-17\",
      \"Statement\": [{
        \"Effect\": \"Allow\",
        \"Action\": \"secretsmanager:GetSecretValue\",
        \"Resource\": [\"$SECRET_ARN\", \"$INTERNAL_SECRET_ARN\"]
      }]
    }"

  local image
  image="$(aws_ apprunner describe-service --service-arn "$arn" \
    --query 'Service.SourceConfiguration.ImageRepository.ImageIdentifier' --output text)"

  log "updating service to read DATABASE_URL from $SECRET_NAME"
  aws_ apprunner update-service --service-arn "$arn" \
    --source-configuration "ImageRepository={ImageIdentifier=$image,ImageRepositoryType=ECR,ImageConfiguration={Port=8000,RuntimeEnvironmentSecrets={DATABASE_URL=$SECRET_ARN,INTERNAL_API_TOKEN=$INTERNAL_SECRET_ARN}}},AutoDeploymentsEnabled=true" \
    --instance-configuration "InstanceRoleArn=$role_arn" \
    --network-configuration "EgressConfiguration={EgressType=VPC,VpcConnectorArn=$connector}" >/dev/null

  log "waiting for the service to stabilise"
  until [ "$(aws_ apprunner describe-service --service-arn "$arn" \
      --query 'Service.Status' --output text)" = "RUNNING" ]; do sleep 15; done
}

# --------------------------------------------------------------------------- #
# ECS
# --------------------------------------------------------------------------- #

wire_ecs() {
  local cluster="$1" service="$2"
  ensure_app_sg

  local current
  current="$(aws_ ecs describe-services --cluster "$cluster" --services "$service" \
    --query 'services[0].taskDefinition' --output text)"
  log "current task definition: $current"

  # Rebuild the definition with DATABASE_URL as a secret on every container,
  # dropping any plaintext DATABASE_URL that was set as an environment variable.
  # register-task-definition rejects the read-only fields describe returns, so
  # they are stripped here rather than hand-maintained.
  local new_def
  new_def="$(aws_ ecs describe-task-definition --task-definition "$current" \
    --query 'taskDefinition' --output json | jq \
      --arg secret "$SECRET_ARN" --arg internal "$INTERNAL_SECRET_ARN" '
      del(.taskDefinitionArn, .revision, .status, .requiresAttributes,
          .compatibilities, .registeredAt, .registeredBy, .deregisteredAt)
      | .containerDefinitions |= map(
          .environment = ((.environment // [])
                          | map(select(.name != "DATABASE_URL" and .name != "INTERNAL_API_TOKEN")))
          | .secrets = (((.secrets // [])
                         | map(select(.name != "DATABASE_URL" and .name != "INTERNAL_API_TOKEN")))
                        + [{name: "DATABASE_URL", valueFrom: $secret},
                           {name: "INTERNAL_API_TOKEN", valueFrom: $internal}])
        )')"

  local new_arn
  new_arn="$(printf '%s' "$new_def" | aws_ ecs register-task-definition \
    --cli-input-json file:///dev/stdin --query 'taskDefinition.taskDefinitionArn' --output text)"
  log "registered $new_arn"

  warn "The task execution role must be able to read $SECRET_NAME or the task will"
  warn "fail to start with a ResourceInitializationError. Grant it with:"
  warn "  aws iam put-role-policy --role-name <exec-role> --policy-name read-database-url \\"
  warn "    --policy-document '{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"secretsmanager:GetSecretValue\",\"Resource\":\"$SECRET_ARN\"}]}'"

  aws_ ecs update-service --cluster "$cluster" --service "$service" \
    --task-definition "$new_arn" --force-new-deployment >/dev/null
  log "deployment started; watch with: aws ecs wait services-stable --cluster $cluster --services $service"
}

# --------------------------------------------------------------------------- #
# Detect and dispatch
# --------------------------------------------------------------------------- #

AR_ARN="$(aws_ apprunner list-services \
  --query "ServiceSummaryList[?ServiceName=='$APPRUNNER_SERVICE'].ServiceArn" \
  --output text 2>/dev/null || true)"

if [ -n "$AR_ARN" ] && [ "$AR_ARN" != "None" ]; then
  log "found App Runner service $APPRUNNER_SERVICE"
  wire_apprunner "$AR_ARN"
else
  found=""
  for c in $(aws_ ecs list-clusters --query 'clusterArns[]' --output text 2>/dev/null || true); do
    for s in $(aws_ ecs list-services --cluster "$c" --query 'serviceArns[]' --output text 2>/dev/null || true); do
      case "${s##*/}" in
        *dealmate*|*api*|*backend*) log "found ECS service ${s##*/} in ${c##*/}"
                                    wire_ecs "$c" "$s"; found=1 ;;
      esac
    done
  done
  [ -n "$found" ] || die "no App Runner or ECS service found. Run 00-discover.sh and set APPRUNNER_SERVICE, or wire the service by hand."
fi

cat <<EOF

Wired. Verify against the live site — this asks the API a question only a
working database can answer:

  curl -s -o /dev/null -w '%{http_code}\\n' -X POST \\
    https://d2bwmbm0dvvreb.cloudfront.net/v1/auth/login \\
    -H 'Content-Type: application/json' \\
    -d '{"email":"nobody-$(date +%s)@example.com","password":"not-a-real-password"}'

401 means the users table was queried and the row was absent — the cutover
worked. 500 means the service cannot reach the database; check the security
group rule and, on App Runner, that egress is actually VPC.
EOF
