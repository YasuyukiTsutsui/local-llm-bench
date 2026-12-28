// 端末間で同期する小さなキーと項目の入れ物。
// 今は「届いた順に上書き」するだけで、端末ごとに結果がずれる。
export class Replica {
  constructor(id) {
    this.id = id;
    this.data = {};
    this.ops = [];
  }

  set(key, field, value) {
    const op = { type: 'set', key, field, value };
    this.apply(op);
    return op;
  }

  delete(key) {
    const op = { type: 'delete', key };
    this.apply(op);
    return op;
  }

  apply(op) {
    this.ops.push(op);
    if (op.type === 'delete') delete this.data[op.key];
    else (this.data[op.key] ??= {})[op.field] = op.value;
  }

  get(key) {
    return this.data[key] ?? null;
  }
}
