import { AppError } from "./errors.js";

const OPTIONS = {
  "--month": "month",
  "--format": "format",
  "--data": "data",
  "--config": "config",
};

export function parseArgs(argv) {
  const [command, ...rest] = argv;
  if (command !== "report") throw new AppError("E_USAGE", "使い方: report --month YYYY-MM");
  const out = { command };
  for (let i = 0; i < rest.length; i += 2) {
    const key = OPTIONS[rest[i]];
    if (!key) throw new AppError("E_USAGE", `知らない引数です: ${rest[i]}`);
    if (rest[i + 1] === undefined || rest[i + 1].startsWith("--")) {
      throw new AppError("E_USAGE", `値がありません: ${rest[i]}`);
    }
    out[key] = rest[i + 1];
  }
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(out.month ?? "")) {
    throw new AppError("E_USAGE", "--month は YYYY-MM で指定してください");
  }
  return out;
}
