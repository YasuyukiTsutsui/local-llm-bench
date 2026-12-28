export function yen(amount) {
  return `${amount < 0 ? "-" : ""}¥${Math.abs(amount).toLocaleString("en-US")}`;
}
