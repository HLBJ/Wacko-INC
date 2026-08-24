const assert = require("assert");
const { parseOllamaPullLine } = require("./model-downloader");

function run() {
  // A manifest-pulling status line, no byte progress yet.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling manifest"}'),
    { status: "pulling manifest", percent: null }
  );

  // A layer-downloading line with byte progress.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling 8934d96d3f08","total":1000,"completed":250}'),
    { status: "pulling 8934d96d3f08", percent: 25 }
  );

  // Completed layer.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling 8934d96d3f08","total":1000,"completed":1000}'),
    { status: "pulling 8934d96d3f08", percent: 100 }
  );

  // A terminal success line.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"success"}'),
    { status: "success", percent: null }
  );

  // Blank lines (ollama emits these between JSON lines sometimes) are ignored.
  assert.strictEqual(parseOllamaPullLine(""), null);
  assert.strictEqual(parseOllamaPullLine("   "), null);

  // Non-JSON garbage (should never happen, but must not throw) is ignored.
  assert.strictEqual(parseOllamaPullLine("not json at all"), null);

  // total present but zero must not divide-by-zero into NaN/Infinity.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling manifest","total":0,"completed":0}'),
    { status: "pulling manifest", percent: null }
  );

  console.log("model-downloader.test.js: all assertions passed");
}

async function runAsyncTests() {
  const { ensureModelsDownloaded } = require("./model-downloader");

  // Fake http.IncomingMessage-like response.
  function makeFakeResponse(statusCode) {
    const listeners = { data: [], end: [], error: [] };
    return {
      statusCode,
      on(event, cb) {
        if (listeners[event]) listeners[event].push(cb);
      },
      emitData(chunk) {
        listeners.data.forEach((cb) => cb(Buffer.from(chunk)));
      },
      emitEnd() {
        listeners.end.forEach((cb) => cb());
      },
      emitError(error) {
        listeners.error.forEach((cb) => cb(error));
      },
    };
  }

  // Fake http.ClientRequest-like request object.
  function makeFakeRequest() {
    const listeners = { error: [] };
    return {
      written: [],
      ended: false,
      on(event, cb) {
        if (listeners[event]) listeners[event].push(cb);
      },
      write(chunk) {
        this.written.push(chunk);
      },
      end() {
        this.ended = true;
      },
      emitError(error) {
        listeners.error.forEach((cb) => cb(error));
      },
    };
  }

  // Fake requestFn: simulates a successful two-model pull with progress lines.
  function makeFakeRequestFn(scriptByModel) {
    return function fakeRequestFn(options, callback) {
      const body = [];
      const req = makeFakeRequest();
      const originalWrite = req.write.bind(req);
      req.write = (chunk) => {
        body.push(chunk);
        originalWrite(chunk);
      };
      setImmediate(() => {
        const parsedBody = JSON.parse(body.join(""));
        const model = parsedBody.name;
        const lines = scriptByModel[model] || [];
        const response = makeFakeResponse(200);
        callback(response);
        setImmediate(() => {
          for (const line of lines) {
            response.emitData(line + "\n");
          }
          response.emitEnd();
        });
      });
      return req;
    };
  }

  const progressEvents = [];
  const started = [];
  const done = [];

  await ensureModelsDownloaded(["model-a", "model-b"], {
    ollamaBaseUrl: "http://127.0.0.1:11434",
    requestFn: makeFakeRequestFn({
      "model-a": ['{"status":"pulling manifest"}', '{"status":"success"}'],
      "model-b": ['{"status":"pulling manifest"}', '{"status":"success"}'],
    }),
    onModelStart: (model) => started.push(model),
    onProgress: (model, status, percent) => progressEvents.push({ model, status, percent }),
    onModelDone: (model) => done.push(model),
  });

  assert.deepStrictEqual(started, ["model-a", "model-b"]);
  assert.deepStrictEqual(done, ["model-a", "model-b"]);
  assert.strictEqual(progressEvents.length, 4);
  assert.strictEqual(progressEvents[0].model, "model-a");
  assert.strictEqual(progressEvents[0].status, "pulling manifest");

  // Failure case: model-a fails, model-b must never start.
  const failStarted = [];
  let caughtError = null;
  try {
    await ensureModelsDownloaded(["model-a", "model-b"], {
      ollamaBaseUrl: "http://127.0.0.1:11434",
      requestFn: function fakeFailingRequestFn(options, callback) {
        const body = [];
        const req = makeFakeRequest();
        const originalWrite = req.write.bind(req);
        req.write = (chunk) => {
          body.push(chunk);
          originalWrite(chunk);
        };
        setImmediate(() => {
          const parsedBody = JSON.parse(body.join(""));
          failStarted.push(parsedBody.name);
          const response = makeFakeResponse(200);
          callback(response);
          setImmediate(() => {
            response.emitData(JSON.stringify({ error: "model not found" }) + "\n");
            response.emitEnd();
          });
        });
        return req;
      },
      onModelStart: () => {},
      onProgress: () => {},
      onModelDone: () => {},
    });
  } catch (error) {
    caughtError = error;
  }
  assert.ok(caughtError, "expected ensureModelsDownloaded to reject on a failing pull");
  assert.ok(caughtError.message.includes("model-a"), "error message should name the failing model");
  assert.strictEqual(caughtError.model, "model-a", "error.model should name the failing model");
  assert.deepStrictEqual(failStarted, ["model-a"], "model-b must not be attempted after model-a fails");

  console.log("model-downloader.test.js: async assertions passed");
}

runAsyncTests().then(() => run()).catch((error) => {
  console.error(error);
  process.exit(1);
});
