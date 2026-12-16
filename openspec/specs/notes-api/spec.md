# notes-api Specification

## Purpose

The private-notes API — the application surface the supply-chain pipeline
protects. Authentication with crypto-agile slow salted hashes, owner-only
note access, admin-only user deletion, and machine-readable errors, with
each security behavior pinned as an observable contract.

## Requirements

### Requirement: Registration stores credentials with a slow salted hash

Registration (`POST /v1/auth/register`) SHALL create an account from a
unique email address and a password, store the password only as a slow
salted hash in the supported algorithm family, and never echo password or
hash material in a response or a log line.

#### Scenario: Successful registration

- **WHEN** a client submits a valid email and a password of 8 to 72 bytes
- **THEN** the response is 201 with the created account's id and email, no
  password or hash material anywhere in the body, and a subsequent login
  with the same credentials succeeds

#### Scenario: Duplicate email

- **WHEN** a client registers with an email that already exists
- **THEN** the response is 409 with the machine-readable CONFLICT code

#### Scenario: Invalid registration payload

- **WHEN** the payload misses a field, uses an invalid email format, or
  sends a password outside the 8-to-72-byte bounds
- **THEN** the response is 400 with the machine-readable VALIDATION_ERROR
  code and field-level details, and no password material appears in the
  response

#### Scenario: No credential material in logs

- **WHEN** any registration or login request completes, successfully or not
- **THEN** no log line emitted by the process contains the submitted
  password or the stored hash

### Requirement: Login issues a short-lived token with indistinguishable failures

Login (`POST /v1/auth/login`) SHALL issue, on valid credentials, a token
signed with HMAC-SHA-256 and expiring exactly one hour after issue,
presented by clients through the Authorization bearer header, and SHALL
answer every failed login identically.

#### Scenario: Successful login

- **WHEN** a registered account submits correct credentials
- **THEN** the response is 200 with a signed token whose signature
  verifies under the configured secret and whose lifetime is one hour

#### Scenario: Indistinguishable login failures

- **WHEN** login is attempted with an unknown email, or with a wrong
  password for an existing account
- **THEN** both attempts produce the same 401 with the machine-readable
  UNAUTHENTICATED code and an identical body, so the failure cause cannot
  be distinguished

#### Scenario: Expired token rejected

- **WHEN** a token is verified one hour or more after its issue time, with
  the clock injected to the known values
- **THEN** verification fails and every protected route responds 401

#### Scenario: Foreign signature algorithm rejected

- **WHEN** a token is presented whose header names any algorithm other
  than the pinned HMAC-SHA-256
- **THEN** verification fails and every protected route responds 401

#### Scenario: Token not signed by the configured secret rejected

- **WHEN** a token is presented that was signed with a different secret
- **THEN** verification fails and every protected route responds 401

### Requirement: Password hashing is crypto-agile

The system SHALL support argon2id and bcrypt, select the active algorithm
from environment configuration at startup, refuse any other value, verify
by the stored hash's own algorithm prefix, and rehash a valid credential
to the active algorithm (or to hardened parameters) on successful login.

#### Scenario: Unsupported active algorithm fails startup

- **WHEN** startup runs with a hash algorithm outside the supported set
- **THEN** the process exits non-zero naming the unsupported value, before
  serving any request

#### Scenario: Login rehashes to the active algorithm

- **WHEN** login verifies a credential whose stored hash uses the inactive
  algorithm
- **THEN** verification succeeds, and the stored hash is replaced by one
  in the active algorithm, which the next login verifies against

#### Scenario: Parameter hardening triggers rehash

- **WHEN** login verifies an active-algorithm hash whose strength
  parameters are weaker than the configured ones
- **THEN** the stored hash is replaced by one at the configured parameters

#### Scenario: Unrecognized stored hash format refused

- **WHEN** a stored hash carries no recognized algorithm prefix
- **THEN** login fails closed, and no hash material appears in the
  response or the logs

### Requirement: Startup validates configuration fail-closed

The system SHALL refuse to start — exiting non-zero and naming each
missing or weak input — when the token secret is absent or shorter than
32 characters, or the database path is absent.

#### Scenario: Missing token secret

- **WHEN** startup runs without a token secret in the environment
- **THEN** the process exits non-zero naming the missing secret and serves
  no request

#### Scenario: Weak token secret

- **WHEN** the token secret is present but shorter than 32 characters
- **THEN** the process exits non-zero naming the weak secret

#### Scenario: Missing database path

- **WHEN** startup runs without a database path
- **THEN** the process exits non-zero naming the missing path

### Requirement: Note creation is authenticated and validated

`POST /v1/notes` SHALL create a note owned by the authenticated account,
from a non-empty content of at most 10 000 characters, and refuse
unauthenticated or malformed requests.

#### Scenario: Successful creation

- **WHEN** an authenticated client posts valid content
- **THEN** the response is 201 with the created note's id and content,
  owned by the caller's account

#### Scenario: Unauthenticated creation

- **WHEN** a client posts without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

