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
  const out = { command, budgets: [] };
  for (let i = 0; i < rest.length; i += 2) {
    if (rest[i] === "--budget" || rest[i] === "--warn-at") {
      const value = rest[i + 1];
      if (value === undefined || value.startsWith("--")) throw new AppError("E_USAGE", `値がありません: ${rest[i]}`);
      if (rest[i] === "--budget") {
        const match = /^([^=]+)=(\d+)$/.exec(value);
        if (!match) throw new AppError("E_USAGE", "--budget は カテゴリ=金額 で指定してください");
        out.budgets.push([match[1], Number(match[2])]);
      } else {
        if (!/^\d+$/.test(value) || value < 1 || value > 100) throw new AppError("E_USAGE", "--warn-at は 1〜100 です");
        out.warnAt = Number(value);
      }
      continue;
    }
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
