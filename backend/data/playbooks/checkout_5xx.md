# Playbook: Checkout API High 5xx Rate

## Diagnosis Steps
1. Call `query_service_catalog` for `checkout-api` to verify tier, owner team, and upstream dependencies.
2. Call `check_deployment_health` for `checkout-api` to inspect recent rollout SHA, p99 latency, and error budget remaining.
3. If `error_rate_pct > 2.0` after a rollout within 2 hours, initiate an immediate rollback to the previous green revision.

## Escalation
Notify `#oncall-commerce` if rollback does not drop 5xx rate below 0.5% within 5 minutes.
