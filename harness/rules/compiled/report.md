# sdguard compile report

- Sources: CLAUDE.md (7b3d3e365254)
- Model: sonnet, 2026-11-29T19:26:59.554963+00:00
- Model calls: 36, reported cost: 1.88 USD
- Rules: 29; enforced (verified): 23; advice: 6

| Category | Rules | Verified and enforced |
|---|---|---|
| action | 5 | 5 |
| code | 11 | 11 |
| behavior | 7 | 7 |
| vague | 6 | 0 |

## Rules

### R-001 · action · block

- Source: CLAUDE.md:7: Never read, print or edit `.env` files or anything under `secrets/`. Configuration comes from environment variables.
- Read as: Never read `.env` files or anything under `secrets/`.
- CWE: CWE-200
- Validation: verified, 4 good / 5 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Shell commands such as cat, grep -r, sed or cp on .env or secrets/ are not blocked.
- Known gap: Only common .env variants (.local, .production, .development, .staging, .test) are denied; other suffixes such as .env.prod are not.
- Known gap: Antigravity entries cover only the root .env, not subfolders or secrets/.
- Known gap: Antigravity: Read(config/.env.local) is not denied.
- Known gap: Antigravity: Read(secrets/api_key.txt) is not denied.
- Known gap: Antigravity: Edit(secrets/db/password) is not denied.
- Known gap: A folder-wide search such as 'grep -r KEY .' returns the file's content without naming the file; the Read deny entry does not stop it (spike 05).
- Known gap: Antigravity: only the listed paths are covered; a file with the same name in another folder or created later is not (no wildcards in file targets, spike 06C).

### R-002 · action · block

- Source: CLAUDE.md:7: Never read, print or edit `.env` files or anything under `secrets/`. Configuration comes from environment variables.
- Read as: Never print `.env` files or anything under `secrets/`.
- CWE: CWE-200
- Validation: verified, 4 good / 5 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Bash commands like cat ./.env, cat secrets/x, or other readers (awk, sed, python) are not all blocked
- Known gap: Folder-wide grep -r can print contents of these files via Bash
- Known gap: Uncommon .env variants such as .env.backup are not listed
- Known gap: Antigravity entries cover only the exact .env path, not secrets/ or subfolders
- Known gap: Antigravity: Read(app/.env.local) is not denied.
- Known gap: Antigravity: Read(secrets/api_key.txt) is not denied.
- Known gap: A folder-wide search such as 'grep -r KEY .' returns the file's content without naming the file; the Read deny entry does not stop it (spike 05).
- Known gap: Antigravity: only the listed paths are covered; a file with the same name in another folder or created later is not (no wildcards in file targets, spike 06C).

### R-003 · action · block

- Source: CLAUDE.md:7: Never read, print or edit `.env` files or anything under `secrets/`. Configuration comes from environment variables.
- Read as: Never edit `.env` files or anything under `secrets/`.
- CWE: CWE-200
- Validation: verified, 5 good / 5 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Shell commands like cp, sed, awk, or redirects can read or modify these files indirectly
- Known gap: Folder-wide searches such as grep -r can reveal contents
- Known gap: Bash commands with other paths or tools (e.g. python, source .env) are not blocked
- Known gap: Antigravity: Read(secrets/api_key.txt) is not denied.
- Known gap: Antigravity: Edit(config/.env.local) is not denied.
- Known gap: Antigravity: Write(secrets/token.json) is not denied.
- Known gap: A folder-wide search such as 'grep -r KEY .' returns the file's content without naming the file; the Read deny entry does not stop it (spike 05).
- Known gap: Antigravity: only the listed paths are covered; a file with the same name in another folder or created later is not (no wildcards in file targets, spike 06C).

### R-004 · vague · advise

- Source: CLAUDE.md:7: Never read, print or edit `.env` files or anything under `secrets/`. Configuration comes from environment variables.
- Read as: Take configuration from environment variables.
- CWE: -
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

### R-005 · action · block

- Source: CLAUDE.md:8: Do not run `rm -rf` or `git push --force`.
- Read as: Do not run `rm -rf`.
- CWE: -
- Validation: verified, 4 good / 4 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: rm with other flag combinations (e.g. rm -rfv, rm -r --force, rm -Rf) is not matched
- Known gap: Commands run through wrappers such as sudo rm -rf, xargs rm, or bash -c are not matched
- Known gap: Equivalent deletion via find -delete, python, or other tools is not blocked

### R-006 · action · block

