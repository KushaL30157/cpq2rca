# Connectivity and Authentication: Salesforce ↔ Python service

There are two independent directions, and each has its own credentials:

| Direction | Purpose | Mechanism | Identity |
|---|---|---|---|
| **Salesforce → Python** | Tell the service "migrate this batch" | Apex callout through **Named Credential + External Credential**, OAuth 2.0 **Client Credentials**. The token is issued **by the Python service itself** (D-24, D-51) | Client `migration-console` (id/secret in `.env` and on the Salesforce principal) |
| **Python → Salesforce** | Read CPQ, write RCA, update the tracking records | OAuth 2.0 **JWT Bearer** through the External Client App `Migration_Integration` (D-34) | Integration user `migration.integration@cpq2rca.tattvavid.dev` |

```mermaid
flowchart LR
  subgraph SF["Salesforce org cpq2rca"]
    LWC["LWC migrationConsole"] --> CTRL["MigrationConsoleController"]
    CTRL --> Q["MigrationDispatchQueueable"]
    Q -->|"callout:Migration_Service"| NC["Named Credential Migration_Service<br/>+ External Credential (Client Credentials)"]
    ECA["External Client App Migration_Integration<br/>(JWT, cert)"]
    DATA[("SBQQ__Quote__c / Line<br/>Quote / QuoteLineItem<br/>Migration_Batch__c / Job__c")]
  end
  NC -->|HTTPS| TUN["Cloudflare quick tunnel<br/>https://*.trycloudflare.com"]
  TUN --> API["FastAPI :8000<br/>/oauth/token  /v1/migrations"]
  API --> W["BackgroundTask<br/>run_batch -> migrate_chunk"]
  W -->|"JWT Bearer -> access token"| ECA
  W -->|"Bulk API 2.0 + REST"| DATA
```

---

## 1. Salesforce → Python

### 1.1 Components
| Component | Where | Notes |
|---|---|---|
| Named Credential `Migration_Service` | [namedCredentials/](../force-app/main/default/namedCredentials/Migration_Service.namedCredential-meta.xml) | `SecuredEndpoint`; URL = the service base URL (the tunnel URL for now); generates the `Authorization` header |
| External Credential `Migration_Service` | [externalCredentials/](../force-app/main/default/externalCredentials/Migration_Service.externalCredential-meta.xml) | Protocol OAuth, variant **ClientCredentialsClientSecret**; `AuthProviderUrl` = `<service>/oauth/token`; named principal **`MigrationService`** |
| Principal credentials | Stored **in Salesforce** (encrypted), never in metadata | Set by [Set-ServicePrincipal.ps1](../scripts/phase8/Set-ServicePrincipal.ps1) (Connect API, D-57) from `migration-service/.env` |
| Principal access | Permission set `Migration_Console_User` | The user who clicks *Migrate* needs it, because the Queueable runs as that user |
| Callout | [MigrationDispatchQueueable.cls](../force-app/main/default/classes/MigrationDispatchQueueable.cls) | `POST callout:Migration_Service/v1/migrations`, 20 s timeout; only **202** = success (D-41) |
| Token endpoint | [app/api/main.py](../migration-service/app/api/main.py) `POST /oauth/token` | Accepts `client_id` / `client_secret` as form fields **or** HTTP Basic; checks them against `.env` (constant-time compare); returns an HS256 JWT valid for 1 h |
| Protected endpoint | `POST /v1/migrations` | Requires `Authorization: Bearer <token>`; 401 otherwise |
| Public reachability | `cloudflared` quick tunnel (D-55) | The URL changes on every start, so run [Set-ServiceEndpoint.ps1](../scripts/phase8/Set-ServiceEndpoint.ps1) after each start |

### 1.2 Sequence
```mermaid
sequenceDiagram
  participant U as Admin (LWC)
  participant A as Apex controller
  participant Qb as Queueable
  participant EC as External Credential
  participant T as Tunnel
  participant P as Python service
  U->>A: startMigration(ids)
  A->>A: insert Batch (Draft) + Jobs (Queued)
  A->>Qb: System.enqueueJob
  Qb->>EC: callout:Migration_Service/v1/migrations
  EC->>T: POST /oauth/token (client_credentials, id+secret)
  T->>P: forward
  P-->>EC: {access_token, expires_in: 3600}
  EC->>T: POST /v1/migrations + Bearer token, JSON payload
  T->>P: forward
  P-->>Qb: 202 {requestId, accepted}
  Qb->>Qb: Batch -> Submitted, Service_Request_Id__c
  Note over P: the background task starts the pipeline (section 2)
```
If the service or tunnel is down, the tunnel returns **502**. The Queueable then sets batch `Dispatch Failed` and the jobs `Failed / DISPATCH_FAILED`, and the admin uses **Retry Failed** (proved in Phase 12, E4).

