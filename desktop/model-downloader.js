const http = require("http");

function parseOllamaPullLine(line) {
  const trimmed = (line || "").trim();
  if (!trimmed) {
    return null;
  }
  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed.status !== "string") {
    return null;
  }
  let percent = null;
  if (typeof parsed.total === "number" && typeof parsed.completed === "number" && parsed.total > 0) {
    percent = Math.round((parsed.completed / parsed.total) * 100);
  }
  return { status: parsed.status, percent };
}

function ensureModelsDownloaded(models, options) {
  const { ollamaBaseUrl, requestFn = http.request, onModelStart, onProgress, onModelDone } = options;

  function pullOne(model) {
    return new Promise((resolve, reject) => {
      onModelStart(model);

      let settled = false;
      function fail(message) {
        if (settled) return;
        settled = true;
        const error = new Error(message);
        error.model = model;
        reject(error);
      }
      function succeed() {
        if (settled) return;
        settled = true;
        onModelDone(model);
        resolve();
      }

      const url = new URL("/api/pull", ollamaBaseUrl);
      const req = requestFn(
        {
          hostname: url.hostname,
          port: url.port,
          path: url.pathname,
          protocol: url.protocol,
          method: "POST",
          headers: { "Content-Type": "application/json" },
        },
        (response) => {
          if (response.statusCode < 200 || response.statusCode >= 300) {
            let errorBody = "";
            response.on("data", (chunk) => {
              errorBody += chunk.toString();
            });
            response.on("end", () => {
              fail(
                `Failed to pull model '${model}' (ollama returned HTTP ${response.statusCode}${
                  errorBody ? `: ${errorBody.slice(0, 500)}` : ""
                }).`
              );
            });
            response.on("error", () => {
              fail(`Failed to pull model '${model}' (ollama returned HTTP ${response.statusCode}).`);
            });
            return;
          }

          function processLine(line) {
            const trimmed = (line || "").trim();
            if (!trimmed) {
              return;
            }
            let raw;
            try {
              raw = JSON.parse(trimmed);
            } catch {
              return;
            }
            if (raw && typeof raw.error === "string") {
              fail(`Failed to pull model '${model}': ${raw.error}.`);
              return;
            }
            const parsed = parseOllamaPullLine(trimmed);
            if (parsed) {
              onProgress(model, parsed.status, parsed.percent);
            }
          }

          let buffer = "";
          response.on("data", (chunk) => {
            buffer += chunk.toString();
            const lines = buffer.split("\n");
            buffer = lines.pop();
            for (const line of lines) {
              processLine(line);
            }
          });
          response.on("end", () => {
            processLine(buffer);
            succeed();
          });
          response.on("error", (error) => {
            fail(`Failed to pull model '${model}': ${error.message}.`);
          });
        }
      );

      req.on("error", (error) => {
        fail(`Failed to pull model '${model}': ${error.message}.`);
      });

      req.write(JSON.stringify({ name: model }));
      req.end();
    });
  }

  return models.reduce(
    (chain, model) => chain.then(() => pullOne(model)),
    Promise.resolve()
  );
}

module.exports = { parseOllamaPullLine, ensureModelsDownloaded };
