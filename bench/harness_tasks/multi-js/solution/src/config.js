import { AppError } from "./errors.js";

const DEFAULTS = { dataFile: "data/expenses.csv", format: "text" };
const isCount = (v) => Number.isInteger(v) && v >= 0;

export function loadConfig(io, path) {
  let text;
  try {
    text = io.readFile(path ?? "kakeibo.config.json");
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    if (path) throw new AppError("E_NO_FILE", `ファイルがありません: ${path}`);
    return { ...DEFAULTS, budgets: {}, warnAt: 80 };
  }
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new AppError("E_CONFIG", "設定ファイルが JSON ではありません");
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new AppError("E_CONFIG", "設定ファイルの形が違います");
  }
  for (const key of Object.keys(DEFAULTS)) {
    if (key in data && typeof data[key] !== "string") throw new AppError("E_CONFIG", `${key} は文字列にしてください`);
  }
  const { budgets = {}, warnAt = 80 } = data;
  if (!budgets || typeof budgets !== "object" || Array.isArray(budgets) || !Object.values(budgets).every(isCount)) {
    throw new AppError("E_CONFIG", "budgets の形が違います");
  }
  if (!Number.isInteger(warnAt) || warnAt < 1 || warnAt > 100) throw new AppError("E_CONFIG", "warnAt は 1〜100 です");
  return { ...DEFAULTS, ...data, budgets, warnAt };
}
