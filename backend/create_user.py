from getpass import getpass
import sys

import libsql
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from auth import Email, password_hash, validate_new_password
from database import User, UserQuery, get_engine


def create_user(email: str, hashed_password: str) -> int:
    """Insert an account and return its new ID.

    The first account also receives every unowned utterance in the same
    transaction. The write lock keeps concurrent calls from both going
    through the first-account path.

    Args:
        email: The validated, normalized email address.
        hashed_password: The Argon2 password hash to store.

    Raises:
        ValueError: If the email already belongs to an account or Turso
            configuration is invalid.
    """
    with get_engine().begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        if connection.scalar(select(User.id).where(User.email == email)) is not None:
            raise ValueError("An account already exists for that email.")
        first_user = connection.scalar(select(func.count()).select_from(User)) == 0
        connection.execute(insert(User).inline().values(email=email, password_hash=hashed_password))
        user_id = connection.execute(select(User.id).where(User.email == email)).scalar_one()
        if first_user:
            connection.execute(
                update(UserQuery).where(UserQuery.user_id.is_(None)).values(user_id=user_id)
            )
        return user_id


def main() -> None:
    """Prompt for account credentials in a terminal and create the user in Turso."""
    if not sys.stdin.isatty():
        raise SystemExit("Run make create-user in an interactive terminal.")
    try:
        email = TypeAdapter(Email).validate_python(input("Email: ").strip())
        password = getpass("Password: ")
        validate_new_password(password)
        if password != getpass("Confirm password: "):
            raise ValueError("Passwords do not match.")
        user_id = create_user(email, password_hash.hash(password))
    except ValidationError:
        raise SystemExit("Enter a valid email address.") from None
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Account creation cancelled.") from None
    except (SQLAlchemyError, libsql.Error):
        raise SystemExit("Could not create account. Check Turso settings and run make init-db.") from None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(f"Created user {user_id}.")


if __name__ == "__main__":
    main()
