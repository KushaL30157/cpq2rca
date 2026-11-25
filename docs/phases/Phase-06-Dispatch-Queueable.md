# Phase 6: Dispatch Queueable

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24). The 202 path is proven by the mock only; the real service comes in Phase 8 |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phases 3 (Named Credential), 5 |
| **Deploy** | `0AfdN00000KOz3eSAD` (with Phase 5) |
| **Decisions** | D-41, D-42 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
Send one migration batch to the Python service, in a separate transaction, because Apex cannot call out after DML. Then record the outcome on the batch and its jobs.

## 2. Components
[MigrationDispatchQueueable.cls](../../force-app/main/default/classes/MigrationDispatchQueueable.cls) (`Queueable, Database.AllowsCallouts`), [MigrationDispatchQueueableTest.cls](../../force-app/main/default/classes/MigrationDispatchQueueableTest.cls). The test class is `public`, so the controller test reuses its `MockService`.

| Step | Behaviour |
|---|---|
| Payload (spec §5.1) | `{"batchId", "orgId", "requestedBy", "jobs":[{"jobId", "cpqQuoteId" (= Idempotency_Key__c), "attempt"}]}` |
| Request | `POST callout:Migration_Service/v1/migrations`, `Content-Type: application/json`, 20 s timeout |
| **202** | Batch → `Submitted`, `Submitted_At__c` = now, `Service_Request_Id__c` = `requestId` from the body, `Dispatch_Response__c` = "202 …"; the jobs stay `Queued` for the worker |
| **Anything else** (including 409, D-41) **or an exception** | Batch → `Dispatch Failed`, `Dispatch_Response__c` = status + body or the exception text (first 32,000 characters); every job → `Failed / DISPATCH_FAILED`, with the same text and `Completed_At__c` |

## 3. Configuration it relies on (from Phase 3)
- Named Credential `Migration_Service` (placeholder URL) → External Credential `Migration_Service` (OAuth Client Credentials).
- The running user (whoever clicks Migrate; Queueables run as that user) needs `Migration_Console_User`, which holds the principal access.
- **To make it work for real (Phase 8/12):** set the real URL and token URL, and enter the client id/secret on principal `MigrationService`.

## 4. Test cases
**Unit tests:** `MigrationDispatchQueueableTest`, 5 tests, **all pass**. **Coverage 97 % (56/58)**; the 2 uncovered lines are the `catch` for a 202 with an unparsable body.

| Test | Expected | ✅ |
|---|---|---|
| `accepted202MarksBatchSubmitted` | Submitted, request id `req-123`, Submitted_At set, jobs still Queued | ✅ |
| `serverErrorMarksDispatchFailed` | 500 → Dispatch Failed, response starts with "500", 2 jobs `Failed / DISPATCH_FAILED` | ✅ |
| `conflict409IsAlsoAFailure` | 409 → Dispatch Failed (D-41) | ✅ |
| `calloutExceptionMarksDispatchFailed` | Exception text stored; jobs failed | ✅ |
| `payloadMatchesContract` | batchId, orgId, requestedBy, jobs[].jobId / cpqQuoteId / attempt | ✅ |

**Manual end-to-end check in the org** (scripts [phase6_manual_dispatch.apex](../../scripts/apex/phase6_manual_dispatch.apex) and [phase6_manual_retry.apex](../../scripts/apex/phase6_manual_retry.apex)):

| Step | Result | ✅ |
|---|---|---|
| `startMigration([MIGTEST Q1])` as the admin | Batch MB-00002 → **Dispatch Failed**; `Dispatch_Response__c` = "System.CalloutException: The external credential isn't fully configured…" (expected: no service secret yet); job MJ-000004 → `Failed / DISPATCH_FAILED`, Attempt 1 | ✅ |
| `retryFailed(MB-00002)` | New batch MB-00003; **the same job MJ-000004** moved, Attempt 2, failed again for the same reason; MB-00002 left with 0 jobs (D-43) | ✅ |
| Cleanup | Both test batches deleted (jobs cascade); MIGTEST data unchanged (5 quotes, 9 lines) | ✅ |

## 5. Not yet verified
- A real **202** from the Python service; that is the Phase 8/12 exit test.

## 6. Rollback
`sf project delete source --metadata "ApexClass:MigrationDispatchQueueable" --metadata "ApexClass:MigrationDispatchQueueableTest" --target-org cpq2rca`. Delete the controller first, because it references this class.

## 7. Sign-off
- [x] Tests pass with ≥ 85 % coverage
- [x] Real callout plumbing proven against the org's Named Credential
- [x] No leftover test batches or jobs
