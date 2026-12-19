"""Scaffold smoke tests verifying the edge package layout is importable."""


def test_sentra_package_imports() -> None:
    import sentra  # noqa: F401
    import sentra.hw  # noqa: F401
    import sentra.vision  # noqa: F401
