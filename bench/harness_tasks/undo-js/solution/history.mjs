// 状態の木。node.before は親から来る直前の状態(選択位置を含む)。
export class History {
  #current;
  #saved;
  #limit;

  constructor(initial, limit) {
    this.#current = { parent: null, after: initial, before: null, children: [], last: null };
    this.#saved = this.#current;
    this.#limit = limit;
  }

  push(before, after) {
    const node = { parent: this.#current, before, after, children: [], last: null };
    this.#current.children.push(node);
    this.#current.last = node;
    this.#current = node;
    let depth = 0;
    let child = node;
    for (let n = node; n.parent; n = n.parent) {
      depth++;
      child = n;
    }
    if (depth > this.#limit) child.parent = null;
  }

  amend(after) { this.#current.after = after; }

  canUndo() { return this.#current.parent !== null; }
  branches() { return this.#current.children.length; }

  undo() {
    const node = this.#current;
    if (!node.parent) return null;
    node.parent.last = node;
    this.#current = node.parent;
    return node.before;
  }

  redo(i) {
    const node = i === undefined ? this.#current.last : this.#current.children[i];
    if (!node) return null;
    this.#current.last = node;
    this.#current = node;
    return node.after;
  }

  markSaved() { this.#saved = this.#current; }
  isDirty() { return this.#current !== this.#saved; }
}
