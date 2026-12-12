# Target app — correct version

A tiny shop app (`src/shop.py`) with three functions, each covered
by tests in `tests/test_shop.py`. All tests pass on this clean copy.

The agent never works on this copy directly. It copies it to a
disposable directory, seeds one bug into it (see
`examples/bug-*/bug.yaml`), and works there.
