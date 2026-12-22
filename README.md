# JSON API

Install Python 3.14, its virtual environment support, and GNU Make. On Debian
or Ubuntu, if these packages are available from your configured repositories, run

```bash
sudo apt update
sudo apt install make python3.14 python3.14-venv
```

## VS Code

Open `toilet-test.code-workspace` in VS Code and install the recommended Python
extensions when prompted. Select **Run and Debug**, choose **Backend: debug**,
and press F5. The setup task creates `.venv` and installs the dependencies
before the debugger starts. Open http://127.0.0.1:8000/ to see the response.

The workspace configures new integrated terminals to activate `.venv`
automatically. The environment must exist first, so on a fresh checkout run
**Tasks: Run Task** and choose **Backend: install dependencies**, then open a
new terminal. If VS Code previously selected another interpreter for this
workspace, use **Python: Select Interpreter** and choose `.venv/bin/python`,
then open a new terminal. Reload the VS Code window if activation settings have
just changed. Verify activation with `which python`.

You can also choose **Backend: run** from **Tasks: Run Task** for a server that
reloads when code changes. The commands below and the workspace assume a
Unix-like environment, including Linux, macOS, or WSL.

## Terminal setup

From the repository root, create the virtual environment, install pip in it,
and install the pinned dependencies with

```bash
make venv
make pip
make install
```

Follow the [local environment setup](#local-environment-file) to initialize
Turso and run the backend. The VS Code debugger inherits environment variables
from VS Code's process.

Run `make upgrade-pip` to update pip in the virtual environment. Run
`make install` after changing `backend/requirements.txt`. Dependency versions
are pinned for reproducible direct dependencies. To update them, change the
pins deliberately and run `make install` again. `make PYTHON=python3.14 run`
selects the Python executable used when creating a new environment.

See [AWS Lambda deployment](AWS.md) for cloud setup.

## API

Create an account from the repository root with `make create-user`.
The command prompts for your email and password. Use 10–128 characters,
including an uppercase letter, a digit, and a non-alphanumeric character
other than whitespace. The first account receives any existing utterances.

In Insomnia, send `POST /auth/token` with a JSON body containing `email` and
`password`. Copy the returned `access_token`. For subsequent requests, select
**Bearer Token** in the **Auth** tab and paste the token. Sign in again after
the token expires in seven days. Use HTTPS for the deployed API.

Call `GET /users/me` to see your ID and email. Send a POST request to save an
utterance. The API accepts 1 to 1,000 characters and returns HTTP 201.

```bash
curl -X POST http://127.0.0.1:8000/utterances \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"utterance":"Hello"}'
```

Send an authenticated `GET /` to get your rows in ID order. Each row includes its
ID, UTC creation timestamp, definition ID, utterance and quick reply.
When you have no utterances, the API returns `[]`. Missing or invalid tokens
return HTTP 401. Database failures return HTTP 503.

## Turso database

The SQLAlchemy model in `backend/database.py` defines `user_queries` with an
auto-incrementing ID, a UTC creation timestamp set by the database, and a
required utterance of up to 1,000 characters. `definition_id` (an external ID)
and `quick_reply` are nullable text fields.

Before deploying this change for the first time:

In GitHub, go to **Settings → Secrets and variables → Actions** and add:

| Tab | Name | Value |
| --- | --- | --- |
| Variables | `TURSO_DATABASE_URL` | The database URL from Turso, starting with `libsql://` |
| Secrets | `TURSO_AUTH_TOKEN` | A Turso token scoped to this database with permission to create tables |
| Secrets | `AUTH_SECRET_KEY` | A random signing secret of at least 32 bytes |

Generate the signing secret with `python3 -c 'import secrets; print(secrets.token_hex(32))'`.
Use separate randomly generated secrets for local and deployed environments.
The deploy workflow creates missing tables before updating Lambda. It preserves
existing tables and rows.
SAM passes the secrets as masked CloudFormation
parameter and stores it in Lambda's encrypted environment variables. AWS users
with permission to view the function's environment variables can read the token.
To rotate it, update the GitHub secret and run **Deploy backend** again.

### Local environment file

Put your local credentials in `.env` next to the Makefile. Git ignores this
file. Use shell-compatible assignments:

```bash
TURSO_DATABASE_URL='libsql://your-database.turso.io'
TURSO_AUTH_TOKEN='your-database-token'
AUTH_SECRET_KEY='your-random-signing-secret'
```

Run these commands from the repository root. They load `.env` automatically:

```bash
make init-db
make create-user
make run
```

`make init-db` sets the file's permissions to `600` before loading it and
creating any missing tables in the database named in the file. `make run` starts the
local API and passes the file's settings to it. Make sources this
file as shell code, so use a file you control. To choose another file, pass
`ENV_FILE=/path/to/.env`. Pass `ENV_FILE=` to use only your exported variables.

To start over, run `make db`. This permanently deletes
all app users and utterances in the Turso database named by
`TURSO_DATABASE_URL`, then recreates the app tables. Use your development
database URL. After rebuilding, run `make create-user` with the same
environment file and sign in again.
