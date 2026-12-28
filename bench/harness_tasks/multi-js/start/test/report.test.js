import assert from "node:assert/strict";
import { test } from "node:test";
import { run } from "../src/cli.js";

test("合計を表示する", () => {
  let out = "";
  const io = { readFile: (p) => { if (p === "a.csv") return "date,category,amount,memo\n2026-06-01,食費,100,\n"; throw Object.assign(new Error(), { code: "ENOENT" }); }, stdout: (s) => (out += s), stderr: () => {} };
  assert.equal(run(["report", "--month", "2026-06", "--data", "a.csv"], io), 0);
  assert.match(out, /合計  ¥100\n$/);
});
