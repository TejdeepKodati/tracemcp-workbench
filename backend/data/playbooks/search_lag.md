# Playbook: Search Indexer Lag & Queue Backlog

## Diagnosis Steps
1. Inspect `search-indexer` health via `check_deployment_health` to confirm consumer lag and pod readiness.
2. Verify whether upstream `catalog-db` maintenance or burst re-indexing triggered partition throttling.
3. Scale worker concurrency cautiously only if `validate_change_window` permits a Tier-1 config change.
