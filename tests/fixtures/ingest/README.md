# Ingest fixtures

`tests/test_ingest.py` builds deterministic compressed mini-volumes in each
test's temporary directory. The generated fixture includes true 1000x1000 and
800x800 VICAR payloads while keeping source control free of opaque binary data.
