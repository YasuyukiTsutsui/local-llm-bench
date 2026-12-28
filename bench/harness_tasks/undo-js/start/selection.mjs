// カーソルは { blockId, offset } か null。
export class Selection {
  #value = null;

  get value() {
    return this.#value && { ...this.#value };
  }

  set(value) {
    this.#value = value && { blockId: value.blockId, offset: value.offset };
  }
}