#### Scenario: Invalid creation payload

- **WHEN** the content is missing, empty, or longer than 10 000 characters
- **THEN** the response is 400 with the VALIDATION_ERROR code and
  field-level details

### Requirement: Note listing returns only the caller's notes

`GET /v1/notes` SHALL return the authenticated account's notes only,
never any other account's.

#### Scenario: Only the caller's notes

- **WHEN** two accounts each own notes and one of them lists
- **THEN** the response is 200 with exactly that account's notes, and no
  note owned by the other account appears

#### Scenario: Empty listing

- **WHEN** an account owning no notes lists
- **THEN** the response is 200 with an empty list

#### Scenario: Unauthenticated listing

- **WHEN** a client lists without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

### Requirement: Note read is owner-only

`GET /v1/notes/:id` SHALL return a note to its owner, and answer another
account's attempt exactly like a nonexistent id: 404, never confirming
that the note exists.

#### Scenario: Owner reads

- **WHEN** the owner requests their note
- **THEN** the response is 200 with the note's id and content

#### Scenario: Another account reads

- **WHEN** an authenticated account requests a note owned by a different
  account
- **THEN** the response is 404 with the NOT_FOUND code, indistinguishable
  from the response for a nonexistent id

#### Scenario: Unauthenticated read

- **WHEN** a client requests any note without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

### Requirement: Note update is owner-only full replacement

`PUT /v1/notes/:id` SHALL replace a note's content for its owner from a
valid payload, answer another account's attempt with 404 exactly like a
nonexistent id, and expose no partial-update route.

#### Scenario: Owner replaces

- **WHEN** the owner puts valid content to their note
- **THEN** the response is 200 with the note's id and the replaced content

#### Scenario: Another account updates

- **WHEN** an authenticated account puts to a note owned by a different
  account
- **THEN** the response is 404 with the NOT_FOUND code, indistinguishable
  from the response for a nonexistent id

#### Scenario: Invalid update payload

- **WHEN** the owner puts content that is missing, empty, or longer than
  10 000 characters
- **THEN** the response is 400 with the VALIDATION_ERROR code and
  field-level details

#### Scenario: No partial update route

- **WHEN** any client sends PATCH to `/v1/notes/:id`
- **THEN** the response is 405 with the METHOD_NOT_ALLOWED code

#### Scenario: Unauthenticated update

- **WHEN** a client puts without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

### Requirement: Note deletion is owner-only

`DELETE /v1/notes/:id` SHALL delete a note for its owner and answer another
account's attempt exactly like a nonexistent id: 404.

#### Scenario: Owner deletes

- **WHEN** the owner deletes their note
- **THEN** the response is 204 with no body, and a subsequent read of the
  same id returns 404

#### Scenario: Another account deletes

- **WHEN** an authenticated account deletes a note owned by a different
  account
- **THEN** the response is 404 with the NOT_FOUND code, and the note still
  exists for its owner

#### Scenario: Unauthenticated deletion

- **WHEN** a client deletes without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

### Requirement: User deletion is admin-only

`DELETE /v1/admin/users/:id` SHALL delete a user (and their notes) for an
authenticated admin, refuse non-admins with 403, and refuse an admin's own
account.

#### Scenario: Admin deletes a user

- **WHEN** an authenticated admin deletes another account
- **THEN** the response is 204 with no body, and a subsequent read of that
  user's note id by any account returns 404

#### Scenario: Non-admin refused

- **WHEN** an authenticated non-admin deletes any account
- **THEN** the response is 403 with the FORBIDDEN code

#### Scenario: Admin cannot delete themselves

- **WHEN** an authenticated admin targets their own account
- **THEN** the response is 403 with the FORBIDDEN code

#### Scenario: Unauthenticated deletion

- **WHEN** a client deletes without a valid bearer token
- **THEN** the response is 401 with the UNAUTHENTICATED code

### Requirement: Data access is injection-safe

The system SHALL access the database through parameterized statements
only, so that payload content is stored and returned literally.

#### Scenario: SQL payload stored literally

- **WHEN** a note's content is a string containing SQL injection payloads
  (quotes, semicolons, comment markers)
- **THEN** creation succeeds, a read returns the exact string verbatim, and
  no error occurs

#### Scenario: Lookup fields are parameterized

- **WHEN** any route resolves an id, an email, or an ownership from client
  input
- **THEN** the resolution is exact and literal, with no statement assembled
  from the raw input

### Requirement: Errors are machine-readable

Every error response SHALL carry a JSON body of the pinned shape
`{"error": {"code": <CODE>, "message": <text>, "details": [...]?}}`, with
one code per status family.

#### Scenario: Pinned codes per status

- **WHEN** any request fails with 400, 401, 403, 404, 405, or 409
- **THEN** the body carries respectively the code VALIDATION_ERROR,
  UNAUTHENTICATED, FORBIDDEN, NOT_FOUND, METHOD_NOT_ALLOWED, or CONFLICT,
  and no stack trace or internal path appears in the message
