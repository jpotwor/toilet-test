# Python documentation

- Add docstrings to public classes, functions, and methods when you add or
  change them. Include framework entry points and hooks, such as route handlers,
  validators, migration callbacks, and CLI entry points. Update the docstring
  whenever the behavior it describes changes.
- Start with a plain-English summary. Use a single sentence for simple behavior.
  For more involved code, use Google-style `Args`, `Returns` or `Yields`, and
  `Raises` sections where they add information beyond the signature.
- Explain side effects, ownership rules, and transaction boundaries when callers
  need to know about them. Give private helpers a docstring when their purpose or
  constraints are hard to infer. Use inline comments to explain why an approach
  is necessary.
- Keep FastAPI route docstrings suitable for API clients because they appear in
  the generated API documentation.

For example:

```python
def create_account(email: str) -> int:
    """Save an account and return its ID.

    Args:
        email: The validated, normalized email address.

    Raises:
        ValueError: If the address already belongs to an account.
    """
```
