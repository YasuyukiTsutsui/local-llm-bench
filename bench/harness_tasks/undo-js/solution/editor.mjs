import { Doc } from './document.mjs';
import { Selection } from './selection.mjs';
import { Emitter } from './events.mjs';
import * as commands from './commands.mjs';
import { History } from './history.mjs';

export class Editor {
  #doc = new Doc();
  #selection = new Selection();
  #events = new Emitter();
  #history;
  #now;
  #depth = 0;
  #typing = null;

  constructor({ limit = 100, now = () => Date.now() } = {}) {
    this.#now = now;
    this.#history = new History(this.#snapshot(), limit);
  }

  get blocks() { return this.#doc.blocks; }
  get selection() { return this.#selection.value; }
  on(name, fn) { return this.#events.on(name, fn); }

  setSelection(blockId, offset) {
    const block = this.#doc.get(blockId);
    if (!Number.isInteger(offset) || offset < 0 || offset > block.text.length) throw new RangeError(`bad offset: ${offset}`);
    this.#selection.set({ blockId, offset });
    this.#typing = null;
  }

  insertText(blockId, offset, text) { return this.#run('insertText', blockId, offset, text); }
  deleteText(blockId, offset, length) { return this.#run('deleteText', blockId, offset, length); }
  addBlock(index, text) { return this.#run('addBlock', index, text); }
  removeBlock(id) { return this.#run('removeBlock', id); }
  moveBlock(id, index) { return this.#run('moveBlock', id, index); }

  #snapshot() { return { blocks: this.#doc.blocks, selection: this.#selection.value }; }

  #restore({ blocks, selection }) {
    for (const b of this.#doc.blocks) this.#doc.remove(b.id);
    blocks.forEach((b, i) => this.#doc.insert(i, b));
    this.#selection.set(selection);
  }

  #run(type, ...args) {
    const before = this.#snapshot();
    const result = commands[type](this.#doc, this.#selection, ...args);
    if (result === false) return result;
    if (this.#depth) return result;
    const [blockId, offset, text] = args;
    const char = type === 'insertText' && text.length === 1;
    const time = this.#now();
    const t = this.#typing;
    const merge = char && t && t.blockId === blockId && t.end === offset && time - t.time <= 1000
      && !(t.space && text !== ' ');
    if (merge) this.#history.amend(this.#snapshot());
    else this.#history.push(before, this.#snapshot());
    this.#typing = char ? { blockId, end: offset + 1, time, space: text === ' ' } : null;
    this.#events.emit('change', { type });
    return result;
  }

  transaction(fn) {
    const before = this.#snapshot();
    this.#typing = null;
    this.#depth++;
    let result;
    try {
      result = fn();
    } catch (error) {
      this.#restore(before);
      throw error;
    } finally {
      this.#depth--;
      this.#typing = null;
    }
    if (!this.#depth && JSON.stringify(before.blocks) !== JSON.stringify(this.#doc.blocks)) {
      this.#history.push(before, this.#snapshot());
      this.#events.emit('change', { type: 'transaction' });
    }
    return result;
  }

  #outside() { if (this.#depth) throw new Error('not allowed in transaction'); }

  #travel(type, state) {
    if (!state) return false;
    this.#typing = null;
    this.#restore(state);
    this.#events.emit('change', { type });
    return true;
  }

  undo() { this.#outside(); return this.#travel('undo', this.#history.undo()); }
  redo(i) { this.#outside(); return this.#travel('redo', this.#history.redo(i)); }
  canUndo() { return this.#history.canUndo(); }
  canRedo() { return this.#history.branches() > 0; }
  redoBranches() { return this.#history.branches(); }
  markSaved() { this.#outside(); this.#typing = null; this.#history.markSaved(); }
  isDirty() { return this.#history.isDirty(); }
}
