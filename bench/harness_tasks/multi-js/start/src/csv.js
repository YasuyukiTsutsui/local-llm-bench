import { AppError } from "./errors.js";

export function parseExpenses(text) {
  const [header, ...rows] = text.replace(/^﻿/, "").split(/\r?\n/);
  if (header !== "date,category,amount,memo") throw new AppError("E_DATA", "見出しが違います");
  return rows
    .map((row, index) => ({ row, number: index + 2 }))
    .filter(({ row }) => row.trim() !== "")
    .map(({ row, number }) => {
      const [date, category, amount, ...memo] = row.split(",");
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !category || !/^-?\d+$/.test(amount ?? "")) {
        throw new AppError("E_DATA", `${number}行目が読めません`);
      }
      return { date, category, amount: Number(amount), memo: memo.join(",") };
    });
}
