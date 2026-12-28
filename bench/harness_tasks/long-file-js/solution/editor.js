// テキストエディタの本体。画面の描画は持たない。
//
// 位置は { line, col }(どちらも0始まり)。選択は anchor(始点)と cursor(終点)の組で、
// anchor が null なら選択なし。
// 中身を変える操作はすべて _edit() を通す。_edit() は読み取り専用の確認、undo の記録、
// 版番号の更新、検索結果の破棄、変更の通知、マクロの記録をまとめて受け持つ。

const INDENT = "  ";

export class Editor {
  constructor(text = "", options = {}) {
    this.lines = String(text).split("\n");
    this.cursor = { line: 0, col: 0 };
    this.anchor = null;
    this.readOnly = Boolean(options.readOnly);
    this.maxUndo = options.maxUndo ?? 100;
    this.bookmarks = new Set();
    this.folds = []; // { start, end } 行番号。start の行は見え、start+1..end は隠れる
    this.revision = 0;
    this._nextRevision = 1;
    this._savedRevision = 0;
    this._undo = [];
    this._redo = [];
    this._listeners = [];
    this._matches = null;
    this._query = "";
    this._transaction = null;
    this._recording = null;
    this._macro = [];
    this._playing = false;
  }

  // ---- 参照 -------------------------------------------------------------

  getText() {
    return this.lines.join("\n");
  }

  get lineCount() {
    return this.lines.length;
  }

  _clamp(pos) {
    const line = Math.max(0, Math.min(pos.line, this.lines.length - 1));
    const col = Math.max(0, Math.min(pos.col, this.lines[line].length));
    return { line, col };
  }

  // ---- カーソルと選択 ---------------------------------------------------

  setCursor(line, col) {
    this.cursor = this._clamp({ line, col });
    this.anchor = null;
    this._reveal(this.cursor.line);
  }

  select(anchor, head) {
    this.anchor = this._clamp(anchor);
    this.cursor = this._clamp(head);
    this._reveal(this.cursor.line);
  }

  selectionRange() {
    if (!this.anchor) return null;
    const a = this.anchor;
    const b = this.cursor;
    const forward = a.line < b.line || (a.line === b.line && a.col <= b.col);
    const [start, end] = forward ? [a, b] : [b, a];
    if (start.line === end.line && start.col === end.col) return null;
    return { start: { ...start }, end: { ...end } };
  }

  // 行単位の操作の対象。選択の終わりが行頭(col 0)なら、その行は含めない。
  _selectedLines() {
    const range = this.selectionRange();
    if (!range) return { first: this.cursor.line, last: this.cursor.line };
    let last = range.end.line;
    if (range.end.col === 0 && last > range.start.line) last -= 1;
    return { first: range.start.line, last };
  }

  // ---- 編集の共通処理 ---------------------------------------------------

  _snapshot() {
    return {
      lines: [...this.lines],
      cursor: { ...this.cursor },
      anchor: this.anchor ? { ...this.anchor } : null,
      bookmarks: [...this.bookmarks],
      folds: this.folds.map((f) => ({ ...f })),
      revision: this.revision,
    };
  }

  _restore(snapshot) {
    this.lines = [...snapshot.lines];
    this.cursor = { ...snapshot.cursor };
    this.anchor = snapshot.anchor ? { ...snapshot.anchor } : null;
    this.bookmarks = new Set(snapshot.bookmarks);
    this.folds = snapshot.folds.map((f) => ({ ...f }));
    this.revision = snapshot.revision;
    this._matches = null;
  }

  _pushUndo(snapshot) {
    this._undo.push(snapshot);
    if (this._undo.length > this.maxUndo) this._undo.shift();
  }

  _emit(type) {
    const event = { type, revision: this.revision };
    for (const listener of [...this._listeners]) listener(event);
  }

  _edit(name, args, change) {
    if (this.readOnly) throw new Error("read only");
    const before = this._snapshot();
    if (change() === false) return false;
    if (this._transaction) {
      this._transaction.changed = true;
    } else {
      this._pushUndo(before);
    }
    this._redo = [];
    this.revision = this._nextRevision++;
    this._matches = null;
    if (this._recording && !this._playing) this._recording.push({ name, args });
    if (!this._transaction) this._emit(name);
    return true;
  }

  // at 行目より後ろが delta 行増減したときに、しおりと折りたたみを直す。
  _shiftLines(at, delta) {
    if (delta === 0) return;
    const marks = [];
    for (const line of this.bookmarks) {
      if (line <= at) marks.push(line);
      else if (delta > 0 || line > at - delta) marks.push(line + delta);
    }
    this.bookmarks = new Set(marks);
    this.folds = this.folds
      .map((f) => ({
        start: f.start > at ? Math.max(at, f.start + delta) : f.start,
        end: f.end > at ? Math.max(at, f.end + delta) : f.end,
      }))
      .filter((f) => f.end > f.start);
  }

