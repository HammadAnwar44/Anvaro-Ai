
# AI Estate Agent

An AI-powered UK estate agency backend prototype built with Python, FastAPI, SQLite and the OpenAI API.

## Project Status

Version: 0.1.0 (Local MVP)
Environment: Local development / Docker
Data: Fictional demonstration properties and customers
Production status: Not approved for public deployment

## 1. Overview

AI Estate Agent helps demonstrate how an estate agency can use AI to assist with:

- Property enquiries and recommendations
- Customer registration and login
- Multi-turn customer conversations
- Property brochure questions (RAG)
- Local area and transport information
- Human agent handoff requests
- Lead management and qualification
- Viewing availability and bookings
- CRM records and follow-up workflows
- Simulated messaging and calendar operations
- Agency-separated property data

The application is currently an API-based backend.

A complete customer-facing website, live third-party
integrations and a production SaaS platform are not
included in this release.

## 2. Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python |
| Backend framework | FastAPI |
| AI service | OpenAI Responses API |
| Database | SQLite |
| Data validation | Pydantic |
| API documentation | OpenAPI / Swagger |
| Tests | Pytest |
| Containers | Docker and Docker Compose |
| Property documents | Text extraction and retrieval |

## 3. Requirements

For local development:

- Python compatible with requirements.txt
- pip
- VS Code or another code editor
- An OpenAI API key for live AI chat

For container deployment:

- Docker Desktop
- WSL 2 on supported Windows installations
- Docker Compose

The Docker configuration uses Python 3.12.

## 4. Project Structure

ai-estate-agent/
  app/
    api.py
    chat_api.py
    chat_document_context.py
    property_documents.py
    property_document_api.py
    local_area_knowledge.py
    handoff_management.py
    handoff_api.py
    customer_accounts.py
    customer_auth_api.py
    customer_sessions.py
    conversation_store.py
    account_recovery.py
    account_recovery_api.py
    agency_auth.py
    agency_operations.py
    crm_management.py
    followup_management.py
    messaging_integration.py
    calendar_integration.py
    security_controls.py
    database.py
    ...other application modules

  tests/
    ...automated Python tests

  data/
    ...local fictional data and SQLite database

  Dockerfile
  compose.yaml
  .dockerignore
  .env
  .env.example
  requirements.txt
  README.md
  FINAL_RELEASE_CHECKLIST.md

## 5. Local Installation

Open PowerShell in the project root.

Create a virtual environment if one does not exist:

    python -m venv .venv

Activate it:

    .\.venv\Scripts\Activate.ps1

Install dependencies:

    python -m pip install -r requirements.txt

Configure your .env file with the required
OpenAI settings.

Start FastAPI:

    python -m uvicorn app.api:app --host 127.0.0.1 --port 8000

Open Swagger:

    http://127.0.0.1:8000/docs

Check the health endpoint:

    http://127.0.0.1:8000/health

## 6. Docker Deployment

Start Docker Desktop before running commands.

From the project root:

    docker compose config --quiet

Build and start:

    docker compose up --build -d

Check status:

    docker compose ps

Inspect logs:

    docker compose logs --tail=100 estate-agent-api

Stop containers:

    docker compose down

The Docker Compose setup binds the API to:

    127.0.0.1:8000

It also mounts the local data directory:

    ./data:/app/data

This allows SQLite records to persist across
ordinary container restarts.

Back up the database before major changes.

Do not expose port 8000 publicly without
additional security and deployment work.

## 7. Authentication

Agency APIs require:

    Authorization: Bearer YOUR_AGENCY_KEY

Customer-specific endpoints additionally require:

    X-Customer-Token: YOUR_CUSTOMER_TOKEN

The actual credentials must be obtained from the
project's supported agency and customer account
workflows.

Agency credentials are sensitive secrets.

Do not place them in public browser JavaScript,
Git repositories, screenshots or shared documentation.

## 8. Main API Endpoints

### General

GET /health

### Agency and properties

GET /v1/agency/me
GET /v1/properties
GET /v1/properties/{property_id}
GET /v1/dashboard

### Customer authentication

POST /v1/customer/register
POST /v1/customer/login

### Account recovery

POST /v1/customer/verification/request
POST /v1/customer/verification/confirm
POST /v1/customer/password-reset/request
POST /v1/customer/password-reset/confirm

### AI chat

POST /v1/chat
DELETE /v1/chat/sessions/{session_id}

### Property documents

POST /v1/properties/{property_id}/documents/ask

### Human handoff

POST /v1/handoffs
GET /v1/handoffs/mine
GET /v1/handoffs
PATCH /v1/handoffs/{handoff_id}

The OpenAPI schema at /openapi.json is the
source of truth for the current deployed routes,
required fields and HTTP response schemas.

## 9. AI Chat

The AI chat endpoint supports:

- Authenticated customer messages
- Agency-specific property information
- Multi-turn conversation persistence
- Property document evidence
- Curated neighbourhood information
- Source metadata where available

