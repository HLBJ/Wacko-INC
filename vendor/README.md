# Bundled Local Runtime

This folder is intentionally a packaging target, not a dependency download script.

For the normal v1 thin package, place only the Ollama executable here:

```text
vendor/
  ollama/
    ollama.exe
```

Models are installed separately into `%APPDATA%\wacko-inc-os\ollama-models` with:

```powershell
.\scripts\install-ollama-models.ps1 -Fast
```

For a future fully offline desktop build, you can also place runtime model assets here before packaging:

```text
vendor/
  ollama-models/
    blobs/
    manifests/
```

During development, Wacko Inc OS can use the normal installed `ollama` command and your existing Ollama model store.

The launcher never downloads models automatically. Install them once with:

```powershell
ollama pull qwen2.5:3b
ollama pull qwen2.5-coder:3b
```

If you deliberately want to create an offline model-bundled package later, copy the local model store into this package folder:

```powershell
.\scripts\import-ollama-models.ps1
```

The model store can be many gigabytes. The folder is ignored by Git on purpose.
