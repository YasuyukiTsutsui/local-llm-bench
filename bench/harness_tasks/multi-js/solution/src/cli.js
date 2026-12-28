import { parseArgs } from "./args.js";
import { loadConfig } from "./config.js";
import { parseExpenses } from "./csv.js";
import { AppError } from "./errors.js";
import { renderJson } from "./json.js";
import { summarize } from "./summary.js";
import { renderText } from "./text.js";

const RENDERERS = { text: renderText, json: renderJson };

function read(io, path) {
  try {
    return io.readFile(path);
  } catch (error) {
    if (error.code === "ENOENT") throw new AppError("E_NO_FILE", `ファイルがありません: ${path}`);
    throw error;
  }
}

export function run(argv, io) {
  try {
    const args = parseArgs(argv);
    const config = loadConfig(io, args.config);
    const format = args.format ?? config.format;
    if (!Object.hasOwn(RENDERERS, format)) {
      throw new AppError(args.format ? "E_USAGE" : "E_CONFIG", `知らない形式です: ${format}`);
    }
    const expenses = parseExpenses(read(io, args.data ?? config.dataFile));
    const budgets = new Map([...Object.entries(config.budgets), ...args.budgets]);
    io.stdout(RENDERERS[format](summarize(expenses, args.month, budgets, args.warnAt ?? config.warnAt)));
    return 0;
  } catch (error) {
    if (!(error instanceof AppError)) throw error;
    io.stderr(`error[${error.code}]: ${error.message}\n`);
    return error.code.startsWith("E_USAGE") ? 2 : 1;
  }
}
