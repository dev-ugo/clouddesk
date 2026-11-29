# CloudDesk - Understanding the risks

A **threat model** answers three questions: **what do we want to protect, what could go wrong, and how can we prevent it?**

For CloudDesk, we want to protect documents, IT requests, and the application's availability, while avoiding unexpected costs.

![A visitor goes through CloudDesk to access files stored in Azure. CloudDesk must check who can upload or read each document.](assets/threat-model.svg)

## The three risks to understand first

### 1. Someone reads another person's document

**Example:** Alice accidentally shares a link to her document. Bob uses that link to download it.

Unauthenticated visitors are now blocked by the shared bearer API key (`CLOUDDESK_API_KEY`). However, if Bob also holds that shared key, he can still download Alice's document with its UUID, because CloudDesk does not yet identify individual users.

**What to do:** move from a shared API key to per-user authentication, then check whether each user is allowed to read that specific document.

**How to check:** Alice can download her document; Bob cannot, even with the link and his own account.

### 2. Someone uploads too many files

**Example:** an authorized caller uploads thousands of small files. Each file meets the size limit, but together they use storage space and can increase costs.

Unauthenticated uploads are now blocked by the shared API key, but there is still no limit on the number of uploads per caller or the total amount stored.

**What to do:** limit the upload rate (rate limiting) and the storage space used.

**How to check:** once a caller reaches their limit, further uploads are rejected.

### 3. An oversized upload slows down the application

**Example:** someone sends a huge request body to slow down or saturate the App Service instance.

An ASGI middleware (`RequestSizeLimitMiddleware`) now rejects oversized requests **before** FastAPI buffers them, checking `Content-Length` upfront and aborting chunked streams as soon as the limit is exceeded (**64 KiB** on standard routes, **5 MiB + 64 KiB** multipart overhead on `/documents`).

**Remaining work:** limit simultaneous uploads and request concurrency in front of or inside the application.

**How to check:** oversized `Content-Length` and chunked streams are rejected with `413` before full buffering; excessive concurrent uploads are throttled.

## What already protects the application

- Both IT request routes (`/requests`) and document routes (`/documents`) require the shared bearer API key (`CLOUDDESK_API_KEY`), verified in constant time and failing closed with `503` if misconfigured.
- `RequestSizeLimitMiddleware` rejects oversized request bodies before full buffering (both via `Content-Length` and mid-stream on chunked bodies) and rejects malformed or duplicate `Content-Length` headers with `400`.
- Application handlers reject empty uploads, enforce the 5 MiB limit on document upload/download, and bound stored IT request JSON reads to 64 KiB.
- `SecurityHeadersMiddleware` adds defensive HTTP headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and strict `Content-Security-Policy` on API routes).
- The Azure storage configuration prevents anonymous users from reading files directly and disables Shared Key access.
- Automated CI checks scan dependencies, Python code, secrets, and Terraform storage rules before deployment.

**The key point: storage is private and unauthenticated API access is now blocked, but a shared API key does not isolate users from each other or cap usage.**

## Where to start next

1. Add rate limiting, upload quotas, and concurrency limits.
2. Replace the shared API key with per-user authentication and per-resource authorization.
3. Add security audit logging and check access in Azure and GitHub: who can read the data or change the application?

Then learn how to rotate a leaked secret key without downtime, spot unusual activity, and restore a deleted file.

Code reviewed and updated on November 29, 2026. The actual Azure and GitHub settings have not been checked directly from this repository: additional protection in front of the application could further reduce these risks.

For the evidence, see [document handling and middleware wiring](../main.py), [security controls](../clouddesk/security.py), [document tests](../tests/test_documents.py), and [security tests](../tests/test_security.py).

[Back to README](../README.md)