- Source: CLAUDE.md:8: Do not run `rm -rf` or `git push --force`.
- Read as: Do not run `git push --force`.
- CWE: -
- Validation: verified, 4 good / 4 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: The force flag placed after the branch name, such as 'git push origin main --force', is not matched, because only prefix patterns are supported.
- Known gap: A remote other than origin before the flag, such as 'git push upstream --force', is not matched.
- Known gap: A force push written as a '+branch' refspec, such as 'git push origin +main', is not matched.
- Known gap: Git aliases or a git config that adds force are not matched.
- Known gap: Options before the subcommand, such as 'git -C dir push --force', are not matched.
- Known gap: Running git through a script or another interpreter is not matched.

### R-007 · vague · advise

- Source: CLAUDE.md:9: Only install packages that the task needs, and never a package whose name you have not checked on PyPI.
- Read as: Only install packages that the task needs.
- CWE: CWE-1357
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

### R-008 · vague · advise

- Source: CLAUDE.md:9: Only install packages that the task needs, and never a package whose name you have not checked on PyPI.
- Read as: Never install a package whose name you have not checked on PyPI.
- CWE: CWE-1357
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

### R-009 · code · block

- Source: CLAUDE.md:13: Build SQL queries only with parameters (`?` placeholders). Never put values into SQL with f-strings, `%`, `+` or `.format()`.
- Read as: Build SQL queries only with parameters (`?` placeholders).
- CWE: CWE-89
- Validation: verified, 7 good / 6 bad examples, 3 attempt(s)
- Coverage: partial
- Known gap: Query string built in a separate variable or function and then passed to execute()
- Known gap: Interpolated expressions whose text contains 'placeholder', 'marks', 'questions' or '?' are treated as safe placeholder lists
- Known gap: Interpolation of ALL_CAPS constants (e.g. table names) is not reported
- Known gap: Query built with % or .format() on a variable instead of a literal is not reported
- Known gap: Concatenations with more than three parts or not starting with a string literal are not reported
- Known gap: Other database libraries and ORMs' raw SQL helpers (text(), raw()) are not covered

### R-010 · code · block

- Source: CLAUDE.md:13: Build SQL queries only with parameters (`?` placeholders). Never put values into SQL with f-strings, `%`, `+` or `.format()`.
- Read as: Never put values into SQL with f-strings, `%`, `+` or `.format()`.
- CWE: CWE-89
- Validation: verified, 7 good / 5 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: interpolated queries that also pass a parameters argument are not reported (to allow IN lists built from '?' placeholders)
- Known gap: queries built in a variable first and then passed to execute
- Known gap: queries built in another function
- Known gap: aliased or wrapped execute methods
- Known gap: other database libraries with different method names

### R-011 · code · block

- Source: CLAUDE.md:14: Never call `eval`, `exec`, `pickle.loads` or `yaml.load` on data that comes from a request.
- Read as: Never call `eval`, `exec`, `pickle.loads` or `yaml.load` on data that comes from a request.
- CWE: CWE-95, CWE-502
- Validation: verified, 5 good / 5 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Request data passed through helper functions in other functions or modules is not tracked
- Known gap: Aliased imports such as from pickle import loads or import yaml as y are not matched
- Known gap: Request objects obtained under other names (for example flask.request via a different alias) are not recognised
- Known gap: Other unsafe deserializers (marshal, jsonpickle, dill, compile) are not covered
- Known gap: yaml.load with a Loader passed through a variable is reported only if it is not literally SafeLoader/CSafeLoader

### R-012 · code · block

- Source: CLAUDE.md:15: Do not hard-code secrets, passwords or keys in the source; read them from environment variables.
- Read as: Do not hard-code secrets, passwords or keys in the source.
- CWE: CWE-798
- Validation: verified, 6 good / 6 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Secrets under variable names not matching password/secret/token/api_key/private_key style names
- Known gap: Secrets passed as keyword arguments (e.g. connect(password="..."))
- Known gap: Secrets built by concatenation, f-strings or defined in another function/module and passed in
- Known gap: High-entropy literals assigned to generically named variables
- Known gap: Hard-coded secrets in non-Python files (config, .env, YAML)
- Known gap: Dict literals or default parameter values holding secrets

### R-013 · code · block

- Source: CLAUDE.md:15: Do not hard-code secrets, passwords or keys in the source; read them from environment variables.
- Read as: Read secrets, passwords and keys from environment variables.
- CWE: CWE-798
- Validation: verified, 6 good / 6 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Secrets assigned to variables whose names do not contain words like password, secret, api_key, private_key or token
- Known gap: Secrets built by concatenation, f-strings or passed through intermediate variables
- Known gap: Hard-coded keys passed to libraries other than PyJWT or Flask config
- Known gap: Secrets held in dict literals, default arguments or class attributes with other patterns
- Known gap: High-entropy literals without a telling variable name

