# service-health Specification

## Purpose

Defines the readiness probe the API, the container health check, and the future
DAST readiness wait rely on to know the service is able to serve traffic.

## Requirements

### Requirement: Health endpoint contract
The API SHALL expose `GET /health`. When the process is ready to serve traffic,
the endpoint MUST respond with HTTP 200, `Content-Type: application/json`, and
exactly the body `{"status":"ok"}`. The endpoint MUST NOT require
authentication. It MUST NOT reveal configuration, dependency versions, or
secret-derived state.

#### Scenario: Ready service returns ok
- **WHEN** a client sends `GET /health` and the service is ready
- **THEN** the response status is 200, the content type is `application/json`, and the JSON body is exactly `{"status":"ok"}`

#### Scenario: Anonymous client may probe health
- **WHEN** a client without any credentials sends `GET /health`
- **THEN** the response status is 200

#### Scenario: Health body has no configuration leakage
- **WHEN** a client sends `GET /health`
- **THEN** the JSON body has exactly one key, `status`, and contains no environment values, hostnames, or version strings

### Requirement: Unavailable service reporting
When the process is not ready to serve traffic (its readiness provider reports
not ready), `GET /health` SHALL respond with HTTP 503 and exactly the body
`{"status":"unavailable"}`. The endpoint MUST keep answering while the process
is running so orchestrators can distinguish "not ready" from "not running".

#### Scenario: Not-ready service returns 503
- **WHEN** a client sends `GET /health` and the readiness provider reports not ready
- **THEN** the response status is 503 and the JSON body is exactly `{"status":"unavailable"}`

#### Scenario: Readiness flips back to ok
- **WHEN** the readiness provider reports not ready for one request and ready for the next
- **THEN** the first response is 503 and the second is 200

### Requirement: Health check for the container runtime
The distroless image SHALL declare a container health check that probes the
same `GET /health` contract on the port the service listens on. The check MUST
exit successfully only on HTTP 200 and MUST exit with a non-zero status on any
other response or on connection failure, without printing configuration or
secrets.

#### Scenario: Container healthy
- **WHEN** the container health check runs while the service answers `GET /health` with 200
- **THEN** the check exits with status 0

#### Scenario: Container reports unhealthy on 503
- **WHEN** the container health check runs while `GET /health` answers 503
- **THEN** the check exits with a non-zero status and prints no environment values

### Requirement: Health contract is reachable through the production entry point
The built production artifact, started with `pnpm serve`, SHALL serve the
`GET /health` contract on the TCP port configured at runtime.

#### Scenario: Built service serves health
- **WHEN** the built artifact is started with `PORT` set to a free port and a client sends `GET /health` on that port
- **THEN** the response status is 200 and the JSON body is exactly `{"status":"ok"}`
