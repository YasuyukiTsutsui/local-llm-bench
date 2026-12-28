import { Doc } from './document.mjs';
import { Selection } from './selection.mjs';
import { Emitter } from './events.mjs';
import * as commands from './commands.mjs';

export class Editor {
  #doc = new Doc();
  #selection = new Selection();
  #events = new Emitter();

  get blocks() {
    return this.#doc.blocks;
  }

  get selection() {
    return this.#selection.value;
  }

  on(name, fn) {
    return this.#events.on(name, fn);
  }

  setSelection(blockId, offset) {
    const block = this.#doc.get(blockId);
    if (!Number.isInteger(offset) || offset < 0 || offset > block.text.length) throw new RangeError(`bad offset: ${offset}`);
    this.#selection.set({ blockId, offset });
  }

  insertText(blockId, offset, text) {
    return this.#run('insertText', blockId, offset, text);
  }

  deleteText(blockId, offset, length) {
    return this.#run('deleteText', blockId, offset, length);
  }

  addBlock(index, text) {
    return this.#run('addBlock', index, text);
  }

  removeBlock(id) {
    return this.#run('removeBlock', id);
  }

  moveBlock(id, index) {
    return this.#run('moveBlock', id, index);
  }

  #run(type, ...args) {
    const result = commands[type](this.#doc, this.#selection, ...args);
    if (result !== false) this.#events.emit('change', { type });
    return result;
  }
}
