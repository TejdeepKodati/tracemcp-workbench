# Playbook: Production Change Freeze & Rollout Gate

## Policy Summary
Tier-0 production deployments (such as `auth-service` and `checkout-api`) are restricted to Tuesday-Thursday 02:00-10:00 UTC and strictly blocked whenever an open SEV-1 incident exists or error budget remaining falls below 10%.

## Tool Verification
Agents evaluating deployment readiness MUST invoke `validate_change_window` with the target service tier, day-of-week, and UTC hour before recommending a production rollout.
