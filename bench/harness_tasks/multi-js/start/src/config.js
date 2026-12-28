import { AppError } from "./errors.js";

const DEFAULTS = { dataFile: "data/expenses.csv", format: "text" };

export function loadConfig(io, path) {
  let text;
  try {
    text = io.readFile(path ?? "kakeibo.config.json");
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    if (path) throw new AppError("E_NO_FILE", `ファイルがありません: ${path}`);
    return { ...DEFAULTS };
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
  return { ...DEFAULTS, ...data };
}
