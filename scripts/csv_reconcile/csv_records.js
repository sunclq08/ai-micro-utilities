// Shared by the R&D calculator and both editions of the offline reconciler.
const CsvRecords = (() => {
  function parse(text, { language = 'en', keepEmptyRows = false } = {}) {
    const records = [];
    let line = 1;
    let recordLine = line;
    let cells = [];
    let value = '';
    let state = 'start';
    let quotedField = false;

    function finishRecord() {
      cells.push(value);
      if (cells.some((cell) => cell.trim()) || (keepEmptyRows && (cells.length > 1 || quotedField))) {
        records.push({ line: recordLine, cells });
      }
      cells = [];
      value = '';
      state = 'start';
      quotedField = false;
    }

    for (let index = 0; index < text.length; index++) {
      const character = text[index];
      const newline = character === '\n' || character === '\r';
      if (newline && character === '\r' && text[index + 1] === '\n') index++;
      if (state === 'quoted') {
        if (character === '"') {
          if (text[index + 1] === '"') {
            value += '"';
            index++;
          } else state = 'closed';
        } else value += newline ? '\n' : character;
      } else if (newline) {
        finishRecord();
        recordLine = line + 1;
      } else if (character === ',') {
        cells.push(value);
        value = '';
        state = 'start';
      } else if (character === '"' && state === 'start') {
        state = 'quoted';
        quotedField = true;
      } else if (character === '"' || state === 'closed') {
        throw new Error(language === 'ko'
          ? `CSV ${line}행의 따옴표를 확인하세요.`
          : `Unexpected quote or text after a closing quote at line ${line}.`);
      } else {
        value += character;
        state = 'plain';
      }
      if (newline) line++;
    }
    if (state === 'quoted') {
      throw new Error(language === 'ko'
        ? `CSV ${recordLine}행에 닫는 따옴표가 없습니다.`
        : `Unclosed quoted field in the record starting on line ${recordLine}.`);
    }
    finishRecord();
    return records;
  }

  function keyFor(values) {
    return JSON.stringify(values);
  }

  function* pairs(reference, actual) {
    for (const key of new Set([...reference.keys(), ...actual.keys()])) {
      yield [key, reference.get(key), actual.get(key)];
    }
  }

  return { parse, keyFor, pairs };
})();