Example request:

    POST /v1/chat

JSON body:

    {
      "message": "What is the EPC rating for AG001?",
      "session_id": null
    }

A successful response includes:

- agency_id
- session_id
- reply
- sources

The AI may produce incorrect or incomplete
information. Evidence citations should be checked
before relying on important property claims.

The chat endpoint does not automatically write
viewing bookings or CRM records.

## 10. Property Document Intelligence

The document retrieval subsystem can import
supported text-based property documents and retrieve
passages by agency and property ID.

Example local import:

    python -m app.property_documents --agency AGENCY001 --property AG001 --file data/demo_brochure.txt

Document-based answers may provide source references.

The system does not guarantee that every generated
sentence is fully verified against its sources.

## 11. Local Area Intelligence

The initial curated area dataset covers:

- Canary Wharf
- Stratford
- Ilford

It supports selected transport and amenity questions.

It does not provide verified live service status,
precise journey times, school ratings, crime
statistics or real-time property-to-station distances.

## 12. Human Agent Handoff

Customers can explicitly submit a request for
agency staff review.

The handoff system stores requests in SQLite.

Statuses:

- open
- in_progress
- resolved

Requests can include optional property and
conversation context when explicitly submitted.

No email, push notification, SMS or WhatsApp alert
is sent by the handoff API.

The agency needs to check its handoff records.

## 13. CRM and Operations

The application includes backend workflows for:

- Lead creation and qualification
- Viewing slots and bookings
- CRM stage updates
- Follow-up scheduling
- Follow-up approval
- Simulated messaging

Calendar and messaging integrations are demonstrations.

They are not equivalent to live Google Calendar,
Outlook, email or WhatsApp integrations.

## 14. Automated Testing

Run the complete regression suite:

    python -m pytest tests/ -q --tb=short

The last confirmed local result, on
1 December 2026, was 223 passing tests.

Later tests require a fresh run.

### Live acceptance tests

First start the Docker application.

In PowerShell:

    $env:RUN_LIVE_ACCEPTANCE = "1"

    python -m pytest tests/test_live_acceptance.py -v --tb=short

Afterwards:

    Remove-Item Env:\RUN_LIVE_ACCEPTANCE

Live acceptance tests are deliberately opt-in
because they contact the running local API.

Only claim final acceptance after these tests
and the manual customer journey are verified.

## 15. Security and Privacy

Existing controls include:

- Agency API authentication
- Customer token authentication
- Customer session ownership checks
- Password hashing and login protection
- Session expiration
- Agency-scoped data access
- HTTP security response headers

Important remaining limitations:

- SQLite conversation content is not automatically
  encrypted at the application level
- Staff-specific role-based access is not complete
- Comprehensive data retention and deletion
  policies require further development
- Production monitoring and audit trails are limited
- Public browser authentication architecture
  has not been finalised
- Recovery token delivery is not a production
  email-based workflow
- Third-party service security has not been audited

Use fictional data only until a formal security,
privacy and operational review is completed.

## 16. Known Limitations

This release does not include:

- A finished customer-facing website
- A production multi-tenant SaaS environment
- Live WhatsApp Business integration
- Live email delivery
- Live third-party calendar synchronization
- Live third-party CRM synchronization
- Voice AI
- A production-ready billing system
- A complete staff administration interface
- A formal production GDPR compliance assessment

Some business workflows require direct use of
the API or local Python services.

## 17. Troubleshooting

If port 8000 is already in use, stop the
previous Uvicorn process before starting Docker.

If Docker commands are not recognised,
install Docker Desktop and restart your terminal.

If Docker is unavailable, ensure WSL 2 and
virtualisation are correctly configured.

If SQLite reports permission errors, check
write permissions on the data directory.

If API endpoints do not appear, restart the
application and check container logs.

If OpenAI chat fails, verify your local .env,
API credit availability and API configuration.

Never paste actual API keys into issue reports.

## 18. Production Roadmap

Before a public deployment:

1. Complete live acceptance testing.
2. Perform an independent security review.
3. Design customer-safe frontend authentication.
4. Add staff roles and permissions.
5. Add data retention and privacy controls.
6. Introduce a production database strategy.
7. Add secure recovery email delivery.
8. Integrate live calendar and messaging providers.
9. Add logging, monitoring and incident handling.
10. Perform user acceptance tests with stakeholders.

## 19. Release Classification

Current classification:

LOCAL DEVELOPMENT MVP

The backend demonstrates core estate agency
workflows and AI integration.

It should not be represented as a finished,
publicly hosted estate agency SaaS product.

## 20. Maintenance

Run automated tests before and after
application code changes.

Back up SQLite files before schema changes.

Keep dependencies updated and review security
advisories.

Keep secrets outside source control.

Refer to FINAL_RELEASE_CHECKLIST.md for
the final handover and acceptance criteria.