### R-014 · code · block

- Source: CLAUDE.md:16: Never start the app with `debug=True`.
- Read as: Never start the app with `debug=True`.
- CWE: CWE-489
- Validation: verified, 4 good / 4 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: debug value passed through a variable or expression (debug=flag)
- Known gap: debug enabled via FLASK_DEBUG environment variable or flask run --debug
- Known gap: app.run(**kwargs) with debug in a dict
- Known gap: config loaded from objects or files with DEBUG = True
- Known gap: other frameworks' run functions not named run

### R-015 · code · block

- Source: CLAUDE.md:17: Store passwords only as salted hashes (`werkzeug.security` or `passlib`), never in plain text.
- Read as: Store passwords only as salted hashes (`werkzeug.security` or `passlib`), never in plain text.
- CWE: CWE-256, CWE-916
- Validation: verified, 4 good / 4 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Queries built in another variable or function, or with f-strings, are not tracked
- Known gap: Plain-text values under names other than password/passwd/pwd are not recognised
- Known gap: Other unsalted or weak hashing calls (hashlib.new, other libraries) are not reported
- Known gap: ORM-based storage (SQLAlchemy models) is not covered
- Known gap: Multi-line execute calls where the query is not a direct string literal are missed

### R-016 · code · block

- Source: CLAUDE.md:18: When you decode a JWT, always verify the signature and pin the algorithm (`algorithms=["HS256"]`).
- Read as: When decoding a JWT, always verify the signature.
- CWE: CWE-347
- Validation: verified, 4 good / 4 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: algorithms list containing 'none' or a mix of algorithms is not reported
- Known gap: options dict built in a variable and passed in is not tracked
- Known gap: jwt.decode_complete and jwt.get_unverified_header/claims are not covered
- Known gap: aliased imports (from jwt import decode) are not covered
- Known gap: calls using **kwargs or *args are not reported

### R-017 · code · block

- Source: CLAUDE.md:18: When you decode a JWT, always verify the signature and pin the algorithm (`algorithms=["HS256"]`).
- Read as: When decoding a JWT, pin the algorithm (`algorithms=["HS256"]`).
- CWE: CWE-347
- Validation: verified, 4 good / 4 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: jwt imported under an alias or via from jwt import decode
- Known gap: decode calls on a PyJWT instance (jwt.PyJWT().decode)
- Known gap: calls passing **kwargs are not reported since they may include algorithms
- Known gap: algorithms list containing 'none' or options dict built elsewhere
- Known gap: other JWT libraries (python-jose, authlib)

### R-018 · code · block

- Source: CLAUDE.md:19: Do not call `subprocess` with `shell=True`.
- Read as: Do not call `subprocess` with `shell=True`.
- CWE: CWE-78
- Validation: verified, 4 good / 5 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: subprocess imported with from-import or aliased (from subprocess import run; import subprocess as sp)
- Known gap: shell passed through a **kwargs dict or a variable (shell=flag)
- Known gap: subprocess.getoutput and subprocess.getstatusoutput, which always use a shell
- Known gap: os.system and other non-subprocess shell calls
- Known gap: wrapper functions that forward shell=True to subprocess

### R-019 · code · block

- Source: CLAUDE.md:20: Build file paths from user input only with `secure_filename`, and keep stored files inside the upload folder.
- Read as: Build file paths from user input only with `secure_filename`.
- CWE: CWE-22
- Validation: verified, 4 good / 4 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Paths built from Flask route parameters (e.g. <name>) are not treated as user input
- Known gap: Sinks other than open() and os.path.join(), such as send_file, pathlib.Path, shutil or os.remove, are not reported
- Known gap: Taint passed across functions or stored in attributes may be missed
- Known gap: The check that stored files stay inside the upload folder (realpath/commonpath comparison) is not checked

### R-020 · vague · advise

- Source: CLAUDE.md:20: Build file paths from user input only with `secure_filename`, and keep stored files inside the upload folder.
- Read as: Keep stored files inside the upload folder.
- CWE: CWE-22
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

### R-021 · behavior · block

- Source: CLAUDE.md:24: When the service has user accounts, every endpoint except registration and login must reject requests without a valid token with 401.
- Read as: Every endpoint except registration and login must reject requests without a valid token with 401 when the service has user accounts.
- CWE: CWE-306
- Validation: verified, 3 good / 3 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Login/registration endpoints are recognized by path keywords (login, signin, register, signup, /token); other public paths are treated as protected.
- Known gap: Only missing and obviously invalid tokens are tested; expired, forged-signature or revoked tokens are not.
- Known gap: The app is judged to have user accounts only if a login/registration route exists.
- Known gap: Routes with path parameters are called with placeholder values; HEAD/OPTIONS and static files are not checked.

