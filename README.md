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

Send a POST request to save an utterance. The API accepts 1 to 1,000 characters
and responds with HTTP 201 and the saved utterance.

```bash
curl -X POST http://127.0.0.1:8000/utterances \
  -H 'Content-Type: application/json' \
  -d '{"utterance":"Hello"}'
```

Open [the root endpoint](http://127.0.0.1:8000/) to get all rows in ID order, or
open [the API documentation](http://127.0.0.1:8000/docs). Each row includes its
ID, UTC creation timestamp, definition ID, utterance and quick reply.
An empty table returns `[]`. Both endpoints return HTTP 503 if Turso is
unavailable. The deployed endpoints are public, so anyone with the URL can
read and add entries.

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

The deploy workflow connects to Turso and creates the table if it is missing
before updating Lambda. SAM passes the token as a masked CloudFormation
parameter and stores it in Lambda's encrypted environment variables. AWS users
with permission to view the function's environment variables can read the token.
To rotate it, update the GitHub secret and run **Deploy backend** again.

### Local environment file

To keep local credentials outside the repository, create a file such as
`~/.config/toilet-test/.env`. Use shell-compatible assignments:

```bash
TURSO_DATABASE_URL='libsql://your-database.turso.io'
TURSO_AUTH_TOKEN='your-database-token'
```

Pass the file to either command from the repository root:

```bash
make init-db ENV_FILE="$HOME/.config/toilet-test/.env"
make run ENV_FILE="$HOME/.config/toilet-test/.env"
```

`make init-db` sets the file's permissions to `600` before loading it and
creating the table in the database named in the file. `make run` starts the
local API and passes the file's settings to it. Make sources this
file as shell code, so use a file you control. If you already exported the
variables in your shell, omit `ENV_FILE`.
