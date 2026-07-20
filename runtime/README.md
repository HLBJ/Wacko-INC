# Bundled Python Runtime

This folder is a packaging target.

For a fully bundled desktop build, `scripts/prepare-desktop-runtime.ps1` copies a local Python runtime into:

```text
runtime/python/python.exe
```

The copied runtime folder is ignored by Git because it can be large and machine-specific.
