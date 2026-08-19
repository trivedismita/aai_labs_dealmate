#!/usr/bin/env bash
#
# Read-only. Prints what is actually deployed so the later scripts can be
# pointed at it, and so "where is the database" has a written answer.
#
# Nothing in the repo records how the running service was created — there is no
# task definition, no Terraform, and deploy-prod.yml passes no environment at
# all. This script is how you find out. It creates and modifies nothing.
#
#   ./infra/aws/00-discover.sh

cd "$(dirname "$0")/../.." || exit 1
# shellcheck source=infra/aws/lib.sh
. infra/aws/lib.sh

preflight

section() { printf '\n\033[1m--- %s ---\033[0m\n' "$*"; }

section "App Runner services"
aws_ apprunner list-services \
  --query 'ServiceSummaryList[].[ServiceName,Status,ServiceUrl]' --output table \
  || warn "apprunner list-services failed (missing permission?)"

# App Runner reaches a private RDS only through a VPC connector. If the service
# below has none, its egress is public-internet only and it cannot talk to a
# non-public database — which is the likeliest reason the current deployment is
# not already on RDS.
section "App Runner network + environment for $APPRUNNER_SERVICE"
arn="$(aws_ apprunner list-services \
  --query "ServiceSummaryList[?ServiceName=='$APPRUNNER_SERVICE'].ServiceArn" \
  --output text 2>/dev/null || true)"
if [ -n "$arn" ] && [ "$arn" != "None" ]; then
  aws_ apprunner describe-service --service-arn "$arn" --query '{
      Image:      Service.SourceConfiguration.ImageRepository.ImageIdentifier,
      EnvVars:    Service.SourceConfiguration.ImageRepository.ImageConfiguration.RuntimeEnvironmentVariables,
      EnvSecrets: Service.SourceConfiguration.ImageRepository.ImageConfiguration.RuntimeEnvironmentSecrets,
      Egress:     Service.NetworkConfiguration.EgressConfiguration,
      InstanceRole: Service.InstanceConfiguration.InstanceRoleArn
    }' --output json
else
  warn "no App Runner service named $APPRUNNER_SERVICE"
fi

section "ECS clusters and services"
for c in $(aws_ ecs list-clusters --query 'clusterArns[]' --output text 2>/dev/null || true); do
  echo "cluster: $c"
  aws_ ecs list-services --cluster "$c" --query 'serviceArns[]' --output text || true
done

section "RDS instances"
aws_ rds describe-db-instances --query \
  'DBInstances[].[DBInstanceIdentifier,Engine,EngineVersion,DBInstanceClass,DBInstanceStatus,PubliclyAccessible,Endpoint.Address]' \
  --output table || warn "rds describe-db-instances failed"

section "Secrets that look like connection strings"
aws_ secretsmanager list-secrets \
  --query 'SecretList[?contains(Name,`dealmate`) || contains(Name,`rds`)].[Name,ARN]' \
  --output table || true

section "VPC / subnets that would be used"
resolve_subnets
echo "VPC_ID=$VPC_ID"
echo "SUBNET_IDS=$SUBNET_IDS"

section "Verdict"
if aws_ rds describe-db-instances --query 'DBInstances[]' --output text | grep -q .; then
  echo "An RDS instance exists — 01-provision-rds.sh will adopt it if the id matches"
  echo "DB_ID=$DB_ID, otherwise it creates a new one."
else
  echo "No RDS instance in $REGION. The live database is therefore NOT managed RDS:"
  echo "it is almost certainly a Postgres container inside the running task, which"
  echo "means the seeded data is lost on the next restart. Run 01-provision-rds.sh."
fi