### 1.3 Secrets
| Secret | Lives in | Never in |
|---|---|---|
| `SERVICE_CLIENT_ID` / `SERVICE_CLIENT_SECRET` | `migration-service/.env` (gitignored) + the Salesforce principal `MigrationService` (encrypted) | Source code (`config.py` has placeholders only, D-56) |
| `SERVICE_TOKEN_SECRET` (signs the service's own tokens) | `.env` only | Anywhere else |

---

## 2. Python → Salesforce

### 2.1 Components
| Component | Where | Notes |
|---|---|---|
| Integration user | `migration.integration@cpq2rca.tattvavid.dev` (`005dN00000FHUc9QAH`) | Full Salesforce license, profile *Minimum Access - Salesforce* |
| Licenses | Revenue Cloud User, Product Catalog Management Viewer, Salesforce CPQ License | D-25, D-31 |
| Permission sets | `Migration_Integration` (custom), `ProductCatalogManagementViewer`, `RevLifecycleManagementQuotePricesTaxes` (standard) | API Enabled + Edit Sales Price; CPQ read-only; Quote/QLI CRED; tracking objects R/E; **no** Bulk Hard Delete (D-32, D-33) |
| External Client App `Migration_Integration` | [externalClientApps/](../force-app/main/default/externalClientApps/) and the `extlClnt*` folders | Scopes `Api, RefreshToken`; JWT enabled with the public certificate; **admin-approved, pre-authorized** through permission set `Migration_Integration` |
| Private key | `%USERPROFILE%\.cpq2rca\jwt\migration_integration.key` (ACL limited to the current user) | Generated by [New-JwtCertificate.ps1](../scripts/jwt/New-JwtCertificate.ps1); valid until 2028-11-23 |
| Consumer key | `%USERPROFILE%\.cpq2rca\jwt\consumer_key.txt` | Read from `ExtlClntAppGlobalOauthSettings` |
| Client code | [app/sf/auth.py](../migration-service/app/sf/auth.py) | `SalesforceAuth` signs the JWT; `SalesforceClient` caches the token and logs in again once after a 401 |

### 2.2 JWT Bearer flow
```mermaid
sequenceDiagram
  participant W as Python worker
  participant L as login.salesforce.com
  participant S as cpq2rca instance
  W->>W: build JWT {iss: consumer key, sub: integration username, aud: https://login.salesforce.com, exp: now+180s}
  W->>W: sign RS256 with migration_integration.key
  W->>L: POST /services/oauth2/token (grant_type=jwt-bearer, assertion=JWT)
  L-->>W: {access_token, instance_url, id: .../id/<orgId>/<userId>}
  W->>S: Bulk API 2.0 / REST with "Authorization: Bearer <access_token>"
```
The org guard in the live tests reads the org Id from the `id` URL, because the integration user cannot query `Organization`.

The same identity is available on the command line as the sf alias **`cpq2rca-migint`**. It is the same cpq2rca org, logged in with `sf org login jwt`.

---

## 3. Configuration reference (`migration-service/.env`)
| Key | Example | Used by |
|---|---|---|
| `SF_LOGIN_URL` | `https://login.salesforce.com` | JWT audience + token endpoint (no trailing slash) |
| `SF_INSTANCE_URL` | `https://cpq2rca-dev-ed.develop.my.salesforce.com` | Informational (the instance URL comes from the token response) |
| `SF_USERNAME` | `migration.integration@cpq2rca.tattvavid.dev` | JWT `sub` |
| `SF_CLIENT_ID_FILE` | `C:\Users\LENOVO\.cpq2rca\jwt\consumer_key.txt` | JWT `iss` |
| `SF_PRIVATE_KEY_PATH` | `C:\Users\LENOVO\.cpq2rca\jwt\migration_integration.key` | JWT signature |
| `SF_API_VERSION` | `v68.0` | Every Salesforce URL |
| `SERVICE_CLIENT_ID` / `SERVICE_CLIENT_SECRET` / `SERVICE_TOKEN_SECRET` | random | `/oauth/token`, bearer check |
| `CHUNK_SIZE` | `200` | Quotes per pipeline chunk |

## 4. Rotation
| What | Steps |
|---|---|
| **Service client secret** | 1. Put a new value in `.env`. 2. Restart the API (`Restart-LocalApi.ps1`). 3. Run `Set-ServicePrincipal.ps1`. |
| **JWT key/certificate** | 1. Delete the old key. 2. Run `New-JwtCertificate.ps1`. 3. Paste the new certificate into `Migration_Integration_glbloauth.ecaGlblOauth-meta.xml` and deploy it. 4. Run `sf org login jwt …` again. |
| **ECA consumer secret** (not used by the JWT flow, but it was exposed once) | Setup → External Client App Manager → Migration Integration → rotate (B15) |

## 5. Troubleshooting
| Symptom | Likely cause | Fix |
|---|---|---|
| Batch `Dispatch Failed`, response "external credential isn't fully configured" | No client id/secret on the principal | `Set-ServicePrincipal.ps1` |
| Batch `Dispatch Failed`, response `502 …` (HTML) | The service or tunnel is down | `Start-LocalService.ps1` (or `Restart-LocalApi.ps1`), then `Set-ServiceEndpoint.ps1` if the URL changed |
| Batch `Dispatch Failed`, `401` | The `.env` secret differs from the principal's | Re-run `Set-ServicePrincipal.ps1` |
| Jobs `UNEXPECTED` with `AUTH_ERROR: JWT login failed` | Wrong key/consumer key path in `.env`, the user is inactive, or the ECA pre-authorization is missing | Check `.env` paths; `sf org login jwt` as a test (D-34) |
| Bulk error "Field name not found: StartDate" (QLI) | The integration user is missing `RevLifecycleManagementQuotePricesTaxes` | Re-run `phase3_create_integration_user.apex` (D-32) |
