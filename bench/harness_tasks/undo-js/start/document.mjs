// 段落(ブロック)の並びを持つ文書。id は一度使ったら再利用しない。
export class Doc {
  #blocks = [];
  #nextId = 1;

  get blocks() {
    return this.#blocks.map(b => ({ ...b }));
  }

  get length() {
    return this.#blocks.length;
  }

  indexOf(id) {
    const i = this.#blocks.findIndex(b => b.id === id);
    if (i < 0) throw new RangeError(`unknown block: ${id}`);
    return i;
  }

  get(id) {
    return { ...this.#blocks[this.indexOf(id)] };
  }

  newId() {
    return `b${this.#nextId++}`;
  }

  insert(index, block) {
    if (!Number.isInteger(index) || index < 0 || index > this.#blocks.length) throw new RangeError(`bad index: ${index}`);
    this.#blocks.splice(index, 0, { ...block });
  }

  remove(id) {
    const [block] = this.#blocks.splice(this.indexOf(id), 1);
    return block;
  }

  setText(id, text) {
    this.#blocks[this.indexOf(id)].text = text;
  }
}