  _removeRange(start, end) {
    const head = this.lines[start.line].slice(0, start.col);
    const tail = this.lines[end.line].slice(end.col);
    this.lines.splice(start.line, end.line - start.line + 1, head + tail);
    this._shiftLines(start.line, start.line - end.line);
    this.cursor = { ...start };
    this.anchor = null;
  }

  _insertText(text) {
    const { line, col } = this.cursor;
    const head = this.lines[line].slice(0, col);
    const tail = this.lines[line].slice(col);
    const parts = text.split("\n");
    const added = parts.length - 1;
    const lastLength = parts[added].length;
    parts[0] = head + parts[0];
    parts[added] += tail;
    this.lines.splice(line, 1, ...parts);
    this._shiftLines(col === 0 && added > 0 ? line - 1 : line, added);
    this.cursor = { line: line + added, col: added ? lastLength : col + lastLength };
  }

  // ---- 文字の編集 -------------------------------------------------------

  insert(text) {
    return this._edit("insert", [text], () => {
      const range = this.selectionRange();
      if (!range && text === "") return false;
      if (range) this._removeRange(range.start, range.end);
      this.anchor = null;
      this._insertText(String(text));
    });
  }

  backspace() {
    return this._edit("backspace", [], () => {
      const range = this.selectionRange();
      if (range) return this._removeRange(range.start, range.end);
      const { line, col } = this.cursor;
      if (col > 0) return this._removeRange({ line, col: col - 1 }, { line, col });
      if (line === 0) return false;
      return this._removeRange({ line: line - 1, col: this.lines[line - 1].length }, { line, col: 0 });
    });
  }

  // ---- 行の編集 ---------------------------------------------------------

  deleteLines() {
    return this._edit("deleteLines", [], () => {
      const { first, last } = this._selectedLines();
      if (this.lines.length === 1 && this.lines[0] === "") return false;
      this.lines.splice(first, last - first + 1);
      if (this.lines.length === 0) this.lines = [""];
      this._shiftLines(first - 1, -(last - first + 1));
      this.cursor = this._clamp({ line: first, col: this.cursor.col });
      this.anchor = null;
    });
  }

  duplicateLines() {
    return this._edit("duplicateLines", [], () => {
      const { first, last } = this._selectedLines();
      const count = last - first + 1;
      this.lines.splice(last + 1, 0, ...this.lines.slice(first, last + 1));
      this._shiftLines(last, count);
      this.cursor = this._clamp({ line: this.cursor.line + count, col: this.cursor.col });
      if (this.anchor) this.anchor = this._clamp({ line: this.anchor.line + count, col: this.anchor.col });
    });
  }

  moveLines(delta) {
    if (delta !== 1 && delta !== -1) throw new RangeError("delta");
    return this._edit("moveLines", [delta], () => {
      let { first, last } = this._selectedLines();
      for (const f of this.folds) {
        if (f.start <= last && f.end >= first) {
          first = Math.min(first, f.start);
          last = Math.max(last, f.end);
        }
      }
      let near = delta < 0 ? first - 1 : last + 1;
      if (near < 0 || near >= this.lines.length) return false;
      const other = this.folds.find((f) => near >= f.start && near <= f.end);
      const [from, to] = other ? [other.start, other.end] : [near, near];
      const size = to - from + 1;
      const count = last - first + 1;
      const map = (line) => {
        if (line >= first && line <= last) return line + delta * size;
        if (line >= from && line <= to) return line - delta * count;
        return line;
      };
      const lines = [...this.lines];
      this.lines.forEach((text, i) => (lines[map(i)] = text));
      const range = this.selectionRange();
      const move = (pos) => {
        if (range && pos.col === 0 && pos.line === last + 1 && range.end.line === pos.line && range.end.col === 0) {
          const line = pos.line + delta * size;
          return line >= lines.length ? { line: lines.length - 1, col: lines.at(-1).length } : { line, col: 0 };
        }
        return { line: map(pos.line), col: pos.col };
      };
      this.cursor = move(this.cursor);
      if (this.anchor) this.anchor = move(this.anchor);
      this.lines = lines;
      this.bookmarks = new Set([...this.bookmarks].map(map));
      this.folds = this.folds.map((f) => ({ start: map(f.start), end: map(f.end) })).sort((a, b) => a.start - b.start);
    });
  }

  joinLines() {
    return this._edit("joinLines", [], () => {
      const { line } = this.cursor;
      if (line === this.lines.length - 1) return false;
      const head = this.lines[line].replace(/\s+$/, "");
      const tail = this.lines[line + 1].replace(/^\s+/, "");
      this.lines.splice(line, 2, head && tail ? `${head} ${tail}` : head + tail);
      this._shiftLines(line, -1);
      this.cursor = { line, col: head.length };
      this.anchor = null;
    });
  }

