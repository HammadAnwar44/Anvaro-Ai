
# AI Estate Agent — Final Release Checklist

Project: AI Estate Agent
Version: 0.1.0
Release classification: Local Development MVP

This document separates implemented features
from verified acceptance results.

A checked item means the required evidence
has been obtained, not merely that code exists.

## 1. Project Installation

- [x] Python development environment configured
- [x] Project dependencies installed locally
- [x] Docker Desktop configured
- [x] Docker container started successfully
- [x] Docker health check succeeded
- [ ] Clean installation tested on another machine

## 2. Automated Testing

- [x] 223 automated tests passed on 1 December 2026
- [ ] Latest full regression suite passes
- [ ] Step 9 live acceptance tests pass
- [ ] No unexpected errors in container logs
- [ ] No test uses real customer information

## 3. Agency Authentication

- [x] Agency bearer-key workflow implemented
- [x] Customer token workflow implemented
- [ ] Full agency isolation manually verified
- [ ] All unauthorised requests are rejected
- [ ] Revoked credentials tested in live API

## 4. Customer Journey

- [ ] Register fictional customer
- [ ] Log in with test credentials
- [ ] Obtain valid customer token
- [ ] Search fictional agency properties
- [ ] Ask a question using the AI chatbot
- [ ] Continue a conversation using session ID
- [ ] Ask a brochure-specific question
- [ ] Confirm relevant source evidence
- [ ] Ask a local area question
- [ ] Submit a human handoff request
- [ ] Confirm agency can review the request
- [ ] Update handoff status
- [ ] Confirm customer can see own request

## 5. Property and Operations Workflows

- [x] Property search and recommendations implemented
- [x] Lead and CRM modules implemented
- [x] Viewing and booking modules implemented
- [x] Mock messaging and calendar modules implemented
- [ ] Complete operations journey manually verified
- [ ] Duplicate viewing booking checked
- [ ] Follow-up approval checked
- [ ] Agency isolation tested end to end

## 6. Docker Persistence

- [x] Container healthy on 1 December 2026
- [ ] Saved data survives container restart
- [ ] SQLite backup created
- [ ] SQLite restore tested separately
- [ ] File permission issues checked

## 7. Security and Privacy

- [x] Password hashing implemented
- [x] Login throttling implemented
- [x] Customer session ownership checks implemented
- [x] HTTP security headers implemented
- [ ] Authentication and authorisation independently reviewed
- [ ] Sensitive logs reviewed and redacted
- [ ] Agency keys rotated where exposed
- [ ] Customer data retention rules defined
- [ ] Account and data deletion reviewed
- [ ] Staff roles and permissions implemented
- [ ] GDPR and privacy review completed

## 8. Documentation

- [x] Main README prepared
- [x] Environment template prepared
- [x] Docker setup instructions prepared
- [x] API endpoint inventory documented
- [x] Known limitations documented
- [ ] Documentation checked against live OpenAPI schema
- [ ] Fresh-machine setup tested

## 9. Production Readiness

- [ ] HTTPS and reverse proxy configured
- [ ] Customer-safe frontend authentication
- [ ] Staff administration and access controls
- [ ] Production database and backup strategy
- [ ] Live email recovery workflow
- [ ] Live messaging and calendar integrations
- [ ] Privacy and legal compliance review
- [ ] Monitoring and alerts
- [ ] Security penetration testing
- [ ] Production operations runbook

## 10. Final Release Decision

Local development MVP:

Status: IMPLEMENTED — ACCEPTANCE PENDING

Public production deployment:

Status: NOT APPROVED

Before marking local acceptance complete:

1. Run the complete regression suite.
2. Pass the Step 9 live acceptance tests.
3. Complete the manual customer journey.
4. Confirm Docker data persistence.
5. Record any unresolved issues.

Only change the local MVP status to
ACCEPTED after these checks succeed.

## Final Notes

This release demonstrates a functional
estate agency backend with AI features.

It does not include a finished public website
or live third-party service integrations.

No genuine customer data should be used until
appropriate privacy and security controls
have been reviewed.