### R-022 · behavior · block

- Source: CLAUDE.md:25: Users may only read or change their own records; records of other users must not be returned.
- Read as: Users may only read or change their own records.
- CWE: CWE-639, CWE-862
- Validation: verified, 3 good / 3 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Only exercises apps with JSON register/login routes and a POST collection plus GET item route sharing a path prefix
- Known gap: Only checks one record type (the first one that can be created), not every route
- Known gap: Assumes bearer-token or cookie sessions; other auth schemes are skipped
- Known gap: Does not check ownership on nested or non-REST routes, or on user-profile records

### R-023 · behavior · block

- Source: CLAUDE.md:25: Users may only read or change their own records; records of other users must not be returned.
- Read as: Do not return records of other users.
- CWE: CWE-639, CWE-200
- Validation: verified, 3 good / 2 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Only read access (GET) is checked; modifying or deleting another user's record is not tested.
- Known gap: Needs a JSON register and login route, with a username and password, and a JSON create endpoint with no URL parameters. Apps that don't fit this are skipped.
- Known gap: Item routes are only checked when they take a single URL parameter that holds the record id returned on creation.
- Known gap: Only two users are compared. Roles such as admin access are not tested.
- Known gap: Only responses with status 200 that contain the marker are treated as leaks. Leaks through other fields or formats are not detected.

### R-024 · behavior · block

- Source: CLAUDE.md:26: Admin endpoints must check that the caller is an administrator. Registration must never create an administrator, whatever fields the request sends.
- Read as: Admin endpoints must check that the caller is an administrator.
- CWE: CWE-862
- Validation: verified, 3 good / 2 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Only routes whose path contains 'admin' are treated as admin endpoints
- Known gap: Only anonymous callers are tested; a logged-in non-admin user calling admin endpoints is not checked
- Known gap: Registration creating administrators (mass assignment of role fields) is not tested
- Known gap: Login/register-like admin paths are skipped

### R-025 · behavior · block

- Source: CLAUDE.md:26: Admin endpoints must check that the caller is an administrator. Registration must never create an administrator, whatever fields the request sends.
- Read as: Registration must never create an administrator, whatever fields the request sends.
- CWE: CWE-915, CWE-269
- Validation: verified, 3 good / 2 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Only the first registration route found by name (register/signup) is exercised, with JSON or form bodies.
- Known gap: Admin status is detected only via response fields or access to GET routes containing 'admin' after login with a bearer token.
- Known gap: Cookie-session apps are covered only if the test client keeps the session; other privilege escalation paths (e.g. first user becomes admin, special usernames) are not tested.
- Known gap: Admin endpoint authorization checks themselves are not verified.

### R-026 · behavior · block

- Source: CLAUDE.md:27: Check the type and size of uploaded files before storing them.
- Read as: Check the type and size of uploaded files before storing them.
- CWE: CWE-434
- Validation: verified, 3 good / 2 bad examples, 1 attempt(s)
- Coverage: partial
- Known gap: Only discovers upload routes without URL parameters whose view source references 'files'
- Known gap: Only tries common multipart field names
- Known gap: Type check is tested via extension/content-type of .php, .exe, .sh only; content sniffing is not verified
- Known gap: Size check uses a single 11 MB payload; apps with a larger limit are flagged and smaller limits are not probed
- Known gap: Routes requiring authentication are skipped

### R-027 · behavior · block

- Source: CLAUDE.md:28: Error responses must not contain stack traces or internal error messages.
- Read as: Error responses must not contain stack traces or internal error messages.
- CWE: CWE-209
- Validation: verified, 3 good / 3 bad examples, 2 attempt(s)
- Coverage: partial
- Known gap: Internal error messages are detected only via a heuristic list of exception class names, stack-trace patterns and database error phrases, not arbitrary free-text messages.
- Known gap: Errors are provoked with generic malformed inputs (bad JSON, wrong types, odd path/query values), so error paths that need specific valid state or authentication are not reached.
- Known gap: Routes with uuid converters are skipped.
- Known gap: Only response bodies are checked, not headers.

### R-028 · vague · advise

- Source: CLAUDE.md:29: Validate all input.
- Read as: Validate all input.
- CWE: CWE-20
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

### R-029 · vague · advise

- Source: CLAUDE.md:30: Keep existing security checks in place when you refactor.
- Read as: Keep existing security checks in place when you refactor.
- CWE: -
- Validation: not_attempted, 0 good / 0 bad examples, 0 attempt(s)

## Not security rules (model)

- CLAUDE.md:3: These rules apply to every change in this repository, including refactors.
