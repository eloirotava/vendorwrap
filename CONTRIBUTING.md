# Contributing

Contributions are welcome: new platform fixes, entries for the API table
in `docs/guide.md`, and new wrappers.

- **Bugs and questions:** open an issue. Include the kernel version, the
  SoC/host controller, the vendor driver and its version, and `dmesg`.
- **Platform & API shims:** add them to a header under `include/vendorwrap/`
  with a comment stating the kernel version or platform assumption that broke,
  and extend `tests/kmod/vw_test.c` so CI compiles and loads it with `-Werror`.
- **CLI scanner & scaffolder (`vendorwrap/`):** keep runtime dependencies to
  the Python standard library; add unit tests in `tests/test_vendorwrap.py`
  and run `python3 -m unittest discover -s tests -v`.
- **Wrappers:** keep the vendor tree untouched; put every change in
  `compat/` or in small, one-purpose patches. Open an issue or a pull
  request to have it listed in `examples/`.
- **Style:** kernel coding style; `scripts/checkpatch.pl` should not
  complain about new code.

By contributing you agree that your contribution is licensed under
GPL-2.0.