  indent() {
    return this._edit("indent", [], () => {
      const { first, last } = this._selectedLines();
      for (let i = first; i <= last; i++) this.lines[i] = INDENT + this.lines[i];
      this.cursor.col += INDENT.length;
      if (this.anchor) this.anchor.col += INDENT.length;
    });
  }

  outdent() {
    return this._edit("outdent", [], () => {
      const { first, last } = this._selectedLines();
      let changed = false;
      for (let i = first; i <= last; i++) {
        const removed = this.lines[i].match(/^ {0,2}/)[0].length;
        if (!removed) continue;
        changed = true;
        this.lines[i] = this.lines[i].slice(removed);
        if (this.cursor.line === i) this.cursor.col = Math.max(0, this.cursor.col - removed);
        if (this.anchor?.line === i) this.anchor.col = Math.max(0, this.anchor.col - removed);
      }
      return changed;
    });
  }

  // ---- 検索と置換 -------------------------------------------------------

  find(query) {
    this._query = String(query);
    this._matches = null;
    return this.matches();
  }

  matches() {
    if (this._matches) return this._matches;
    const found = [];
    if (this._query) {
      this.lines.forEach((text, line) => {
        let col = text.indexOf(this._query);
        while (col !== -1) {
          found.push({ line, col });
          col = text.indexOf(this._query, col + this._query.length);
        }
      });
    }
    this._matches = found;
    return found;
  }

  replaceAll(query, replacement) {
    return this._edit("replaceAll", [query, replacement], () => {
      if (!query) return false;
      const text = this.getText();
      if (!text.includes(query)) return false;
      const before = this.lines.length;
      this.lines = text.split(query).join(replacement).split("\n");
      if (this.lines.length !== before) {
        this.bookmarks.clear();
        this.folds = [];
      }
      this.cursor = this._clamp(this.cursor);
      this.anchor = null;
    });
  }

  // ---- しおり -----------------------------------------------------------

  toggleBookmark(line = this.cursor.line) {
    if (line < 0 || line >= this.lines.length) return false;
    if (!this.bookmarks.delete(line)) this.bookmarks.add(line);
    return true;
  }

  getBookmarks() {
    return [...this.bookmarks].sort((a, b) => a - b);
  }

  // ---- 折りたたみ -------------------------------------------------------

  fold(start, end) {
    if (start < 0 || end >= this.lines.length || end <= start) return false;
    const overlaps = this.folds.some((f) => start <= f.end && end >= f.start);
    if (overlaps) return false;
    this.folds.push({ start, end });
    this.folds.sort((a, b) => a.start - b.start);
    if (this.cursor.line > start && this.cursor.line <= end) this.setCursor(start, this.cursor.col);
    return true;
  }

  unfold(start) {
    const count = this.folds.length;
    this.folds = this.folds.filter((f) => f.start !== start);
    return this.folds.length < count;
  }

  _reveal(line) {
    this.folds = this.folds.filter((f) => !(line > f.start && line <= f.end));
  }

  visibleLines() {
    const hidden = (i) => this.folds.some((f) => i > f.start && i <= f.end);
    return this.lines.map((text, line) => ({ line, text })).filter((row) => !hidden(row.line));
  }

  // ---- undo / redo ------------------------------------------------------

  transaction(work) {
    if (this._transaction) return work();
    const before = this._snapshot();
    this._transaction = { changed: false };
    try {
      return work();
    } finally {
      const { changed } = this._transaction;
      this._transaction = null;
      if (changed) {
        this._pushUndo(before);
        this._emit("transaction");
      }
    }
  }

  undo() {
    if (this.readOnly || !this._undo.length) return false;
    this._redo.push(this._snapshot());
    this._restore(this._undo.pop());
    this._emit("undo");
    return true;
  }

  redo() {
    if (this.readOnly || !this._redo.length) return false;
    this._pushUndo(this._snapshot());
    this._restore(this._redo.pop());
    this._emit("redo");
    return true;
  }

  // ---- 通知、保存状態、マクロ ------------------------------------------

  onChange(listener) {
    this._listeners.push(listener);
    return () => {
      this._listeners = this._listeners.filter((l) => l !== listener);
    };
  }

  markSaved() {
    this._savedRevision = this.revision;
  }

  isModified() {
    return this.revision !== this._savedRevision;
  }

  startRecording() {
    this._recording = [];
  }

  stopRecording() {
    this._macro = this._recording ?? this._macro;
    this._recording = null;
    return this._macro.length;
  }

  playMacro() {
    if (!this._macro.length) return false;
    this._playing = true;
    try {
      this.transaction(() => {
        for (const step of this._macro) this[step.name](...step.args);
      });
    } finally {
      this._playing = false;
    }
    return true;
  }
}
