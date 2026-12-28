import { readFileSync } from "node:fs";
import { run } from "./cli.js";

process.exitCode = run(process.argv.slice(2), {
  readFile: (path) => readFileSync(path, "utf-8"),
  stdout: (s) => process.stdout.write(s),
  stderr: (s) => process.stderr.write(s),
});
