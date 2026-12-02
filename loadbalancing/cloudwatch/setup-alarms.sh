#!/usr/bin/env bash
set -euo pipefail
export MSYS_NO_PATHCONV=1 AWS_PAGER=""
export AWS_ENDPOINT_URL="${AWS_ENDPOINT_URL:-http://localhost:4567}"
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-test}" AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-test}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"

NS="MiniEshop/Reviews"
ERROR_THRESHOLD="${ERROR_THRESHOLD:-5}"
LATENCY_THRESHOLD="${LATENCY_THRESHOLD:-200}"
awsl() { aws "$@" | tr -d '\r'; }

echo "==> SNS topic and SQS inbox for alarm notifications"
TOPIC=$(awsl sns create-topic --name reviews-alarms --query TopicArn --output text)
QUEUE_URL=$(awsl sqs create-queue --queue-name reviews-alarms-inbox --query QueueUrl --output text)
QUEUE_ARN=$(awsl sqs get-queue-attributes --queue-url "$QUEUE_URL" --attribute-names QueueArn --query Attributes.QueueArn --output text)
if [ -z "$(awsl sns list-subscriptions-by-topic --topic-arn "$TOPIC" --query "Subscriptions[?Endpoint=='$QUEUE_ARN'].SubscriptionArn" --output text)" ]; then
  awsl sns subscribe --topic-arn "$TOPIC" --protocol sqs --notification-endpoint "$QUEUE_ARN" >/dev/null
fi
echo "$TOPIC -> $QUEUE_ARN"

echo "==> alarm reviews-high-error-rate: ErrorRate average > ${ERROR_THRESHOLD}% for 2 x 10s"
awsl cloudwatch put-metric-alarm \
  --alarm-name reviews-high-error-rate \
  --alarm-description "More than ${ERROR_THRESHOLD}% of requests end with 5xx" \
  --namespace "$NS" --metric-name ErrorRate --dimensions Name=Service,Value=reviews \
  --statistic Average --period 10 --evaluation-periods 2 \
  --threshold "$ERROR_THRESHOLD" --comparison-operator GreaterThanThreshold \
  --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC" --ok-actions "$TOPIC"

echo "==> alarm reviews-high-latency: Latency average > ${LATENCY_THRESHOLD} ms for 2 x 10s"
awsl cloudwatch put-metric-alarm \
  --alarm-name reviews-high-latency \
  --alarm-description "Average response time above ${LATENCY_THRESHOLD} ms" \
  --namespace "$NS" --metric-name Latency --dimensions Name=Service,Value=reviews \
  --statistic Average --period 10 --evaluation-periods 2 \
  --threshold "$LATENCY_THRESHOLD" --comparison-operator GreaterThanThreshold \
  --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC" --ok-actions "$TOPIC"

awsl cloudwatch describe-alarms --alarm-name-prefix reviews- \
  --query 'MetricAlarms[].[AlarmName,MetricName,Statistic,ComparisonOperator,Threshold,Period,EvaluationPeriods,StateValue]' --output table
