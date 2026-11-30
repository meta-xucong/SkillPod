"""Standalone operator executable. Never distributed with the customer USB."""
from skillhub.issuer import main

if __name__ == "__main__":
    raise SystemExit(main())
