// 文書への変更。どれも、何も変わらなければ false、変えたら true(addBlock は新しい id)を返す。
function checkOffset(text, offset) {
  if (!Number.isInteger(offset) || offset < 0 || offset > text.length) throw new RangeError(`bad offset: ${offset}`);
}

export function insertText(doc, selection, blockId, offset, text) {
  const block = doc.get(blockId);
  checkOffset(block.text, offset);
  if (typeof text !== 'string') throw new TypeError('text must be a string');
  if (text === '') return false;
  doc.setText(blockId, block.text.slice(0, offset) + text + block.text.slice(offset));
  selection.set({ blockId, offset: offset + text.length });
  return true;
}

export function deleteText(doc, selection, blockId, offset, length) {
  const block = doc.get(blockId);
  checkOffset(block.text, offset);
  if (!Number.isInteger(length) || length < 0 || offset + length > block.text.length) throw new RangeError(`bad length: ${length}`);
  if (length === 0) return false;
  doc.setText(blockId, block.text.slice(0, offset) + block.text.slice(offset + length));
  selection.set({ blockId, offset });
  return true;
}

export function addBlock(doc, selection, index, text = '') {
  if (typeof text !== 'string') throw new TypeError('text must be a string');
  if (!Number.isInteger(index) || index < 0 || index > doc.length) throw new RangeError(`bad index: ${index}`);
  const id = doc.newId();
  doc.insert(index, { id, text });
  selection.set({ blockId: id, offset: 0 });
  return id;
}

export function removeBlock(doc, selection, id) {
  const index = doc.indexOf(id);
  doc.remove(id);
  if (selection.value?.blockId === id) {
    const blocks = doc.blocks;
    if (index > 0) selection.set({ blockId: blocks[index - 1].id, offset: blocks[index - 1].text.length });
    else if (blocks.length) selection.set({ blockId: blocks[0].id, offset: 0 });
    else selection.set(null);
  }
  return true;
}

export function moveBlock(doc, selection, id, index) {
  const from = doc.indexOf(id);
  if (!Number.isInteger(index) || index < 0 || index >= doc.length) throw new RangeError(`bad index: ${index}`);
  if (from === index) return false;
  doc.insert(index, doc.remove(id));
  return true;
}
